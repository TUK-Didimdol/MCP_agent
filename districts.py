"""
districts.py — 자치구 지리 데이터 조회 (인접구·BBOX·상권→구 매핑).

서울 25개 구 데이터는 코드가 아니라 DB(districts, area_district_map 테이블)에서
관리한다. 다른 도시나 구를 추가할 때 코드 수정 없이 DB에 행만 추가하면 된다.
초기 데이터는 db_setup.py의 seed_districts()가 채운다.
"""

import json
import re
import sqlite3

from config import DB_PATH

_DISTRICT_SUFFIX = re.compile(r"([가-힣]+구)")


def _normalize(district: str) -> str:
    """
    "서울특별시 강남구"처럼 시도명이 붙어있어도 "강남구"만 추출한다.
    호출부마다 district 문자열 형식(건축물대장 원본 vs 짧은 구명)이 달라서
    DB 조회 전에 항상 정규화한다.
    """
    match = _DISTRICT_SUFFIX.search(district)
    return match.group(1) if match else district


def get_bbox(district: str, db_path: str = DB_PATH) -> str | None:
    """자치구의 WGS84 바운딩박스 문자열을 반환한다 ("lng1,lat1,lng2,lat2")."""
    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "SELECT bbox FROM districts WHERE district = ?", (_normalize(district),)
    ).fetchone()
    conn.close()
    return row[0] if row else None


def get_district_center(district: str, db_path: str = DB_PATH) -> tuple[float, float] | None:
    """BBOX 중심 좌표 (lat, lng)를 반환한다. geocode_with_fallback의 최종 폴백용."""
    bbox = get_bbox(district, db_path)
    if not bbox:
        return None
    lng1, lat1, lng2, lat2 = map(float, bbox.split(","))
    return (lat1 + lat2) / 2, (lng1 + lng2) / 2


def get_adjacent_districts(district: str, db_path: str = DB_PATH) -> list[str]:
    """인접 자치구 목록을 반환한다. 없으면 빈 리스트."""
    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "SELECT adjacent FROM districts WHERE district = ?", (_normalize(district),)
    ).fetchone()
    conn.close()
    return json.loads(row[0]) if row else []


def get_area_to_district_map(db_path: str = DB_PATH) -> dict[str, str]:
    """상권명 → 자치구 매핑 전체를 dict로 반환한다 (rent.csv 파싱 시 pandas.map()용)."""
    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT area, district FROM area_district_map").fetchall()
    conn.close()
    return dict(rows)
