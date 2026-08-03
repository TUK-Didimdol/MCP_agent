"""Deterministic, explainable comparison of two or three MFC analysis runs.

The single-region pipeline may use Gemini to explain and re-rank candidates, but
cross-region comparison deliberately does not.  This module only uses persisted
candidate facts and district-level resident population data, so the same runs
always produce the same comparison result.
"""

from __future__ import annotations

import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path
from statistics import fmean
from typing import Iterable, Mapping, Sequence

from rent import (
    DEFAULT_RENT_MARKET_PATH,
    DEFAULT_RENT_PATH,
    RentalMatcher,
    enrich_candidate_with_rent,
    score_rent_against_seoul_min,
    summarize_candidate_rents,
)


DEFAULT_POPULATION_PATH = Path(__file__).resolve().parent / "data" / "living_population.csv"
DEFAULT_TARGET_AREA_SQM = 1000.0
BASEMENT_FULL_SCORE_FLOORS = 3
TIE_THRESHOLD_POINTS = 1.0

SEOUL_DISTRICTS = (
    "강남구", "강동구", "강북구", "강서구", "관악구", "광진구", "구로구",
    "금천구", "노원구", "도봉구", "동대문구", "동작구", "마포구", "서대문구",
    "서초구", "성동구", "성북구", "송파구", "양천구", "영등포구", "용산구",
    "은평구", "종로구", "중구", "중랑구",
)

FINAL_WEIGHTS = {
    "district_demand": 0.50,
    "candidate_availability": 0.20,
    "building_fit": 0.20,
    "rent": 0.10,
}
FALLBACK_FINAL_WEIGHTS = {
    "district_demand": 0.55,
    "candidate_availability": 0.20,
    "building_fit": 0.25,
}
DEMAND_WEIGHTS = {
    "total_population": 0.50,
    "core_age_ratio": 0.35,
    "elderly_ratio": 0.15,
}
BUILDING_FIT_WEIGHTS = {
    "area": 0.60,
    "low_rise": 0.25,
    "basement": 0.15,
}

_AGE_COLUMN_RE = re.compile(r"^(\d{1,3})세(?:이상)?\s*(?:남자|여자)$")
_AREA_UNIT = r"(?:㎡|m²|m2|제곱미터)?"


def _number(value, default: float = 0.0) -> float:
    """Convert CSV/SQLite numeric values without leaking NaN into JSON."""
    if value is None or value == "":
        return default
    try:
        result = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default
    if result != result or result in (float("inf"), float("-inf")):
        return default
    return result


def _rounded(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(float(value), digits)


def normalize_district(value: str | None) -> str | None:
    """Return a canonical Seoul district name from common address variants."""
    compact = re.sub(r"\s+", "", str(value or ""))
    if not compact:
        return None
    for district in SEOUL_DISTRICTS:
        if district in compact:
            return district
    return None


def extract_requested_district(query: str | None) -> str | None:
    """Extract the selected district from the structured Korean UI query."""
    text = re.sub(r"\s+", "", str(query or ""))
    occurrences = [
        (text.find(district), district)
        for district in SEOUL_DISTRICTS
        if district in text
    ]
    return min(occurrences)[1] if occurrences else None


def comparison_condition_signature(query: str | None) -> str:
    """Normalize a query so district names do not hide condition differences."""
    normalized = str(query or "")
    for district in SEOUL_DISTRICTS:
        normalized = normalized.replace(district, "{district}")
    return re.sub(r"\s+", " ", normalized).strip()


def parse_target_area(query: str | None) -> float:
    """Use an area range's upper bound or an explicit maximum; otherwise 1,000㎡.

    A minimum-only expression (for example ``500㎡ 이상``) is not an operating
    target, so it intentionally falls back to the project default.
    """
    text = str(query or "").replace(",", "")
    range_match = re.search(
        rf"연면적\s*([0-9]+(?:\.[0-9]+)?)\s*(?:~|～|∼|〜|-)\s*"
        rf"([0-9]+(?:\.[0-9]+)?)\s*{_AREA_UNIT}",
        text,
        flags=re.IGNORECASE,
    )
    if range_match:
        upper = _number(range_match.group(2), DEFAULT_TARGET_AREA_SQM)
        return upper if upper > 0 else DEFAULT_TARGET_AREA_SQM

    max_match = re.search(
        rf"(?:최대\s*)?연면적\s*([0-9]+(?:\.[0-9]+)?)\s*{_AREA_UNIT}\s*이하",
        text,
        flags=re.IGNORECASE,
    )
    if max_match:
        upper = _number(max_match.group(1), DEFAULT_TARGET_AREA_SQM)
        return upper if upper > 0 else DEFAULT_TARGET_AREA_SQM
    return DEFAULT_TARGET_AREA_SQM


def aggregate_district_population(
    rows: Iterable[Mapping[str, object]],
) -> tuple[dict[str, dict], str | None]:
    """Aggregate the latest Seoul snapshot from administrative-dong CSV rows.

    The source is resident-registration population, not floating population.
    Core-age population is 20--59 and elderly population is 65+ across both
    gender columns.
    """
    seoul_rows = [
        row for row in rows
        if "서울" in str(row.get("시도명") or "")
        and normalize_district(str(row.get("시군구명") or ""))
    ]
    if not seoul_rows:
        return {}, None

    latest_month = max(str(row.get("기준연월") or "") for row in seoul_rows)
    if latest_month:
        seoul_rows = [
            row for row in seoul_rows
            if str(row.get("기준연월") or "") == latest_month
        ]

    totals: dict[str, dict[str, float]] = defaultdict(
        lambda: {
            "total_population": 0.0,
            "core_age_population": 0.0,
            "elderly_population": 0.0,
            "has_core_age_data": False,
            "has_elderly_data": False,
        }
    )
    for row in seoul_rows:
        district = normalize_district(str(row.get("시군구명") or ""))
        if district is None:
            continue
        total = _number(row.get("계"))
        core_age = 0.0
        elderly = 0.0
        for column, value in row.items():
            match = _AGE_COLUMN_RE.match(str(column).strip())
            if not match:
                continue
            age = int(match.group(1))
            amount = _number(value)
            if 20 <= age <= 59:
                core_age += amount
                totals[district]["has_core_age_data"] = True
            if age >= 65:
                elderly += amount
                totals[district]["has_elderly_data"] = True
        totals[district]["total_population"] += total
        totals[district]["core_age_population"] += core_age
        totals[district]["elderly_population"] += elderly

    result: dict[str, dict] = {}
    for district, values in totals.items():
        total = values["total_population"]
        result[district] = {
            "total_population": int(round(total)),
            "core_age_population": int(round(values["core_age_population"])),
            "elderly_population": int(round(values["elderly_population"])),
            "core_age_ratio": (values["core_age_population"] / total) if total > 0 else 0.0,
            "elderly_ratio": (values["elderly_population"] / total) if total > 0 else 0.0,
            "age_data_complete": bool(
                values["has_core_age_data"] and values["has_elderly_data"]
            ),
        }
    return result, latest_month or None


def load_district_population(path: str | Path = DEFAULT_POPULATION_PATH) -> tuple[dict[str, dict], str | None]:
    """Read the CP949 resident-population file and aggregate it by district."""
    with Path(path).open("r", encoding="cp949", newline="") as population_file:
        return aggregate_district_population(csv.DictReader(population_file))


def _candidate_sort_key(candidate: Mapping[str, object]) -> tuple:
    return (
        -_number(candidate.get("soft_score"), -1.0),
        -_number(candidate.get("floor_area")),
        -_number(candidate.get("basement_floors")),
        re.sub(r"\s+", " ", str(candidate.get("address") or "")).strip(),
    )


def deduplicate_passed_candidates(
    candidates: Iterable[Mapping[str, object]], requested_district: str
) -> tuple[list[dict], dict]:
    """Scope to the selected district, keep passed rows, and dedupe by address."""
    rows = [dict(row) for row in candidates]
    in_district = [
        row for row in rows
        if normalize_district(str(row.get("district") or "")) == requested_district
    ]
    passed = [row for row in in_district if row.get("soft_score") is not None]

    best_by_address: dict[str, dict] = {}
    for row in passed:
        address_key = re.sub(r"\s+", " ", str(row.get("address") or "")).strip()
        if not address_key:
            continue
        current = best_by_address.get(address_key)
        if current is None or _candidate_sort_key(row) < _candidate_sort_key(current):
            best_by_address[address_key] = row

    unique = sorted(best_by_address.values(), key=_candidate_sort_key)
    stats = {
        "raw_count": len(rows),
        "district_match_count": len(in_district),
        "excluded_out_of_district_count": len(rows) - len(in_district),
        "excluded_not_passed_count": len(in_district) - len(passed),
        "passed_before_dedup_count": len(passed),
        "passed_count": len(unique),
        "duplicate_count": len(passed) - len(unique),
    }
    return unique, stats


def score_building_fit(candidate: Mapping[str, object], target_area_sqm: float) -> dict:
    """Score one building using facts currently available in the project."""
    target = target_area_sqm if target_area_sqm > 0 else DEFAULT_TARGET_AREA_SQM
    area = _number(candidate.get("floor_area"))
    floors_raw = candidate.get("floors")
    basement_raw = candidate.get("basement_floors")
    floors = int(_number(floors_raw)) if floors_raw is not None else None
    basement = max(0, int(_number(basement_raw))) if basement_raw is not None else 0

    area_score = max(0.0, min(area / target, 1.0)) * 100.0
    if floors is None or floors <= 0:
        low_rise_score = 0.0
    elif floors <= 2:
        low_rise_score = 100.0
    elif floors <= 4:
        low_rise_score = 80.0
    elif floors <= 6:
        low_rise_score = 60.0
    else:
        low_rise_score = 40.0

    basement_score = min(basement / BASEMENT_FULL_SCORE_FLOORS, 1.0) * 100.0

    score = (
        area_score * BUILDING_FIT_WEIGHTS["area"]
        + low_rise_score * BUILDING_FIT_WEIGHTS["low_rise"]
        + basement_score * BUILDING_FIT_WEIGHTS["basement"]
    )
    return {
        "score": _rounded(score),
        "area_score": _rounded(area_score),
        "low_rise_score": _rounded(low_rise_score),
        "basement_score": _rounded(basement_score),
    }


def summarize_building_fit(top_candidates: Sequence[Mapping[str, object]], target_area_sqm: float) -> dict:
    """Average the best deterministic candidates (up to three), not Gemini ranks."""
    details = [score_building_fit(candidate, target_area_sqm) for candidate in top_candidates[:3]]
    if not details:
        return {"score": 0.0, "area_score": 0.0, "low_rise_score": 0.0, "basement_score": 0.0}
    return {
        field: _rounded(fmean(detail[field] for detail in details))
        for field in ("score", "area_score", "low_rise_score", "basement_score")
    }


def score_relative_demand(populations: Mapping[str, Mapping[str, object]]) -> dict[str, dict]:
    """Normalize selected districts to the best observed value, then weight demand.

    Ratio-to-best normalization is preferable to min-max for only 2--3 regions:
    it preserves the real size of small differences instead of forcing the worst
    district to zero and the best to 100.
    """
    if not populations:
        return {}
    max_population = max(_number(item.get("total_population")) for item in populations.values())
    max_core_ratio = max(_number(item.get("core_age_ratio")) for item in populations.values())
    elderly_values = [_number(item.get("elderly_ratio")) for item in populations.values()]
    min_elderly_ratio = min(elderly_values)

    scores: dict[str, dict] = {}
    for district, item in populations.items():
        total = _number(item.get("total_population"))
        core_ratio = _number(item.get("core_age_ratio"))
        elderly_ratio = _number(item.get("elderly_ratio"))
        population_score = (total / max_population * 100.0) if max_population > 0 else 0.0
        core_age_score = (core_ratio / max_core_ratio * 100.0) if max_core_ratio > 0 else 0.0
        if elderly_ratio <= 0:
            elderly_score = 100.0 if elderly_ratio == min_elderly_ratio else 0.0
        else:
            elderly_score = min(min_elderly_ratio / elderly_ratio, 1.0) * 100.0
        score = (
            population_score * DEMAND_WEIGHTS["total_population"]
            + core_age_score * DEMAND_WEIGHTS["core_age_ratio"]
            + elderly_score * DEMAND_WEIGHTS["elderly_ratio"]
        )
        scores[district] = {
            **item,
            "relative_components": {
                "total_population": _rounded(population_score),
                "core_age_ratio": _rounded(core_age_score),
                "elderly_ratio_inverse": _rounded(elderly_score),
            },
            "score": _rounded(score),
            "_raw_score": score,
        }
    return scores


def _public_candidate(
    candidate: Mapping[str, object],
    target_area_sqm: float,
    comparison_rank: int,
    rent_matcher: RentalMatcher | None = None,
) -> dict:
    fields = (
        "address", "district", "adm_dong", "lat", "lng", "geocode_source", "zone_type",
        "pop_density", "worker_ratio", "elderly_ratio", "floor_area", "floors",
        "basement_floors", "soft_score", "final_rank", "final_reason",
    )
    result = {field: candidate.get(field) for field in fields}
    result["comparison_rank"] = comparison_rank
    result["building_fit"] = score_building_fit(candidate, target_area_sqm)
    if rent_matcher is not None:
        enriched = enrich_candidate_with_rent(candidate, rent_matcher)
        for field, value in enriched.items():
            if field.startswith("rent_") or field == "estimated_monthly_rent_won":
                result[field] = value
    return result


def _formula_metadata(
    source_month: str | None,
    rent_applied: bool,
    rent_error: str | None = None,
    rent_baseline_rate: float | None = None,
    rent_baseline_markets: Sequence[str] = (),
) -> dict:
    weights = FINAL_WEIGHTS if rent_applied else FALLBACK_FINAL_WEIGHTS
    return {
        "version": "comparison-v6",
        "final_score": {
            "district_demand": {"weight": round(weights["district_demand"] * 100), "description": "선택 지역 간 상대 수요"},
            "candidate_availability": {"weight": round(weights["candidate_availability"] * 100), "description": "min(통과 후보 / 10, 1) × 100"},
            "building_fit": {"weight": round(weights["building_fit"] * 100), "description": "결정론적 TOP3 건물 적합도 평균"},
            "rent": {
                "weight": round(FINAL_WEIGHTS["rent"] * 100) if rent_applied else 0,
                "description": "상위 후보 위치 매칭 단위임대료의 상대 비용 점수",
            },
        },
        "district_demand": {
            "data": "주민등록 인구 (유동인구가 아님)",
            "source_month": source_month,
            "weights": {"total_population": 50, "core_age_ratio_20_59": 35, "elderly_ratio_inverse": 15},
            "normalization": "선택 지역 중 최적값 대비 비율(높을수록 좋음, 고령비율은 낮을수록 좋음)",
        },
        "building_fit": {
            "weights": {"area": 60, "low_rise": 25, "basement": 15},
            "area": "min(연면적 / 목표 연면적, 1) × 100",
            "low_rise": {"1-2": 100, "3-4": 80, "5-6": 60, "7+": 40, "missing": 0},
            "basement": "min(지하층수 / 3, 1) × 100 (0층 0점, 1층 33.33점, 2층 66.67점, 3층 이상 100점)",
            "target_area": "건물 전체 사용을 전제로 한 질의 연면적 범위 상한/이하 값, 없으면 1,000㎡",
        },
        "rent": {
            "applied": rent_applied,
            "data": "한국부동산원 상업용부동산 임대동향조사",
            "period": "2026년 1분기",
            "unit": "천원/㎡·월",
            "seoul_min_rate_thousand_sqm": _rounded(rent_baseline_rate),
            "seoul_min_markets": list(rent_baseline_markets),
            "candidate_matching": [
                "주소의 도로·시장·대학 키워드 직접 매칭",
                "역세권 반경 거리 매칭",
                "동·상권 이름 직접 매칭",
                "조사상권 반경/최근접 매칭",
                "자치구 조사상권 중앙값(마지막 대체값)",
            ],
            "region_rate": "자치구 내 고유 통과 후보 중 Soft Score 상위 10개의 위치 매칭 단가 평균",
            "score": "서울 전체 상세 조사상권 최저 단가 / 해당 지역 대표 단가 × 100 (낮은 임대료가 높은 점수)",
            "total_estimate": "후보 카드의 월 환산액은 1층 조사단가 × 건물 전체 연면적의 단순 추정이며 지역 점수에는 사용하지 않음",
            "error": rent_error,
        },
        "candidate_scope": "요청 자치구와 실제 candidate.district가 일치하고 soft_score가 있는 주소 고유 후보",
        "top3_order": ["soft_score DESC", "floor_area DESC", "basement_floors DESC", "address ASC"],
        "tie_threshold_points": TIE_THRESHOLD_POINTS,
    }


def compare_runs(
    run_ids: Sequence[str],
    db_path: str | Path,
    population_path: str | Path = DEFAULT_POPULATION_PATH,
    rent_path: str | Path = DEFAULT_RENT_PATH,
    rent_market_path: str | Path = DEFAULT_RENT_MARKET_PATH,
) -> dict:
    """Build a deterministic comparison response for 2--3 unique run IDs."""
    clean_ids = [str(run_id).strip() for run_id in run_ids if str(run_id).strip()]
    if len(clean_ids) not in (2, 3) or len(set(clean_ids)) != len(clean_ids):
        raise ValueError("서로 다른 run_id를 2~3개 지정해야 합니다.")

    try:
        population_by_district, source_month = load_district_population(population_path)
        population_error = None
    except (OSError, UnicodeError, csv.Error) as exc:
        population_by_district, source_month = {}, None
        population_error = f"인구 데이터를 읽을 수 없습니다: {exc}"

    try:
        rent_matcher = RentalMatcher.from_files(rent_path, rent_market_path)
        rent_baseline_rate = min(market.rate_thousand_sqm for market in rent_matcher.markets)
        rent_baseline_markets = tuple(
            sorted(
                market.name for market in rent_matcher.markets
                if market.rate_thousand_sqm == rent_baseline_rate
            )
        )
        rent_error = None
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        rent_matcher = None
        rent_baseline_rate = None
        rent_baseline_markets = ()
        rent_error = f"임대료 데이터를 읽을 수 없습니다: {exc}"

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    regions: list[dict] = []
    try:
        for run_id in clean_ids:
            run_row = conn.execute(
                "SELECT run_id, query, status, error_message FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if run_row is None:
                regions.append({
                    "run_id": run_id,
                    "district": None,
                    "query": None,
                    "run_status": "not_found",
                    "eligible": False,
                    "exclusion_reason": "존재하지 않는 run_id입니다.",
                    "candidate_stats": None,
                    "target_area_sqm": None,
                    "top3": [],
                    "demand": None,
                    "candidate_availability": None,
                    "building_fit": None,
                    "rent": None,
                    "final_score": None,
                })
                continue

            query = str(run_row["query"] or "")
            district = extract_requested_district(query)
            target_area = parse_target_area(query)
            candidate_rows = conn.execute(
                """
                SELECT address, district, adm_dong, lat, lng, geocode_source, zone_type,
                       pop_density, worker_ratio, elderly_ratio, floor_area, floors,
                       basement_floors, soft_score, final_rank, final_reason
                FROM candidates WHERE run_id = ?
                """,
                (run_id,),
            ).fetchall()

            if district is None:
                unique_candidates, stats = [], {
                    "raw_count": len(candidate_rows), "district_match_count": 0,
                    "excluded_out_of_district_count": len(candidate_rows),
                    "excluded_not_passed_count": 0, "passed_before_dedup_count": 0,
                    "passed_count": 0, "duplicate_count": 0,
                }
            else:
                unique_candidates, stats = deduplicate_passed_candidates(candidate_rows, district)
            top_candidates = unique_candidates[:3]
            building_fit = summarize_building_fit(top_candidates, target_area)
            availability_score = min(len(unique_candidates) / 10.0, 1.0) * 100.0
            rent_summary = (
                summarize_candidate_rents(unique_candidates, rent_matcher)
                if rent_matcher is not None and unique_candidates
                else None
            )
            if rent_summary is not None:
                rent_summary["seoul_min_rate_thousand_sqm"] = _rounded(rent_baseline_rate)
                rent_summary["seoul_min_markets"] = list(rent_baseline_markets)

            exclusion_reason = None
            if run_row["status"] != "done":
                detail = str(run_row["error_message"] or "").strip()
                exclusion_reason = detail or f"분석 상태가 '{run_row['status']}'입니다."
            elif district is None:
                exclusion_reason = "분석 질의에서 서울 자치구를 확인할 수 없습니다."
            elif district not in population_by_district:
                exclusion_reason = "해당 자치구의 주민등록 인구 데이터가 없습니다."
            elif population_by_district[district].get("total_population", 0) <= 0:
                exclusion_reason = "해당 자치구의 주민등록 총인구가 비어 있습니다."
            elif not population_by_district[district].get("age_data_complete", False):
                exclusion_reason = "해당 자치구의 연령대별 주민등록 인구 데이터가 불완전합니다."
            elif not unique_candidates:
                exclusion_reason = "요청 자치구 내부의 통과 후보가 없습니다."

            regions.append({
                "run_id": run_id,
                "district": district,
                "query": query,
                "run_status": run_row["status"],
                "eligible": exclusion_reason is None,
                "exclusion_reason": exclusion_reason,
                "candidate_stats": stats,
                "target_area_sqm": _rounded(target_area),
                "top3": [
                    _public_candidate(candidate, target_area, comparison_rank, rent_matcher)
                    for comparison_rank, candidate in enumerate(top_candidates, start=1)
                ],
                "demand": None,
                "candidate_availability": {
                    "score": _rounded(availability_score),
                    "passed_count": len(unique_candidates),
                    "full_score_at": 10,
                },
                "building_fit": building_fit,
                "rent": rent_summary,
                "final_score": None,
                "_availability_raw": availability_score,
                "_building_fit_raw": _number(building_fit["score"]),
                "_rent_rate_raw": (
                    _number(rent_summary.get("representative_rate_thousand_sqm"))
                    if rent_summary is not None else 0.0
                ),
            })
    finally:
        conn.close()

    present_districts = [region["district"] for region in regions if region.get("district")]
    if len(present_districts) != len(set(present_districts)):
        raise ValueError("지역 간 비교에는 서로 다른 자치구의 run_id를 지정해야 합니다.")

    condition_signatures = {
        comparison_condition_signature(region.get("query"))
        for region in regions
        if region.get("query")
    }
    conditions_consistent = len(condition_signatures) <= 1
    eligible_regions = [region for region in regions if region.get("eligible")]
    comparable_condition_signatures = {
        comparison_condition_signature(region.get("query"))
        for region in eligible_regions
        if region.get("query")
    }
    comparable_conditions_consistent = len(comparable_condition_signatures) <= 1
    selected_populations = (
        {
            region["district"]: population_by_district[region["district"]]
            for region in eligible_regions
            if region.get("district") in population_by_district
        }
        if len(eligible_regions) >= 2 and comparable_conditions_consistent
        else {}
    )
    demand_scores = score_relative_demand(selected_populations)
    selected_rent_rates = (
        {
            region["district"]: region["_rent_rate_raw"]
            for region in eligible_regions
            if region.get("district") and region.get("_rent_rate_raw", 0) > 0
        }
        if len(eligible_regions) >= 2 and comparable_conditions_consistent
        else {}
    )
    rent_applied = (
        len(selected_rent_rates) == len(eligible_regions)
        and len(selected_rent_rates) >= 2
    )
    rent_scores = (
        score_rent_against_seoul_min(selected_rent_rates, rent_baseline_rate)
        if rent_applied else {}
    )
    effective_weights = FINAL_WEIGHTS if rent_applied else FALLBACK_FINAL_WEIGHTS

    for region in regions:
        district = region.get("district")
        demand = demand_scores.get(district) if district else None
        if demand is not None:
            region["demand"] = {key: value for key, value in demand.items() if key != "_raw_score"}
        if region.get("rent") is not None and district in rent_scores:
            region["rent"]["score"] = rent_scores[district]
        if region["eligible"] and demand is not None:
            final_score = (
                demand["_raw_score"] * effective_weights["district_demand"]
                + region["_availability_raw"] * effective_weights["candidate_availability"]
                + region["_building_fit_raw"] * effective_weights["building_fit"]
            )
            if rent_applied:
                final_score += rent_scores[district] * FINAL_WEIGHTS["rent"]
            region["final_score"] = _rounded(final_score)
            region["_final_score_raw"] = final_score
        region.pop("_availability_raw", None)
        region.pop("_building_fit_raw", None)
        region.pop("_rent_rate_raw", None)

    ranked = sorted(
        (region for region in regions if region["eligible"] and region["final_score"] is not None),
        key=lambda region: (-region["_final_score_raw"], region["district"], region["run_id"]),
    )
    if not comparable_conditions_consistent:
        recommendation = {
            "status": "insufficient_data",
            "recommended_run_ids": [],
            "recommended_districts": [],
            "score_gap": None,
            "message": "동일한 분석 조건으로 실행한 지역만 비교할 수 있습니다.",
        }
    elif len(ranked) < 2:
        recommendation = {
            "status": "insufficient_data",
            "recommended_run_ids": [],
            "recommended_districts": [],
            "score_gap": None,
            "message": "비교 가능한 완료 지역이 2개 이상 필요합니다.",
        }
    else:
        best_score = ranked[0]["_final_score_raw"]
        joint = [
            region for region in ranked
            if best_score - region["_final_score_raw"] < TIE_THRESHOLD_POINTS
        ]
        is_joint = len(joint) > 1
        recommendation = {
            "status": "joint_recommendation" if is_joint else "recommended",
            "recommended_run_ids": [region["run_id"] for region in joint],
            "recommended_districts": [region["district"] for region in joint],
            "score_gap": _rounded(best_score - ranked[1]["_final_score_raw"]),
            "message": (
                "최고 점수 차이가 1점 미만이어서 공동 추천합니다."
                if is_joint else f"{ranked[0]['district']}를 우선 추천합니다."
            ),
        }

    for region in regions:
        region.pop("_final_score_raw", None)

    warnings = []
    if population_error:
        warnings.append(population_error)
    if rent_error:
        warnings.append(rent_error + " 임대료 가중치를 제외한 기존 비중으로 계산했습니다.")
    elif len(eligible_regions) >= 2 and comparable_conditions_consistent and not rent_applied:
        warnings.append(
            "일부 지역의 위치 매칭 임대료가 없어 임대료 가중치를 제외한 기존 비중으로 계산했습니다."
        )
    for region in regions:
        if region["exclusion_reason"]:
            warnings.append(f"{region['run_id']}: {region['exclusion_reason']}")
        stats = region.get("candidate_stats") or {}
        if stats.get("excluded_out_of_district_count", 0) > 0:
            warnings.append(
                f"{region['run_id']}: 요청 지역 밖 후보 {stats['excluded_out_of_district_count']}개를 제외했습니다."
            )
        rent_summary = region.get("rent") or {}
        fallback_count = (rent_summary.get("quality_counts") or {}).get("fallback", 0)
        if fallback_count:
            warnings.append(
                f"{region['run_id']}: 위치 직접 매칭이 어려운 후보 {fallback_count}개는 자치구 조사상권 중앙값을 사용했습니다."
            )

    if not conditions_consistent:
        warnings.append(
            "선택한 분석의 세부 조건이 서로 달라 종합 점수와 추천을 산출하지 않았습니다."
        )

    return {
        "run_ids": clean_ids,
        "regions": regions,
        "recommendation": recommendation,
        "formula": _formula_metadata(
            source_month,
            rent_applied,
            rent_error,
            rent_baseline_rate,
            rent_baseline_markets,
        ),
        "conditions_consistent": conditions_consistent,
        "comparable_conditions_consistent": comparable_conditions_consistent,
        "warnings": warnings,
    }
