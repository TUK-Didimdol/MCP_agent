"""
config.py — 프로젝트 전역 상수
모든 하드코딩 값을 여기서 관리한다.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(dotenv_path=BASE_DIR / ".env", override=True)


def _project_path(value: str) -> str:
    path = Path(value)
    if path.is_absolute():
        return str(path)
    return str(BASE_DIR / path)

# ── DB ──────────────────────────────────────────────────────
DB_PATH = _project_path(os.getenv("DB_PATH", "location_agent.db"))

API_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "API_ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]
ANALYZE_API_TOKEN = os.getenv("ANALYZE_API_TOKEN", "").strip()
ANALYZE_RATE_LIMIT_PER_MINUTE = int(os.getenv("ANALYZE_RATE_LIMIT_PER_MINUTE", "10"))
ANALYZE_MAX_ACTIVE_JOBS = int(os.getenv("ANALYZE_MAX_ACTIVE_JOBS", "3"))

# ── AI 모델 ──────────────────────────────────────────────────
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")

# ── API 엔드포인트 ────────────────────────────────────────────
KAKAO_GEOCODE_URL = "https://dapi.kakao.com/v2/local/search/address.json"
TAVILY_SEARCH_URL = "https://api.tavily.com/search"

# ── 데이터 파일 경로 ──────────────────────────────────────────
BUILDINGS_FILE  = _project_path("data/seoul_buildings.csv")
POPULATION_FILE = _project_path("data/living_population.csv")
RENT_FILE       = _project_path("data/rent.csv")
RENT_MARKET_FILE = _project_path("mappings/rent_market_locations.csv")
LEGAL_DONG_MAPPING_FILE = _project_path("mappings/legal_to_admin_dong.csv")
RESULTS_DIR     = _project_path("results")

# ── 에이전트 파라미터 ─────────────────────────────────────────
MAX_STEPS                = 15
BUILDING_SAMPLE_LIMIT    = 30    # 연면적 상위 N개 샘플링
BUILDING_CANDIDATE_LIMIT = 20    # 중복 제거 후 최대 후보 수
DEFAULT_MIN_FLOOR_AREA   = 330   # 기본 최소 연면적 (㎡)
RELAX_MULTIPLIER         = 1.2   # soft threshold 완화 배수
GEOCODE_MAX_WORKERS      = 6     # 지오코딩 동시 요청 수 (Kakao rate limit 고려)
CSV_CACHE_TTL_SECONDS    = 3600  # 인구·건물대장 CSV 캐시 유효시간 (초). 만료 시 파일 재로드
GEOCODE_CACHE_TTL_DAYS   = 30    # 지오코딩 결과 캐시 유효기간 (일). 건물 주소는 거의 안 바뀌므로 길게 설정

# ── Gemini 재시도 ────────────────────────────────────────────
GEMINI_MAX_RETRIES  = 4     # 최대 재시도 횟수
GEMINI_RETRY_DELAY  = 5.0   # 초기 대기(초), 이후 지수 증가

# ── 출력 형식 ─────────────────────────────────────────────────
DISPLAY_WIDTH = 55

# ── Soft Filter 정규화 계수 ───────────────────────────────────
SCORE_AT_STANDARD     = 0.6   # 기준값 충족 시 점수 (0~1)
FULL_SCORE_MULTIPLIER = 2.0   # 기준값의 N배 이상이면 만점

# 자치구 인접 관계·BBOX는 더 이상 여기 하드코딩하지 않는다.
# db_setup.py의 districts 테이블에서 관리하며, districts.py의 함수
# (get_adjacent_districts, get_bbox, get_district_center)로 조회한다.

# 임대료는 후보 탈락용 필터가 아니라 지역 간 비교의 비용 지표로만 사용한다.
# rent.py가 2026년 1분기 조사상권 단가를 후보 주소·좌표에 매칭하며,
# 실제 매물 계약가가 아니므로 후보의 soft_score에는 반영하지 않는다.
