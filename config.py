"""
config.py — 프로젝트 전역 상수
모든 하드코딩 값을 여기서 관리한다.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).parent / ".env", override=True)

# ── DB ──────────────────────────────────────────────────────
DB_PATH = os.getenv("DB_PATH", "location_agent.db")

# ── AI 모델 ──────────────────────────────────────────────────
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")

# ── API 엔드포인트 ────────────────────────────────────────────
KAKAO_GEOCODE_URL = "https://dapi.kakao.com/v2/local/search/address.json"
TAVILY_SEARCH_URL = "https://api.tavily.com/search"

# ── 데이터 파일 경로 ──────────────────────────────────────────
BUILDINGS_FILE  = "data/seoul_buildings.csv"
POPULATION_FILE = "data/living_population.csv"
RENT_FILE       = "data/rent.csv"
RESULTS_DIR     = "results"

# ── 에이전트 파라미터 ─────────────────────────────────────────
MAX_STEPS                = 15
BUILDING_SAMPLE_LIMIT    = 30    # 연면적 상위 N개 샘플링
BUILDING_CANDIDATE_LIMIT = 20    # 중복 제거 후 최대 후보 수
DEFAULT_MIN_FLOOR_AREA   = 330   # 기본 최소 연면적 (㎡)
RELAX_MULTIPLIER         = 1.2   # soft threshold 완화 배수
GEOCODE_MAX_WORKERS      = 6     # 지오코딩 동시 요청 수 (Kakao rate limit 고려)
CSV_CACHE_TTL_SECONDS    = 3600  # 인구·임대료·건물대장 CSV 캐시 유효시간 (초). 만료 시 파일 재로드
GEOCODE_CACHE_TTL_DAYS   = 30    # 지오코딩 결과 캐시 유효기간 (일). 건물 주소는 거의 안 바뀌므로 길게 설정

# ── Gemini 재시도 ────────────────────────────────────────────
GEMINI_MAX_RETRIES  = 4     # 최대 재시도 횟수
GEMINI_RETRY_DELAY  = 5.0   # 초기 대기(초), 이후 지수 증가

# ── 출력 형식 ─────────────────────────────────────────────────
DISPLAY_WIDTH = 55

# ── Soft Filter 정규화 계수 ───────────────────────────────────
SCORE_AT_STANDARD     = 0.6   # 기준값 충족 시 점수 (0~1)
FULL_SCORE_MULTIPLIER = 2.0   # 기준값의 N배 이상이면 만점

# 자치구 인접 관계·BBOX·상권명 매핑은 더 이상 여기 하드코딩하지 않는다.
# db_setup.py의 districts / area_district_map 테이블에서 관리하며,
# districts.py의 함수(get_adjacent_districts, get_bbox, get_district_center,
# get_area_to_district_map)로 조회한다.
