"""2026 Q1 commercial-rent matching for MFC candidate locations.

``data/rent.csv`` is a Korea Real Estate Board survey table whose detailed
rows describe commercial districts (stations, roads and neighbourhoods), not
uniform administrative districts.  This module therefore matches each
candidate to the most local survey market available and only uses a district
median as a final fallback.
"""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from statistics import fmean, median
from typing import Iterable, Mapping, Sequence


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_RENT_PATH = BASE_DIR / "data" / "rent.csv"
DEFAULT_RENT_MARKET_PATH = BASE_DIR / "mappings" / "rent_market_locations.csv"
DEFAULT_RENT_PERIOD = "2026년 1분기"
MAX_NEAREST_DISTANCE_M = 4_000.0

SEOUL_DISTRICTS = (
    "강남구", "강동구", "강북구", "강서구", "관악구", "광진구", "구로구",
    "금천구", "노원구", "도봉구", "동대문구", "동작구", "마포구", "서대문구",
    "서초구", "성동구", "성북구", "송파구", "양천구", "영등포구", "용산구",
    "은평구", "종로구", "중구", "중랑구",
)

RENT_PUBLIC_FIELDS = (
    "rent_market",
    "rent_rate_thousand_sqm",
    "rent_period",
    "rent_unit",
    "rent_match_level",
    "rent_match_quality",
    "rent_distance_m",
    "estimated_monthly_rent_won",
    "rent_estimate_note",
)


@dataclass(frozen=True)
class RentalMarket:
    name: str
    districts: tuple[str, ...]
    market_type: str
    lat: float
    lng: float
    radius_m: float
    keywords: tuple[str, ...]
    rate_thousand_sqm: float


def _number(value: object) -> float | None:
    try:
        result = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    return result


def _compact(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def normalize_district(value: object) -> str | None:
    compact = _compact(value)
    for district in SEOUL_DISTRICTS:
        if district in compact:
            return district
    return None


def _read_csv_rows(path: str | Path, encodings: Sequence[str]) -> list[list[str]]:
    last_error: UnicodeError | None = None
    for encoding in encodings:
        try:
            with Path(path).open("r", encoding=encoding, newline="") as source:
                return list(csv.reader(source))
        except UnicodeError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    return []


def load_rent_rates(
    path: str | Path = DEFAULT_RENT_PATH,
    period: str = DEFAULT_RENT_PERIOD,
) -> dict[str, float]:
    """Return detailed Seoul survey-market rates in thousand won per square metre."""
    rows = _read_csv_rows(path, ("cp949", "utf-8-sig", "utf-8"))
    if len(rows) < 4:
        raise ValueError("임대료 CSV의 헤더 또는 데이터 행이 부족합니다.")
    try:
        period_index = rows[0].index(period)
    except ValueError as exc:
        raise ValueError(f"임대료 CSV에 '{period}' 열이 없습니다.") from exc

    rates: dict[str, float] = {}
    for row in rows[3:]:
        if len(row) <= max(period_index, 3) or row[1].strip() != "서울":
            continue
        market_name = row[3].strip()
        rate = _number(row[period_index])
        if not market_name or rate is None or rate <= 0:
            continue
        rates[market_name] = rate
    return rates


def load_rental_markets(
    rent_path: str | Path = DEFAULT_RENT_PATH,
    market_path: str | Path = DEFAULT_RENT_MARKET_PATH,
    period: str = DEFAULT_RENT_PERIOD,
) -> tuple[RentalMarket, ...]:
    rates = load_rent_rates(rent_path, period)
    rows = _read_csv_rows(market_path, ("utf-8-sig", "utf-8", "cp949"))
    if not rows:
        raise ValueError("임대료 상권 위치 매핑 파일이 비어 있습니다.")

    fields = rows[0]
    required = {
        "market_name", "districts", "market_type", "lat", "lng", "radius_m", "keywords",
    }
    if not required.issubset(fields):
        missing = ", ".join(sorted(required - set(fields)))
        raise ValueError(f"임대료 상권 위치 매핑 열이 부족합니다: {missing}")

    result: list[RentalMarket] = []
    for raw_row in rows[1:]:
        if not raw_row or len(raw_row) < len(fields):
            continue
        row = dict(zip(fields, raw_row))
        name = row["market_name"].strip()
        rate = rates.get(name)
        lat = _number(row["lat"])
        lng = _number(row["lng"])
        radius = _number(row["radius_m"])
        if rate is None or lat is None or lng is None or radius is None:
            continue
        result.append(RentalMarket(
            name=name,
            districts=tuple(part.strip() for part in row["districts"].split(";") if part.strip()),
            market_type=row["market_type"].strip(),
            lat=lat,
            lng=lng,
            radius_m=radius,
            keywords=tuple(part.strip() for part in row["keywords"].split(";") if part.strip()),
            rate_thousand_sqm=rate,
        ))
    if not result:
        raise ValueError("임대료 CSV와 연결되는 상세 조사상권이 없습니다.")
    return tuple(result)


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    value = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * radius * math.atan2(math.sqrt(value), math.sqrt(1.0 - value))


class RentalMatcher:
    def __init__(self, markets: Iterable[RentalMarket], period: str = DEFAULT_RENT_PERIOD):
        self.markets = tuple(markets)
        self.period = period

    @classmethod
    def from_files(
        cls,
        rent_path: str | Path = DEFAULT_RENT_PATH,
        market_path: str | Path = DEFAULT_RENT_MARKET_PATH,
        period: str = DEFAULT_RENT_PERIOD,
    ) -> "RentalMatcher":
        return cls(load_rental_markets(rent_path, market_path, period), period)

    def _distances(self, candidate: Mapping[str, object]) -> list[tuple[RentalMarket, float]]:
        lat = _number(candidate.get("lat"))
        lng = _number(candidate.get("lng"))
        if lat is None or lng is None:
            return []
        return sorted(
            (
                (market, haversine_m(lat, lng, market.lat, market.lng))
                for market in self.markets
            ),
            key=lambda item: (item[1], item[0].name),
        )

    @staticmethod
    def _keyword_match(market: RentalMarket, text: str) -> bool:
        return any(_compact(keyword) in text for keyword in market.keywords if keyword)

    def match(self, candidate: Mapping[str, object]) -> dict:
        address_text = _compact(
            " ".join(str(candidate.get(field) or "") for field in ("address", "adm_dong"))
        )
        district = normalize_district(candidate.get("district")) or normalize_district(candidate.get("address"))
        # Do not confuse a district stem with a market keyword.  For example,
        # every address in 동대문구 contains "동대문구", but that does not mean
        # the building belongs to the 동대문 survey market around Heunginjimun.
        if district is not None:
            address_text = address_text.replace(_compact(district), "")
        compatible = [
            market for market in self.markets
            if district is not None and district in market.districts
        ]
        distances = self._distances(candidate)
        distance_by_name = {market.name: distance for market, distance in distances}

        specific_direct = [
            market for market in compatible
            if market.market_type in {"road", "market", "university"}
            and self._keyword_match(market, address_text)
        ]
        if specific_direct:
            selected = min(
                specific_direct,
                key=lambda market: (distance_by_name.get(market.name, float("inf")), -max(map(len, market.keywords))),
            )
            return self._build_result(candidate, selected, "주소 키워드 직접", "direct", distance_by_name.get(selected.name))

        station_direct = [
            market for market in compatible
            if market.market_type == "station" and self._keyword_match(market, address_text)
        ]
        if station_direct:
            selected = min(station_direct, key=lambda market: distance_by_name.get(market.name, float("inf")))
            return self._build_result(candidate, selected, "역 이름 직접", "direct", distance_by_name.get(selected.name))

        station_nearby = [
            (market, distance) for market, distance in distances
            if market in compatible and market.market_type == "station" and distance <= market.radius_m
        ]
        if station_nearby:
            selected, distance = station_nearby[0]
            return self._build_result(candidate, selected, "역세권 거리", "distance", distance)

        area_direct = [
            market for market in compatible
            if market.market_type == "area" and self._keyword_match(market, address_text)
        ]
        if area_direct:
            selected = min(area_direct, key=lambda market: distance_by_name.get(market.name, float("inf")))
            return self._build_result(candidate, selected, "동·상권 이름 직접", "direct", distance_by_name.get(selected.name))

        market_nearby = [
            (market, distance) for market, distance in distances
            if market in compatible and distance <= market.radius_m
        ]
        if market_nearby:
            selected, distance = market_nearby[0]
            return self._build_result(candidate, selected, "상권 거리", "distance", distance)

        same_district_nearest = [
            (market, distance) for market, distance in distances
            if market in compatible and distance <= MAX_NEAREST_DISTANCE_M
        ]
        if same_district_nearest:
            selected, distance = same_district_nearest[0]
            return self._build_result(candidate, selected, "최근접 조사상권", "nearest", distance)

        adjacent_nearest = [
            (market, distance) for market, distance in distances
            if distance <= MAX_NEAREST_DISTANCE_M
        ]
        if adjacent_nearest:
            selected, distance = adjacent_nearest[0]
            return self._build_result(candidate, selected, "인접 자치구 최근접", "nearest", distance)

        if compatible:
            rate = median(market.rate_thousand_sqm for market in compatible)
            market_names = " · ".join(market.name for market in compatible)
            return self._build_fallback_result(candidate, district or "서울", rate, market_names)

        return empty_rent_fields()

    def _build_result(
        self,
        candidate: Mapping[str, object],
        market: RentalMarket,
        match_level: str,
        match_quality: str,
        distance_m: float | None,
    ) -> dict:
        return _rent_result(
            candidate=candidate,
            market_name=market.name,
            rate=market.rate_thousand_sqm,
            period=self.period,
            match_level=match_level,
            match_quality=match_quality,
            distance_m=distance_m,
        )

    def _build_fallback_result(
        self,
        candidate: Mapping[str, object],
        district: str,
        rate: float,
        market_names: str,
    ) -> dict:
        result = _rent_result(
            candidate=candidate,
            market_name=f"{district} 조사상권 중앙값",
            rate=rate,
            period=self.period,
            match_level="자치구 중앙값",
            match_quality="fallback",
            distance_m=None,
        )
        result["rent_fallback_markets"] = market_names
        return result


def _rent_result(
    candidate: Mapping[str, object],
    market_name: str,
    rate: float,
    period: str,
    match_level: str,
    match_quality: str,
    distance_m: float | None,
) -> dict:
    area = _number(candidate.get("floor_area"))
    estimate = round(rate * 1_000.0 * area) if area is not None and area > 0 else None
    return {
        "rent_market": market_name,
        "rent_rate_thousand_sqm": round(rate, 1),
        "rent_period": period,
        "rent_unit": "천원/㎡·월",
        "rent_match_level": match_level,
        "rent_match_quality": match_quality,
        "rent_distance_m": round(distance_m) if distance_m is not None else None,
        "estimated_monthly_rent_won": estimate,
        "rent_estimate_note": (
            "조사상권의 1층 기준 단위임대료를 건물 전체 연면적에 단순 적용한 월 환산값으로, "
            "실제 매물·계약 임대료가 아닙니다."
        ),
    }


def empty_rent_fields() -> dict:
    return {field: None for field in RENT_PUBLIC_FIELDS}


@lru_cache(maxsize=12)
def get_rental_matcher(
    rent_path: str = str(DEFAULT_RENT_PATH),
    market_path: str = str(DEFAULT_RENT_MARKET_PATH),
    period: str = DEFAULT_RENT_PERIOD,
) -> RentalMatcher:
    return RentalMatcher.from_files(rent_path, market_path, period)


def enrich_candidate_with_rent(
    candidate: Mapping[str, object],
    matcher: RentalMatcher | None = None,
) -> dict:
    result = dict(candidate)
    result.update((matcher or get_rental_matcher()).match(candidate))
    return result


def enrich_candidates_with_rent(
    candidates: Iterable[Mapping[str, object]],
    matcher: RentalMatcher | None = None,
) -> list[dict]:
    active_matcher = matcher or get_rental_matcher()
    return [enrich_candidate_with_rent(candidate, active_matcher) for candidate in candidates]


def summarize_candidate_rents(
    candidates: Sequence[Mapping[str, object]],
    matcher: RentalMatcher,
    sample_limit: int = 10,
) -> dict:
    sample = [enrich_candidate_with_rent(candidate, matcher) for candidate in candidates[:sample_limit]]
    matched = [candidate for candidate in sample if _number(candidate.get("rent_rate_thousand_sqm"))]
    rates = [_number(candidate.get("rent_rate_thousand_sqm")) for candidate in matched]
    valid_rates = [rate for rate in rates if rate is not None and rate > 0]
    markets = sorted({str(candidate.get("rent_market")) for candidate in matched if candidate.get("rent_market")})
    quality_counts = {
        quality: sum(1 for candidate in matched if candidate.get("rent_match_quality") == quality)
        for quality in ("direct", "distance", "nearest", "fallback")
    }
    return {
        "score": None,
        "representative_rate_thousand_sqm": round(fmean(valid_rates), 2) if valid_rates else None,
        "period": matcher.period,
        "unit": "천원/㎡·월",
        "sample_count": len(sample),
        "matched_count": len(matched),
        "match_coverage_ratio": round(len(matched) / len(sample), 3) if sample else 0.0,
        "quality_counts": quality_counts,
        "markets": markets,
        "method": "자치구 내 고유 통과 후보 중 Soft Score 상위 10개의 위치 매칭 단위임대료 평균",
    }


def score_rent_against_seoul_min(
    region_rates: Mapping[str, object],
    seoul_min_rate: object,
) -> dict[str, float]:
    """Score every region against one fixed Seoul-wide minimum survey rate."""
    numeric = {
        district: rate
        for district, raw in region_rates.items()
        if (rate := _number(raw)) is not None and rate > 0
    }
    baseline = _number(seoul_min_rate)
    if not numeric or baseline is None or baseline <= 0:
        return {}
    return {
        district: round(min(baseline / rate, 1.0) * 100.0, 2)
        for district, rate in numeric.items()
    }
