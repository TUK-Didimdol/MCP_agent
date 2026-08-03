"""
collector.py — 데이터 수집 모듈
로컬 파일(건축물대장·주민등록 인구)과 Kakao Local API에서 후보지 데이터를 수집한다.

필요한 환경변수 (.env):
    KAKAO_REST_KEY   : 주소 → 좌표 변환 (Kakao Local API)
"""

import os
import csv
import re
import sqlite3
import threading
import time
import uuid
import concurrent.futures
import requests
import pandas as pd

from config import (
    DB_PATH, KAKAO_GEOCODE_URL,
    POPULATION_FILE, LEGAL_DONG_MAPPING_FILE,
    GEOCODE_MAX_WORKERS, CSV_CACHE_TTL_SECONDS,
)
from utils import read_csv_with_encoding_fallback

KAKAO_KEY = os.getenv("KAKAO_REST_KEY", "")

# ── 업종별 파라미터 ───────────────────────────────────────────
INDUSTRY_CONFIG = {
    "MFC": {"pop_col": "tot_pop"},
}

_legal_dong_mapping: dict[tuple[str, str], str] | None = None

_AGE_COLUMN_RE = re.compile(r"^(\d{1,3})세(?:이상)?\s*(?:남자|여자)$")


def _normalize_district_name(district: str) -> str:
    """건축물대장의 '서울특별시 강서구'와 인구 파일의 '강서구'를 같은 값으로 맞춘다."""
    text = str(district or "").strip()
    text = re.sub(r"^(?:서울특별시|서울시|서울)\s*", "", text)
    match = re.search(r"([가-힣]+구)", text)
    return match.group(1) if match else text


def _dong_stem(dong: str) -> str:
    """법정동과 분할 행정동을 비교하기 위한 보수적인 이름 stem을 만든다.

    예: ``화곡동/화곡제1동/화곡본동 -> 화곡``, ``목동/목1동 -> 목``.
    성수동1가처럼 ``동`` 뒤에 가 번호가 붙는 법정동도 행정동의
    ``성수1가1동``과 비교할 수 있도록 ``성수1가``로 맞춘다.
    """
    compact = re.sub(r"\s+", "", str(dong or ""))
    compact = re.sub(r"동(?=\d+가$)", "", compact)
    if not compact.endswith("동"):
        return compact

    stem = compact[:-1]
    stem = re.sub(r"(?:제?\d+(?:[.·-]\d+)*|본)$", "", stem)
    return stem or compact


def _empty_population_result() -> dict:
    return {
        "pop_density": None,
        "elderly_ratio": None,
        "worker_ratio": None,
        "matched": False,
        "matched_dongs": [],
        "match_level": "unmatched",
    }


def _aggregate_population_rows(
    rows: pd.DataFrame, pop_col: str, match_level: str
) -> dict:
    """여러 행정동의 인구를 합산하고 비율은 합계 인구로 다시 계산한다."""
    def numeric_sum(column: str) -> float:
        if column not in rows.columns:
            return 0.0
        return float(pd.to_numeric(rows[column], errors="coerce").fillna(0).sum())

    total = numeric_sum("tot_pop")
    demand_population = numeric_sum(pop_col)
    elderly = numeric_sum("elder_pop")
    core_age = numeric_sum("worker_pop")
    safe_total = float(total) if total > 0 else 1.0
    return {
        "pop_density": float(demand_population),
        "elderly_ratio": float(elderly) / safe_total,
        "worker_ratio": float(core_age) / safe_total,
        "matched": True,
        "matched_dongs": rows["adm_dong"].astype(str).str.strip().tolist(),
        "match_level": match_level,
    }


def _district_population_proxy(rows: pd.DataFrame, pop_col: str) -> dict:
    """동 매칭 실패 시 같은 구 행정동의 중앙값과 구 전체 가중 비율을 사용한다.

    구 전체 인구 합계를 후보 한 동의 값처럼 쓰면 exact/stem 후보보다 단위가
    커져 점수를 왜곡한다. 중앙값은 행정동 단위와 스케일을 맞추고 이상치에도
    덜 민감하며, 연령 비율은 구 전체 인구 합계로 가중 계산한다.
    """
    result = _aggregate_population_rows(
        rows, pop_col, match_level="district_median_proxy"
    )
    populations = pd.to_numeric(rows[pop_col], errors="coerce").dropna()
    populations = populations[populations > 0]
    if populations.empty:
        return _empty_population_result()
    result["pop_density"] = float(populations.median())
    return result


def load_legal_dong_mapping(filepath: str = LEGAL_DONG_MAPPING_FILE) -> dict[tuple[str, str], str]:
    global _legal_dong_mapping
    if _legal_dong_mapping is not None:
        return _legal_dong_mapping

    mapping: dict[tuple[str, str], str] = {}
    try:
        with open(filepath, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                district = (row.get("district") or "").strip()
                legal_dong = (row.get("legal_dong") or "").strip()
                admin_dong = (row.get("admin_dong") or "").strip()
                if legal_dong and admin_dong:
                    mapping[(district, legal_dong)] = admin_dong
                    mapping.setdefault(("", legal_dong), admin_dong)
    except FileNotFoundError:
        print(f"  [population] 법정동-행정동 매핑 파일 없음: {filepath}")

    _legal_dong_mapping = mapping
    return mapping


def map_legal_to_admin_dong(legal_dong: str, district: str = "") -> str | None:
    mapping = load_legal_dong_mapping()
    district = _normalize_district_name(district)
    if district:
        return mapping.get((district, legal_dong))
    return mapping.get(("", legal_dong))


# ════════════════════════════════════════════════════════════
# 1. 주소 → 좌표 변환 (Kakao Local API)
# ════════════════════════════════════════════════════════════
class GeocodeRateLimitError(Exception):
    """Kakao API 일일 호출 한도 초과 (code=-10). 재시도해도 무조건 같은 오류가 나므로
    상위에서 이 예외를 잡아 남은 재시도를 생략하고 곧바로 폴백해야 한다."""
    pass


def _get_cached_geocode(address: str, db_path: str = DB_PATH) -> tuple[float, float] | None:
    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "SELECT lat, lng FROM geocode_cache WHERE address = ?", (address,)
    ).fetchone()
    conn.close()
    return (row[0], row[1]) if row else None


def _save_geocode_cache(address: str, coords: tuple[float, float], db_path: str = DB_PATH) -> None:
    lat, lng = coords
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT OR REPLACE INTO geocode_cache (address, lat, lng, cached_at) "
        "VALUES (?, ?, ?, datetime('now','localtime'))",
        (address, lat, lng),
    )
    conn.commit()
    conn.close()


def geocode(address: str) -> tuple[float, float] | None:
    """
    지번/도로명 주소를 (lat, lng)로 변환. Kakao Local API 사용.
    API 일일 한도 초과 시 GeocodeRateLimitError를 발생시킨다.
    """
    headers = {"Authorization": f"KakaoAK {KAKAO_KEY}"}
    params  = {"query": address, "size": 1}
    try:
        res = requests.get(KAKAO_GEOCODE_URL, params=params, headers=headers, timeout=10)
        if res.status_code == 400:
            try:
                body = res.json()
            except ValueError:
                body = {}
            if body.get("code") == -10:
                raise GeocodeRateLimitError(body.get("message", "API limit has been exceeded."))
        res.raise_for_status()
        docs = res.json().get("documents", [])
        if docs:
            return float(docs[0]["y"]), float(docs[0]["x"])
    except GeocodeRateLimitError:
        raise
    except Exception as e:
        print(f"  [geocode] 오류: {e}")
    return None


_SIDO_PREFIX = re.compile(r"^서울특별시\s*|^서울시\s*|^서울\s*")


def _address_variants(address: str):
    """Kakao API에 시도할 주소 형태를 순서대로 만들어낸다 (원본 → 시도명 제거)."""
    yield address
    simplified = _SIDO_PREFIX.sub("", address).strip()
    if simplified != address:
        print(f"  [geocode] 주소 정제 후 재시도: {simplified}")
        yield simplified


def _unresolved_geocode(address: str) -> tuple[None, None, str]:
    print(f"  [geocode] '{address}' 좌표 확인 실패 — 임의 대체 좌표를 사용하지 않음")
    return None, None, "unresolved"


def geocode_with_fallback(
    address: str, district: str = ""
) -> tuple[float | None, float | None, str]:
    """
    캐시 → Kakao API(원본 주소 → 시도명 제거) 순으로 시도한다.
    같은 주소를 이미 성공적으로 지오코딩한 적이 있으면 API 호출 없이 캐시를 반환한다.
    변환에 실패하거나 API 한도를 초과하면 좌표를 None으로 남긴다.
    구·동 중심이나 임의 배치 좌표는 절대 반환하지 않는다.
    """
    cached = _get_cached_geocode(address)
    if cached:
        lat, lng = cached
        return lat, lng, "cache"

    for candidate_address in _address_variants(address):
        try:
            result = geocode(candidate_address)
        except GeocodeRateLimitError:
            print("  [geocode] Kakao API 한도 초과 — 재시도 생략")
            return _unresolved_geocode(address)
        if result:
            _save_geocode_cache(address, result)
            lat, lng = result
            return lat, lng, "kakao"

    return _unresolved_geocode(address)


# ════════════════════════════════════════════════════════════
# 2. 용도지역 판단 (건물 주용도 기반)
# ════════════════════════════════════════════════════════════
# MFC 입지 가능한 건물 주용도 목록
MFC_ALLOWED_USAGE = {
    "제1종근린생활시설", "제2종근린생활시설",
    "업무시설", "판매시설", "운수시설",
    "창고시설", "공장", "자동차관련시설",
    "위험물저장및처리시설",
}
# MFC 입지 불가 건물 주용도 목록
MFC_BLOCKED_USAGE = {
    "단독주택", "공동주택", "아파트", "연립주택", "다세대주택",
    "묘지관련시설", "교정및군사시설", "종교시설",
}

def get_zone_type(lat: float | None, lng: float | None, usage: str = "") -> str:
    """
    건물 주용도(usage)를 기반으로 MFC 영업 가능 여부를 판단한다.
    용도지역 API 대신 건물 주용도로 Hard Filter를 적용한다.

    반환값:
      - MFC 입지 가능한 용도: "상업·업무지역(MFC가능)"
      - 주거 전용 건물: "전용주거지역(MFC불가)"
      - 판단 불가: "알 수 없음"
    """
    if not usage:
        return "알 수 없음"

    usage_clean = usage.strip()

    # 불가 용도 체크
    if any(b in usage_clean for b in MFC_BLOCKED_USAGE):
        return "전용주거지역(MFC불가)"

    if any(a in usage_clean for a in MFC_ALLOWED_USAGE):
        return "상업·업무지역(MFC가능)"

    # 그 외 (교육·의료·종교 등) — 조건부 허용
    return "기타용도(조건부)"


# ════════════════════════════════════════════════════════════
# 3. 주민등록 인구 로드
# ════════════════════════════════════════════════════════════
_pop_df: pd.DataFrame | None = None
_pop_df_loaded_at: float = 0.0
_population_load_lock = threading.Lock()

def load_population(filepath: str = POPULATION_FILE):
    """
    행정동별 인구 파일을 로드해서 모듈 캐시에 저장한다.
    한글 컬럼명(행정안전부 원본)을 자동으로 영문으로 변환한다.
    캐시는 CSV_CACHE_TTL_SECONDS가 지나면 만료되어 파일을 다시 읽는다.
    """
    global _pop_df, _pop_df_loaded_at
    if _pop_df is not None and (time.time() - _pop_df_loaded_at) < CSV_CACHE_TTL_SECONDS:
        return _pop_df

    # 후보 수집은 여러 스레드에서 동시에 실행된다. 캐시가 비어 있거나 만료된
    # 순간에는 한 스레드만 CSV를 읽고 전처리하도록 잠근다. 잠금을 기다린
    # 스레드는 선행 스레드가 완성한 캐시를 그대로 사용한다.
    with _population_load_lock:
        if _pop_df is not None and (time.time() - _pop_df_loaded_at) < CSV_CACHE_TTL_SECONDS:
            return _pop_df

        try:
            # 전역 캐시를 직접 가공하면 다른 스레드가 미완성 DataFrame을 볼 수
            # 있으므로, 모든 전처리를 지역변수에서 끝낸 뒤 한 번만 공개한다.
            population_df = read_csv_with_encoding_fallback(
                filepath, label="population", dtype=str
            )

            # ── 한글 컬럼명 → 영문 변환 ──────────────────────
            col_map = {}
            for col in population_df.columns:
                col_s = col.strip()
                if col_s in ("읍면동명", "행정동명", "행정동", "동명"):
                    col_map[col] = "adm_dong"
                elif col_s in ("계", "합계", "총인구", "총인구수"):
                    col_map[col] = "tot_pop"
            if col_map:
                population_df = population_df.rename(columns=col_map)

            # 여러 시점이 한 파일에 들어와도 후보마다 중복 합산되지 않도록 최신 스냅샷만 사용한다.
            if "기준연월" in population_df.columns and not population_df.empty:
                months = population_df["기준연월"].astype(str).str.strip()
                parsed_months = pd.to_datetime(months, errors="coerce")
                latest_month = parsed_months.max()
                if pd.notna(latest_month):
                    population_df = population_df[parsed_months.eq(latest_month)].copy()

            # 컬럼 추가 전 조각화 방지 — dtype=str 로드 시 내부 블록이 분산됨
            population_df = population_df.copy()

            # 65세 이상 컬럼 합산 → elder_pop
            if "elder_pop" not in population_df.columns:
                age_cols = [
                    c for c in population_df.columns
                    if (match := _AGE_COLUMN_RE.match(str(c).strip())) and int(match.group(1)) >= 65
                ]
                population_df["elder_pop"] = (
                    pd.to_numeric(population_df[age_cols].stack(), errors="coerce")
                    .unstack().fillna(0).sum(axis=1) if age_cols else 0
                )

            # 20~59세 컬럼 합산 → worker_pop
            if "worker_pop" not in population_df.columns:
                work_cols = [
                    c for c in population_df.columns
                    if (match := _AGE_COLUMN_RE.match(str(c).strip()))
                    and 20 <= int(match.group(1)) <= 59
                ]
                population_df["worker_pop"] = (
                    pd.to_numeric(population_df[work_cols].stack(), errors="coerce")
                    .unstack().fillna(0).sum(axis=1) if work_cols else 0
                )

            # tot_pop 숫자 변환
            if "tot_pop" in population_df.columns:
                population_df["tot_pop"] = pd.to_numeric(
                    population_df["tot_pop"], errors="coerce"
                ).fillna(0)
            for derived_column in ("elder_pop", "worker_pop"):
                if derived_column in population_df.columns:
                    population_df[derived_column] = pd.to_numeric(
                        population_df[derived_column], errors="coerce"
                    ).fillna(0)

            print(f"  [population] {len(population_df)}개 행정동 로드")

        except (OSError, UnicodeError, ValueError, pd.errors.ParserError) as exc:
            print(f"  [population] 파일을 읽을 수 없음: {filepath} ({exc}) — 임의 데이터를 사용하지 않음")
            population_df = pd.DataFrame(columns=[
                "기준연월", "시도명", "시군구명", "adm_dong",
                "tot_pop", "elder_pop", "worker_pop",
            ])

        _pop_df = population_df
        _pop_df_loaded_at = time.time()
        return _pop_df

def get_population(adm_dong: str, industry: str, district: str = "") -> dict:
    """
    법정동/행정동명을 받아 업종에 맞는 주민등록 인구 지표를 반환한다.
    반환: { "pop_density": float, "elderly_ratio": float, "worker_ratio": float }
    """
    df  = load_population()
    cfg = INDUSTRY_CONFIG[industry]

    scoped = df
    normalized_district = _normalize_district_name(district)
    if "시군구명" in df.columns and not normalized_district:
        print("  [population] 자치구가 없어 동명이 같은 다른 지역을 구분할 수 없음")
        return _empty_population_result()
    if normalized_district and "시군구명" in df.columns:
        district_names = df["시군구명"].astype(str).map(_normalize_district_name)
        scoped = df[district_names.eq(normalized_district)]
        if "시도명" in scoped.columns:
            scoped = scoped[
                scoped["시도명"].astype(str).str.contains("서울", na=False, regex=False)
            ]
        if scoped.empty:
            print(f"  [population] '{normalized_district}' 범위 데이터 없음 - 전국 fallback 하지 않음")
            return _empty_population_result()

    if "adm_dong" not in scoped.columns:
        print("  [population] 행정동 컬럼 없음 - 데이터 없음")
        return _empty_population_result()

    mapped = map_legal_to_admin_dong(adm_dong, district)
    admin_names = scoped["adm_dong"].astype(str).str.strip()

    # 명시적 매핑을 최우선으로 사용하고, 매핑 행이 없으면 exact → stem 순서로 찾는다.
    row = scoped.iloc[0:0]
    match_level = "unmatched"
    if mapped:
        row = scoped[admin_names.eq(mapped)]
        if not row.empty:
            match_level = "explicit_mapping"
    if row.empty:
        row = scoped[admin_names.eq(str(adm_dong or "").strip())]
        if not row.empty:
            match_level = "exact"
        if row.empty:
            target_stem = _dong_stem(adm_dong)
            stems = admin_names.map(_dong_stem)
            row = scoped[stems.eq(target_stem)] if target_stem else scoped.iloc[0:0]
            if not row.empty:
                match_level = "stem_aggregate"

    if row.empty:
        # 전체 법정동-행정동 경계표가 없는 프로젝트 데이터의 한계를 보완한다.
        # 같은 서울 자치구 행정동의 중앙값/가중 비율만 사용하므로 타 시도/타 구가
        # 섞이지 않고, 구 전체 합계를 동 단위 값처럼 쓰는 스케일 왜곡도 피한다.
        print(
            f"  [population] '{district} {adm_dong}' 동 매칭 없음 - "
            f"{normalized_district} 행정동 중앙값으로 대체"
        )
        return _district_population_proxy(scoped, cfg["pop_col"])

    return _aggregate_population_rows(row, cfg["pop_col"], match_level=match_level)


# ════════════════════════════════════════════════════════════
# 4. 후보지 수집 메인 함수
# ════════════════════════════════════════════════════════════
def _collect_one(loc: dict, industry: str, run_id: str) -> dict | None:
    """후보지 1개의 좌표·용도·인구 데이터를 수집한다. 실패 시 None 반환."""
    address  = loc["address"]
    adm_dong = loc.get("adm_dong", "")
    district = loc.get("district", "")

    # 1) 좌표 변환
    lat, lng, geocode_source = geocode_with_fallback(address, district)

    # 2) 용도지역 (건물 주용도 기반)
    usage = loc.get("usage", "")   # 건축물대장 MN_USG_CD_NM
    zone  = get_zone_type(lat, lng, usage)

    # 3) 주민등록 인구
    pop_data = get_population(adm_dong, industry, district)
    pop_density = pop_data["pop_density"]
    elderly_ratio = pop_data["elderly_ratio"]
    worker_ratio = pop_data["worker_ratio"]
    pop_label = f"{pop_density:.0f}명" if pop_density is not None else "데이터 없음"
    elderly_label = f"{elderly_ratio:.1%}" if elderly_ratio is not None else "데이터 없음"
    worker_label = f"{worker_ratio:.1%}" if worker_ratio is not None else "데이터 없음"

    coordinate_label = (
        f"({lat:.5f}, {lng:.5f})"
        if lat is not None and lng is not None
        else "미확인 (임의 대체 좌표 사용 안 함)"
    )
    print(
        f"\n  ▸ {address}\n"
        f"    좌표: {coordinate_label}\n"
        f"    용도지역: {zone} (주용도: {usage})\n"
        f"    배후 인구(주민등록): {pop_label}  "
        f"노인비율: {elderly_label}  "
        f"20~59세 인구 비율: {worker_label}"
    )

    return {
        "run_id":         run_id,
        "industry":       industry,
        "address":        address,
        "adm_dong":       adm_dong,
        "district":       district,
        "lat":            lat,
        "lng":            lng,
        "geocode_source": geocode_source,
        "zone_type":      zone,
        "pop_density":    pop_density,
        "elderly_ratio":  elderly_ratio,
        "worker_ratio":   worker_ratio,
        "population_match_level": pop_data.get("match_level"),
        "floor_area":     loc.get("floor_area"),
        "floors":         loc.get("floors"),
        "basement_floors":loc.get("basement_floors"),
    }


def collect_candidates(
    industry: str,
    locations: list[dict],   # [{"address": str, "adm_dong": str, "district": str}, ...]
    run_id: str | None = None,
) -> list[dict]:
    """
    후보지 목록을 받아 각 지점의 데이터를 수집한 뒤 리스트로 반환한다.
    후보지별 좌표 변환·인구 조회는 서로 독립적인 I/O 작업이라
    ThreadPoolExecutor로 동시에 처리해 전체 수집 시간을 단축한다.

    Parameters
    ----------
    industry  : 'MFC'
    locations : 후보지 정보 리스트
    run_id    : 실행 세션 ID (없으면 자동 생성)

    Returns
    -------
    candidates : 수집된 데이터 딕셔너리 리스트
    """
    if industry not in INDUSTRY_CONFIG:
        raise ValueError(f"지원하지 않는 업종: {industry}")

    run_id = run_id or str(uuid.uuid4())[:8]

    print(f"\n[{industry}] 후보지 {len(locations)}개 수집 시작 (run_id={run_id}, "
          f"동시 처리 {GEOCODE_MAX_WORKERS}개)")

    with concurrent.futures.ThreadPoolExecutor(max_workers=GEOCODE_MAX_WORKERS) as executor:
        candidates = list(executor.map(
            lambda loc: _collect_one(loc, industry, run_id), locations
        ))

    results = [c for c in candidates if c is not None]

    print(f"\n[{industry}] 수집 완료 — {len(results)}/{len(locations)}개 성공")
    return results


# ════════════════════════════════════════════════════════════
# 5. DB 저장
# ════════════════════════════════════════════════════════════
def save_candidates(candidates: list[dict], db_path: str = DB_PATH):
    """수집된 후보지 데이터를 candidates 테이블에 저장한다."""
    if not candidates:
        return
    conn = sqlite3.connect(db_path)
    cur  = conn.cursor()
    cur.executemany("""
        INSERT INTO candidates
            (run_id, industry, address, district, adm_dong, lat, lng, geocode_source, zone_type,
             pop_density, elderly_ratio, worker_ratio,
             population_match_level, floor_area, floors, basement_floors)
        VALUES
            (:run_id, :industry, :address, :district, :adm_dong, :lat, :lng, :geocode_source, :zone_type,
             :pop_density, :elderly_ratio, :worker_ratio,
             :population_match_level, :floor_area, :floors, :basement_floors)
    """, candidates)
    conn.commit()
    conn.close()
    print(f"  [DB] {len(candidates)}개 저장 완료")


if __name__ == "__main__":
    test_locations = [
        {
            "address":  "서울특별시 마포구 홍대입구역 1번 출구",
            "adm_dong": "서교동",
            "district": "마포구",
        },
        {
            "address":  "서울특별시 강남구 역삼역 2번 출구",
            "adm_dong": "역삼1동",
            "district": "강남구",
        },
        {
            "address":  "서울특별시 중구 명동역 3번 출구",
            "adm_dong": "명동",
            "district": "중구",
        },
    ]

    industry = "MFC"
    run_id   = str(uuid.uuid4())[:8]

    candidates = collect_candidates(industry, test_locations, run_id)
    save_candidates(candidates)

    print("\n─── 수집 결과 미리보기 ──────────────────────────────")
    for c in candidates:
        print(f"  {c['address'][:25]:<25} | 용도:{c['zone_type'][:8]:<8} | "
              f"배후인구:{c['pop_density']:>5.0f}명")
