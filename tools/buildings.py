import json
import re
import sqlite3
import time

import pandas as pd

from config import (
    BUILDINGS_FILE, DB_PATH,
    DEFAULT_MIN_FLOOR_AREA, BUILDING_SAMPLE_LIMIT, BUILDING_CANDIDATE_LIMIT,
    CSV_CACHE_TTL_SECONDS,
)
from collector import MFC_BLOCKED_USAGE, load_rent

DECLARATIONS = [
    {
        "name": "search_buildings",
        "description": (
            "건축물대장 파일에서 후보 건물 목록을 자동 발굴한다. "
            "자치구(district)만 주거나, 행정동(adm_dong)을 추가해 동 단위로 좁힐 수 있다. "
            "adm_dong만 주면 district를 자동 추론한다."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "district": {
                    "type": "string",
                    "description": "자치구명 (예: 강남구). adm_dong만 있을 경우 생략 가능",
                },
                "adm_dong": {
                    "type": "string",
                    "description": "행정동명 (예: 역삼1동, 서교동). 동 단위 검색 시 지정",
                },
                "industry": {
                    "type": "string",
                    "description": "업종 (filter_rules의 최소 기준 적용)",
                },
                "min_floor_area": {
                    "type": "number",
                    "description": f"최소 연면적 (㎡), 기본 {DEFAULT_MIN_FLOOR_AREA}",
                },
                "max_floor_area": {
                    "type": "number",
                    "description": "최대 연면적 (㎡). 지정하지 않으면 제한 없음",
                },
                "min_floors": {
                    "type": "integer",
                    "description": "최소 지상층수. 예: 2 이상",
                },
                "max_floors": {
                    "type": "integer",
                    "description": "최대 지상층수. 예: 5층 이하 건물만",
                },
                "min_basement_floors": {
                    "type": "integer",
                    "description": "최소 지하층수. 예: 1 이상이면 지하 있는 건물만",
                },
                "min_build_year": {
                    "type": "integer",
                    "description": "최소 건축연도(사용승인 기준). 예: 2010 이후",
                },
                "allowed_usages": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "허용 주용도 화이트리스트. 예: ['창고시설','근린생활시설']. 생략 시 MFC 블랙리스트만 적용",
                },
            },
            "required": ["industry"],
        },
    }
]

_buildings_df = None
_buildings_df_loaded_at: float = 0.0


def _load_buildings(filepath: str = BUILDINGS_FILE) -> pd.DataFrame:
    """
    건축물대장 CSV를 로드해서 모듈 캐시에 저장한다.
    캐시는 CSV_CACHE_TTL_SECONDS가 지나면 만료되어 파일을 다시 읽는다.
    """
    global _buildings_df, _buildings_df_loaded_at
    if _buildings_df is not None and (time.time() - _buildings_df_loaded_at) < CSV_CACHE_TTL_SECONDS:
        return _buildings_df

    base_cols = ["대지위치", "시군구코드명", "법정동코드명",
                 "연면적", "지상층수", "지하층수", "주용도코드명"]
    try:
        header = pd.read_csv(
            filepath, encoding="euc-kr", encoding_errors="ignore", nrows=0
        ).columns.tolist()
        year_col = next((c for c in header if "사용승인" in c or "준공" in c), None)
        usecols  = base_cols + ([year_col] if year_col else [])

        _buildings_df = pd.read_csv(
            filepath, encoding="euc-kr", encoding_errors="ignore",
            dtype=str, usecols=usecols,
        )
        print("  [buildings] 인코딩: euc-kr")
        _buildings_df["연면적"]   = pd.to_numeric(_buildings_df["연면적"],   errors="coerce").fillna(0)
        _buildings_df["지상층수"] = pd.to_numeric(_buildings_df["지상층수"], errors="coerce").fillna(0)
        _buildings_df["지하층수"] = pd.to_numeric(_buildings_df["지하층수"], errors="coerce").fillna(0)
        if year_col:
            _buildings_df["build_year"] = (
                _buildings_df[year_col]
                .str.extract(r"(\d{4})", expand=False)
                .pipe(pd.to_numeric, errors="coerce")
                .fillna(0).astype(int)
            )
        else:
            _buildings_df["build_year"] = 0
            print("  [buildings] 사용승인일 컬럼 없음 — build_year=0 처리")
        print(f"  [buildings] {len(_buildings_df):,}개 건물 로드 완료")
    except FileNotFoundError:
        print(f"  [buildings] {filepath} 없음")
        _buildings_df = pd.DataFrame(columns=[
            "대지위치", "시군구코드명", "법정동코드명",
            "연면적", "지상층수", "지하층수", "주용도코드명", "build_year",
        ])
    _buildings_df_loaded_at = time.time()
    return _buildings_df


def _sample_buildings(district: str, min_area: float) -> list[dict]:
    """API 실패 시 데모용 샘플 건물 목록"""
    samples = {
        "강남구": [
            {"address": "서울 강남구 테헤란로 152",  "adm_dong": "역삼1동",
             "district": district, "floor_area": 850.0,  "floors": 8,  "basement_floors": 2, "rent": 98000},
            {"address": "서울 강남구 논현로 508",     "adm_dong": "역삼2동",
             "district": district, "floor_area": 620.0,  "floors": 6,  "basement_floors": 1, "rent": 85000},
            {"address": "서울 강남구 강남대로 390",   "adm_dong": "역삼1동",
             "district": district, "floor_area": 1200.0, "floors": 10, "basement_floors": 3, "rent": 110000},
        ],
        "마포구": [
            {"address": "서울 마포구 와우산로 94",    "adm_dong": "서교동",
             "district": district, "floor_area": 780.0,  "floors": 7,  "basement_floors": 1, "rent": 62000},
            {"address": "서울 마포구 독막로 331",     "adm_dong": "합정동",
             "district": district, "floor_area": 540.0,  "floors": 5,  "basement_floors": 0, "rent": 58000},
        ],
    }
    return [b for b in samples.get(district, []) if b["floor_area"] >= min_area]


_DISTRICT_SUFFIX = re.compile(r"([가-힣]+구)")


def _district_avg_rent(district: str) -> float:
    """
    자치구 평균 임대료(원/㎡)를 반환한다. 실제 매물 임대료가 없을 때 근사값으로 사용.
    district에 "서울특별시 강남구"처럼 시도명이 붙어있어도 "강남구"만 추출해 매칭한다.
    """
    match = _DISTRICT_SUFFIX.search(district)
    short = match.group(1) if match else district
    df  = load_rent()
    row = df[df["district"].str.contains(short, na=False)]
    return float(row.iloc[0]["avg_rent_per_sqm"]) if not row.empty else 0


def search_buildings(args: dict, run_id: str) -> str:
    district            = args.get("district", "")
    adm_dong_query      = args.get("adm_dong", "")
    industry            = args["industry"]
    min_floor_area      = args.get("min_floor_area", DEFAULT_MIN_FLOOR_AREA)
    max_floor_area      = args.get("max_floor_area")
    min_floors          = args.get("min_floors")
    max_floors          = args.get("max_floors")
    min_basement_floors = args.get("min_basement_floors")
    min_build_year      = args.get("min_build_year")
    allowed_usages      = args.get("allowed_usages")

    scope_label = adm_dong_query or district or "전체"
    print(f"    └ 건축물대장 조회: {scope_label} / 연면적 ≥ {min_floor_area}㎡")

    buildings = []
    try:
        df = _load_buildings()
        if df.empty:
            raise ValueError("건물 파일 없음")

        mask = pd.Series([True] * len(df), index=df.index)
        if district:
            mask &= df["시군구코드명"].str.contains(district, na=False, regex=False)
        if adm_dong_query:
            mask &= df["법정동코드명"].str.contains(adm_dong_query, na=False, regex=False)

        mask &= df["연면적"] >= min_floor_area
        if max_floor_area is not None:
            mask &= df["연면적"] <= max_floor_area
        if min_floors is not None:
            mask &= df["지상층수"] >= min_floors
        if max_floors is not None:
            mask &= df["지상층수"] <= max_floors
        if min_basement_floors is not None:
            mask &= df["지하층수"] >= min_basement_floors

        if not district and not df[mask].empty:
            district = str(df[mask].iloc[0].get("시군구코드명", "")).strip()
            print(f"    └ 자치구 자동 추론: {district}")

        if min_build_year is not None and "build_year" in df.columns:
            mask &= df["build_year"] >= min_build_year

        filtered = df[mask].copy()

        if "주용도코드명" in filtered.columns:
            if allowed_usages:
                allow_pattern = "|".join(allowed_usages)
                filtered = filtered[filtered["주용도코드명"].str.contains(allow_pattern, na=False)]
            elif industry == "MFC":
                blocked_pattern = "|".join(MFC_BLOCKED_USAGE)
                filtered = filtered[~filtered["주용도코드명"].str.contains(blocked_pattern, na=False)]

        print(f"    └ '{scope_label}' 필터링: {len(filtered)}개 건물 (연면적 ≥ {min_floor_area}㎡)")
        filtered = filtered.nlargest(BUILDING_SAMPLE_LIMIT, "연면적")

        for _, row in filtered.iterrows():
            b_district = str(row.get("시군구코드명", district))
            buildings.append({
                "address":         str(row.get("대지위치", "")),
                "adm_dong":        str(row.get("법정동코드명", adm_dong_query or district)),
                "district":        b_district,
                "floor_area":      float(row.get("연면적", 0)),
                "floors":          int(float(row.get("지상층수", 0) or 0)),
                "basement_floors": int(float(row.get("지하층수", 0) or 0)),
                "rent":            _district_avg_rent(b_district),
                "usage":           str(row.get("주용도코드명", "")),
            })

        if not buildings:
            raise ValueError(f"'{scope_label}' 해당 건물 없음")

    except Exception as e:
        print(f"    └ 건물 파일 오류: {e} — 샘플 데이터 사용")
        buildings = _sample_buildings(district, min_floor_area)

    seen, unique = set(), []
    for b in buildings:
        if b["address"] not in seen:
            seen.add(b["address"])
            unique.append(b)
    buildings = unique[:BUILDING_CANDIDATE_LIMIT]

    if buildings:
        conn = sqlite3.connect(DB_PATH)
        conn.executemany("""
            INSERT INTO building_candidates
                (run_id, district, address, adm_dong, floor_area, floors,
                 basement_floors, usage, rent)
            VALUES
                (:run_id, :district, :address, :adm_dong, :floor_area, :floors,
                 :basement_floors, :usage, :rent)
        """, [{
            "run_id": run_id, "usage": "", "basement_floors": None, **b,
        } for b in buildings])
        conn.commit()
        conn.close()

    constraints: dict = {"min_floor_area": min_floor_area}
    if max_floor_area      is not None: constraints["max_floor_area"]      = max_floor_area
    if min_floors          is not None: constraints["min_floors"]          = min_floors
    if max_floors          is not None: constraints["max_floors"]          = max_floors
    if min_basement_floors is not None: constraints["min_basement_floors"] = min_basement_floors

    print(f"    └ {len(buildings)}개 후보 건물 발굴")
    return json.dumps({
        "district":    district,
        "adm_dong":    adm_dong_query or None,
        "constraints": constraints,
        "count":       len(buildings),
        "buildings":   buildings,
    }, ensure_ascii=False)
