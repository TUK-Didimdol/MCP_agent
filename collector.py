"""
collector.py — 데이터 수집 모듈
로컬 파일(건축물대장·생활인구·임대료)과 Kakao Local API에서 후보지 데이터를 수집한다.

필요한 환경변수 (.env):
    KAKAO_REST_KEY   : 주소 → 좌표 변환 (Kakao Local API)
"""

import os
import re
import sqlite3
import time
import uuid
import concurrent.futures
import requests
import pandas as pd

from config import (
    DB_PATH, KAKAO_GEOCODE_URL,
    POPULATION_FILE, RENT_FILE,
    GEOCODE_MAX_WORKERS, CSV_CACHE_TTL_SECONDS,
)
from districts import get_area_to_district_map, get_district_center
from utils import read_csv_with_encoding_fallback

KAKAO_KEY = os.getenv("KAKAO_REST_KEY", "")

# ── 업종별 파라미터 ───────────────────────────────────────────
INDUSTRY_CONFIG = {
    "MFC": {"pop_col": "tot_pop"},
}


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


def _center_fallback(address: str, district: str) -> tuple[float, float] | None:
    center = get_district_center(district) if district else None
    if center:
        lat, lng = center
        print(f"  [geocode] '{address}' → {district} 중심 좌표 근사 (lat={lat:.4f}, lng={lng:.4f})")
        return lat, lng
    print(f"  [geocode] '{address}' 최종 실패 — 후보 제외")
    return None


def geocode_with_fallback(
    address: str, district: str = ""
) -> tuple[float, float] | None:
    """
    캐시 → Kakao API(원본 주소 → 시도명 제거) → 자치구 BBOX 중심 좌표 근사 순으로 시도한다.
    같은 주소를 이미 성공적으로 지오코딩한 적이 있으면 API 호출 없이 캐시를 반환한다.
    Kakao API 한도 초과가 감지되면 남은 재시도를 생략하고 곧바로 구 중심 좌표로 폴백한다.
    """
    cached = _get_cached_geocode(address)
    if cached:
        return cached

    for candidate_address in _address_variants(address):
        try:
            result = geocode(candidate_address)
        except GeocodeRateLimitError:
            print("  [geocode] Kakao API 한도 초과 — 재시도 생략, 구 중심 좌표로 폴백")
            return _center_fallback(address, district)
        if result:
            _save_geocode_cache(address, result)
            return result

    return _center_fallback(address, district)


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

def get_zone_type(lat: float, lng: float, usage: str = "") -> str:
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
# 3. 생활인구 로드 (서울 열린데이터광장 파일)
# ════════════════════════════════════════════════════════════
_pop_df: pd.DataFrame | None = None
_pop_df_loaded_at: float = 0.0

def load_population(filepath: str = POPULATION_FILE):
    """
    행정동별 인구 파일을 로드해서 모듈 캐시에 저장한다.
    한글 컬럼명(행정안전부 원본)을 자동으로 영문으로 변환한다.
    캐시는 CSV_CACHE_TTL_SECONDS가 지나면 만료되어 파일을 다시 읽는다.
    """
    global _pop_df, _pop_df_loaded_at
    if _pop_df is not None and (time.time() - _pop_df_loaded_at) < CSV_CACHE_TTL_SECONDS:
        return _pop_df
    try:
        _pop_df = read_csv_with_encoding_fallback(filepath, label="population", dtype=str)

        # ── 한글 컬럼명 → 영문 변환 ──────────────────────────
        col_map = {}
        for col in _pop_df.columns:
            col_s = col.strip()
            if col_s in ("읍면동명", "행정동명", "행정동", "동명"):
                col_map[col] = "adm_dong"
            elif col_s in ("계", "합계", "총인구", "총인구수"):
                col_map[col] = "tot_pop"
        if col_map:
            _pop_df = _pop_df.rename(columns=col_map)

        # 컬럼 추가 전 조각화 방지 — dtype=str 로드 시 내부 블록이 분산됨
        _pop_df = _pop_df.copy()

        # 65세 이상 컬럼 합산 → elder_pop
        if "elder_pop" not in _pop_df.columns:
            age_cols = [c for c in _pop_df.columns
                        if any(f"{a}세" in c for a in range(65, 105))]
            _pop_df["elder_pop"] = (
                pd.to_numeric(_pop_df[age_cols].stack(), errors="coerce")
                .unstack().fillna(0).sum(axis=1) if age_cols else 0
            )

        # 20~59세 컬럼 합산 → worker_pop
        if "worker_pop" not in _pop_df.columns:
            work_cols = [c for c in _pop_df.columns
                         if any(f"{a}세" in c for a in range(20, 60))]
            _pop_df["worker_pop"] = (
                pd.to_numeric(_pop_df[work_cols].stack(), errors="coerce")
                .unstack().fillna(0).sum(axis=1) if work_cols else 0
            )

        # tot_pop 숫자 변환
        if "tot_pop" in _pop_df.columns:
            _pop_df["tot_pop"] = pd.to_numeric(_pop_df["tot_pop"], errors="coerce").fillna(0)

        print(f"  [population] {len(_pop_df)}개 행정동 로드")

    except FileNotFoundError:
        print(f"  [population] 파일 없음: {filepath} — 더미 데이터 사용")
        _pop_df = pd.DataFrame({
            "adm_dong":   ["역삼1동", "강남대로", "명동"],
            "tot_pop":    [5200, 8100, 6300],
            "elder_pop":  [780, 1200, 950],
            "worker_pop": [2300, 4800, 3100],
        })
    _pop_df_loaded_at = time.time()
    return _pop_df

def get_population(adm_dong: str, industry: str) -> dict:
    """
    행정동명을 받아 업종에 맞는 인구 지표를 반환한다.
    반환: { "pop_density": float, "elderly_ratio": float, "worker_ratio": float }
    """
    df  = load_population()
    cfg = INDUSTRY_CONFIG[industry]
    # 1차: 완전 포함 매칭
    row = df[df["adm_dong"].str.contains(adm_dong, na=False, regex=False)]

    # 2차: 앞 2글자로 부분 매칭 (예: '여의도동' → '여의')
    if row.empty and len(adm_dong) >= 2:
        row = df[df["adm_dong"].str.contains(adm_dong[:2], na=False, regex=False)]

    if row.empty:
        print(f"  [population] '{adm_dong}' 매칭 없음 — 0 반환")
        return {"pop_density": 0, "elderly_ratio": 0, "worker_ratio": 0}

    # 복수 매칭 시 tot_pop 최대 행을 대표값으로 사용
    if len(row) > 1:
        pop_col = cfg["pop_col"]
        if pop_col in row.columns:
            row = row.loc[[pd.to_numeric(row[pop_col], errors="coerce").idxmax()]]
        else:
            row = row.iloc[[0]]

    r = row.iloc[0]
    pop_col = cfg["pop_col"]
    tot     = float(r.get("tot_pop", 0))
    safe_tot = tot if tot > 0 else 1.0
    return {
        "pop_density":   float(r.get(pop_col,      0)),
        "elderly_ratio": float(r.get("elder_pop",  0)) / safe_tot,
        "worker_ratio":  float(r.get("worker_pop", 0)) / safe_tot,
    }


# ════════════════════════════════════════════════════════════
# 4. 임대료 비율 로드 (파일)
# ════════════════════════════════════════════════════════════
_rent_df: pd.DataFrame | None = None
_rent_df_loaded_at: float = 0.0

def load_rent(filepath: str = RENT_FILE):
    """
    임대료 파일 로드.
    한국부동산원 원본(한글 컬럼, 천원/㎡)을 자동으로 변환한다.
    캐시는 CSV_CACHE_TTL_SECONDS가 지나면 만료되어 파일을 다시 읽는다.
    """
    global _rent_df, _rent_df_loaded_at
    if _rent_df is not None and (time.time() - _rent_df_loaded_at) < CSV_CACHE_TTL_SECONDS:
        return _rent_df

    try:
        raw = read_csv_with_encoding_fallback(filepath, label="rent", header=None, dtype=str)

        # 1행(인덱스 0)에 "No"가 있으면 원본 형식
        if str(raw.iloc[0, 0]).strip() in ("No", "no", "NO"):
            data = raw.iloc[3:].copy()   # 실제 데이터는 4행부터
            n_cols = len(data.columns)
            data.columns = list(range(n_cols))
            # 상권명 컬럼 (3번째) 유효성 확인
            area_col = 3 if n_cols > 3 else n_cols - 1
            data = data.dropna(subset=[area_col])
            data["area"] = data[area_col].astype(str).str.strip()
            # 숫자 컬럼 중 마지막 찾기 (4번 이후)
            rent_col = None
            for ci in range(n_cols - 1, area_col, -1):
                try:
                    vals = pd.to_numeric(data[ci], errors="coerce").dropna()
                    if len(vals) > 0:
                        rent_col = ci
                        break
                except (KeyError, Exception):
                    continue
            if rent_col is None:
                raise ValueError("임대료 컬럼을 찾을 수 없음")
            data["rent_raw"] = pd.to_numeric(data[rent_col], errors="coerce")
            data = data[data["rent_raw"].notna() & (data["rent_raw"] > 0)]
            # 천원/㎡ → 원/㎡
            data["avg_rent_per_sqm"] = (data["rent_raw"] * 1000).astype(int)
            data["district"] = data["area"].map(get_area_to_district_map())
            # 자치구별 평균
            _rent_df = (
                data[data["district"].notna()]
                .groupby("district")["avg_rent_per_sqm"]
                .mean().round().astype(int)
                .reset_index()
            )
        else:
            # 이미 영문 컬럼이거나 단순 2컬럼 형식
            _rent_df = read_csv_with_encoding_fallback(filepath, label="rent")
            # 한글 컬럼명 처리
            col_map = {}
            for col in _rent_df.columns:
                cs = col.strip()
                if cs in ("지역", "구", "자치구", "시군구"):
                    col_map[col] = "district"
                elif "임대료" in cs or "rent" in cs.lower():
                    col_map[col] = "avg_rent_per_sqm"
            if col_map:
                _rent_df = _rent_df.rename(columns=col_map)
            # 천원/㎡이면 원/㎡으로 변환 (값이 200 이하면 천원 단위로 판단)
            if "avg_rent_per_sqm" in _rent_df.columns:
                _rent_df["avg_rent_per_sqm"] = pd.to_numeric(
                    _rent_df["avg_rent_per_sqm"], errors="coerce"
                ).fillna(0)
                if _rent_df["avg_rent_per_sqm"].median() < 500:
                    _rent_df["avg_rent_per_sqm"] = (_rent_df["avg_rent_per_sqm"] * 1000).astype(int)

        print(f"  [rent] {len(_rent_df)}개 자치구 임대료 로드")

    except FileNotFoundError:
        print(f"  [rent] 파일 없음: {filepath} — 더미 데이터 사용")
        _rent_df = pd.DataFrame({
            "district":        ["강남구", "마포구", "중구"],
            "avg_rent_per_sqm":[85000,   55000,   70000],
        })
    _rent_df_loaded_at = time.time()
    return _rent_df

def get_rent_ratio(district: str, actual_rent: float) -> float:
    """
    해당 구(district)의 상권 평균 임대료 대비 실제 임대료 비율을 반환한다.
    반환: float (예: 1.25 = 평균의 125%)
    """
    df  = load_rent()
    row = df[df["district"].str.contains(district, na=False)]
    if row.empty or actual_rent <= 0:
        return 1.0  # 데이터 없으면 중립값
    avg = float(row.iloc[0]["avg_rent_per_sqm"])
    return round(actual_rent / avg, 3) if avg > 0 else 1.0


# ════════════════════════════════════════════════════════════
# 5. 후보지 수집 메인 함수
# ════════════════════════════════════════════════════════════
def _collect_one(loc: dict, industry: str, run_id: str) -> dict | None:
    """후보지 1개의 좌표·용도·인구·임대료 데이터를 수집한다. 실패 시 None 반환."""
    address  = loc["address"]
    adm_dong = loc.get("adm_dong", "")
    district = loc.get("district", "")
    rent     = loc.get("rent", 0)

    # 1) 좌표 변환
    coords = geocode_with_fallback(address, district)
    if coords is None:
        print(f"\n  ▸ {address}\n    좌표 변환 실패 — 제외")
        return None
    lat, lng = coords

    # 2) 용도지역 (건물 주용도 기반)
    usage = loc.get("usage", "")   # 건축물대장 MN_USG_CD_NM
    zone  = get_zone_type(lat, lng, usage)

    # 3) 생활인구
    pop_data = get_population(adm_dong, industry)

    # 4) 임대료 비율
    rent_ratio = get_rent_ratio(district, rent)

    print(
        f"\n  ▸ {address}\n"
        f"    좌표: ({lat:.5f}, {lng:.5f})\n"
        f"    용도지역: {zone} (주용도: {usage})\n"
        f"    유동인구: {pop_data['pop_density']:.0f}명  "
        f"노인비율: {pop_data['elderly_ratio']:.1%}  "
        f"직장인비율: {pop_data['worker_ratio']:.1%}"
    )

    return {
        "run_id":         run_id,
        "industry":       industry,
        "address":        address,
        "adm_dong":       adm_dong,
        "district":       district,
        "lat":            lat,
        "lng":            lng,
        "zone_type":      zone,
        "pop_density":    pop_data["pop_density"],
        "elderly_ratio":  pop_data["elderly_ratio"],
        "worker_ratio":   pop_data["worker_ratio"],
        "rent_ratio":     rent_ratio,
        "rent_per_sqm":   rent if rent > 0 else None,
        "floor_area":     loc.get("floor_area"),
        "floors":         loc.get("floors"),
        "basement_floors":loc.get("basement_floors"),
    }


def collect_candidates(
    industry: str,
    locations: list[dict],   # [{"address": str, "adm_dong": str, "district": str, "rent": float}, ...]
    run_id: str | None = None,
) -> list[dict]:
    """
    후보지 목록을 받아 각 지점의 데이터를 수집한 뒤 리스트로 반환한다.
    후보지별 좌표 변환·인구·임대료 조회는 서로 독립적인 I/O 작업이라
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
# 6. DB 저장
# ════════════════════════════════════════════════════════════
def save_candidates(candidates: list[dict], db_path: str = DB_PATH):
    """수집된 후보지 데이터를 candidates 테이블에 저장한다."""
    if not candidates:
        return
    conn = sqlite3.connect(db_path)
    cur  = conn.cursor()
    cur.executemany("""
        INSERT INTO candidates
            (run_id, industry, address, lat, lng, zone_type,
             pop_density, elderly_ratio, worker_ratio, rent_ratio,
             rent_per_sqm)
        VALUES
            (:run_id, :industry, :address, :lat, :lng, :zone_type,
             :pop_density, :elderly_ratio, :worker_ratio, :rent_ratio,
             :rent_per_sqm)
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
            "rent":     62000,   # 원/m²
        },
        {
            "address":  "서울특별시 강남구 역삼역 2번 출구",
            "adm_dong": "역삼1동",
            "district": "강남구",
            "rent":     95000,
        },
        {
            "address":  "서울특별시 중구 명동역 3번 출구",
            "adm_dong": "명동",
            "district": "중구",
            "rent":     78000,
        },
    ]

    industry = "MFC"
    run_id   = str(uuid.uuid4())[:8]

    candidates = collect_candidates(industry, test_locations, run_id)
    save_candidates(candidates)

    print("\n─── 수집 결과 미리보기 ──────────────────────────────")
    for c in candidates:
        print(f"  {c['address'][:25]:<25} | 용도:{c['zone_type'][:8]:<8} | "
              f"유동:{c['pop_density']:>5.0f}명")
