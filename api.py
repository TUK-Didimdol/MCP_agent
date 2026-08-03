"""
api.py — FastAPI 웹 레이어

run_agent()는 Gemini ReAct 루프 때문에 짧으면 10초, 길면 1분 넘게 걸리는
블로킹 함수다. 요청-응답 안에서 그대로 기다리게 하면 여러 사용자가 동시에
쓸 때 서버가 막힐 수 있으므로, 접수 즉시 run_id를 반환하고 백그라운드
스레드에서 실행한 뒤 폴링으로 결과를 확인하는 방식을 쓴다.

실행:
    uvicorn api:app --reload
"""

import csv
import json
import hmac
import logging
import sqlite3
import threading
import time
import traceback
import uuid
from contextlib import asynccontextmanager
from collections import defaultdict

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from config import (
    ANALYZE_API_TOKEN,
    ANALYZE_MAX_ACTIVE_JOBS,
    ANALYZE_RATE_LIMIT_PER_MINUTE,
    API_ALLOWED_ORIGINS,
    DB_PATH,
    RENT_FILE,
    RENT_MARKET_FILE,
)
from db_setup import init_db
from agent import run_agent, validate_query, QueryValidationError
from comparison import compare_runs
from districts import get_district_center
from rent import enrich_candidates_with_rent, get_rental_matcher
from tools.web import get_rejection_log, get_web_insights

logger = logging.getLogger("mfc_agent.api")


def _attach_rent(rows: list[dict]) -> list[dict]:
    """Attach survey-market rent estimates without making analysis retrieval fail."""
    try:
        matcher = get_rental_matcher(RENT_FILE, RENT_MARKET_FILE)
        return enrich_candidates_with_rent(rows, matcher)
    except (OSError, UnicodeError, ValueError, csv.Error) as exc:
        logger.warning("rent enrichment skipped: %s", exc)
        return rows


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = init_db()
    interrupted = _mark_interrupted_runs(conn)
    conn.close()
    if interrupted:
        logger.warning("marked %s stale processing runs as interrupted", interrupted)
    yield


app = FastAPI(title="MFC 입지 최적화 에이전트 API", lifespan=lifespan)

# 프론트엔드 도메인이 정해지면 allow_origins를 그 도메인으로 좁힌다.
app.add_middleware(
    CORSMiddleware,
    allow_origins=API_ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ════════════════════════════════════════════════════════════
# 요청/응답 모델
# ════════════════════════════════════════════════════════════
class AnalyzeRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)


class AnalyzeAcceptedResponse(BaseModel):
    run_id: str
    status: str = "processing"


# ════════════════════════════════════════════════════════════
# 작업 상태 저장소
# run_overrides.py와 동일한 패턴: 프로세스 메모리 dict + Lock.
# 여러 프로세스/인스턴스로 늘어나면 Redis 등으로 옮길 것.
# ════════════════════════════════════════════════════════════
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _set_job(run_id: str, **fields) -> None:
    with _jobs_lock:
        _jobs.setdefault(run_id, {})
        _jobs[run_id].update(fields)


def _get_job(run_id: str) -> dict | None:
    with _jobs_lock:
        job = _jobs.get(run_id)
        return dict(job) if job is not None else None


def _active_job_count() -> int:
    with _jobs_lock:
        return sum(1 for job in _jobs.values() if job.get("status") == "processing")


def _persist_run_error(run_id: str, message: str, detail: str | None = None) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        UPDATE runs
        SET status = 'error',
            error_message = ?,
            error_detail = ?,
            completed_at = datetime('now','localtime'),
            updated_at = datetime('now','localtime')
        WHERE run_id = ?
        """,
        (message, detail, run_id),
    )
    conn.commit()
    conn.close()


def _mark_interrupted_runs(conn: sqlite3.Connection) -> int:
    cur = conn.execute(
        """
        UPDATE runs
        SET status = 'error',
            error_message = '서버 재시작으로 중단된 분석입니다. 다시 실행해 주세요.',
            error_detail = COALESCE(error_detail, 'Interrupted during server startup cleanup.'),
            completed_at = datetime('now','localtime'),
            updated_at = datetime('now','localtime')
        WHERE status = 'processing'
        """
    )
    conn.commit()
    return cur.rowcount


def _create_run(run_id: str, query: str) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        INSERT INTO runs (run_id, industry, query, status, updated_at)
        VALUES (?, 'MFC', ?, 'processing', datetime('now','localtime'))
        ON CONFLICT(run_id) DO UPDATE SET
            query = excluded.query,
            status = 'processing',
            error_message = NULL,
            error_detail = NULL,
            completed_at = NULL,
            updated_at = datetime('now','localtime')
        """,
        (run_id, query),
    )
    conn.commit()
    conn.close()


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip() or "unknown"
    return request.client.host if request.client else "unknown"


def _require_analyze_token(request: Request) -> None:
    if not ANALYZE_API_TOKEN:
        return

    authorization = request.headers.get("authorization", "")
    bearer = authorization.removeprefix("Bearer ").strip()
    provided = request.headers.get("x-api-key", "") or bearer
    if not provided or not hmac.compare_digest(provided, ANALYZE_API_TOKEN):
        raise HTTPException(status_code=401, detail="분석 API 인증에 실패했습니다.")


def _fetch_top3(run_id: str) -> list[dict]:
    """rank_candidates()가 채운 final_rank/final_reason을 프론트가 카드로 그릴 수 있는
    구조화된 형태로 가져온다. result(마크다운 텍스트)만으로는 신뢰성 있게 파싱할 수 없다."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT final_rank, address, district, adm_dong, lat, lng, geocode_source,
               zone_type, pop_density, worker_ratio, population_match_level,
               floor_area, floors, basement_floors, soft_score, final_reason
        FROM candidates
        WHERE run_id = ? AND final_rank IS NOT NULL
        ORDER BY final_rank
    """, (run_id,)).fetchall()
    conn.close()
    return _attach_rent([dict(r) for r in rows])


def _fetch_all_candidates(run_id: str) -> list[dict]:
    """지도 표시용 — 이번 run_id에서 수집된 모든 후보(탈락 포함)를 좌표와 함께 가져온다.
    soft_score가 NULL이면 hard/soft filter에서 제외된 후보, final_rank가 있으면 TOP3다."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT address, district, adm_dong, lat, lng, geocode_source,
               zone_type, pop_density, worker_ratio, population_match_level,
               floor_area, floors, basement_floors, soft_score, final_rank
        FROM candidates
        WHERE run_id = ?
        ORDER BY COALESCE(final_rank, 999), soft_score DESC
    """, (run_id,)).fetchall()
    conn.close()
    return _attach_rent([dict(r) for r in rows])


def _run_in_background(query: str, run_id: str) -> None:
    def on_step(step: str) -> None:
        _set_job(run_id, step=step)

    try:
        result = run_agent(query, run_id=run_id, on_step=on_step)
        _set_job(run_id, status="done", result=result, top3=_fetch_top3(run_id))
    except QueryValidationError as e:
        message = str(e)
        _persist_run_error(run_id, message)
        _set_job(run_id, status="error", error=message)
    except Exception as e:
        message = "분석 중 오류가 발생했습니다. 서버 로그와 분석 이력을 확인해 주세요."
        detail = "".join(traceback.format_exception(type(e), e, e.__traceback__))
        logger.exception("analysis failed: run_id=%s", run_id)
        _persist_run_error(run_id, message, detail)
        _set_job(run_id, status="error", error=message)

# ════════════════════════════════════════════════════════════
# IP당 분당 요청 수 제한 (Gemini/Tavily 비용 보호)
# ════════════════════════════════════════════════════════════
_RATE_LIMIT_PER_MINUTE = ANALYZE_RATE_LIMIT_PER_MINUTE
_rate_lock = threading.Lock()
_rate_log: dict[str, list[float]] = defaultdict(list)


def _check_rate_limit(client_ip: str) -> bool:
    now = time.time()
    with _rate_lock:
        recent = [t for t in _rate_log[client_ip] if now - t < 60]
        recent.append(now)
        _rate_log[client_ip] = recent
        return len(recent) <= _RATE_LIMIT_PER_MINUTE


# ════════════════════════════════════════════════════════════
# 엔드포인트
# ════════════════════════════════════════════════════════════
@app.post("/analyze", response_model=AnalyzeAcceptedResponse, status_code=202)
def analyze(req: AnalyzeRequest, request: Request):
    _require_analyze_token(request)

    if _active_job_count() >= ANALYZE_MAX_ACTIVE_JOBS:
        raise HTTPException(status_code=429, detail="진행 중인 분석이 많습니다. 잠시 후 다시 시도해 주세요.")

    client_ip = _client_ip(request)
    if not _check_rate_limit(client_ip):
        raise HTTPException(status_code=429, detail="요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.")

    try:
        query = validate_query(req.query)
    except QueryValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    run_id = str(uuid.uuid4())[:8]
    _create_run(run_id, query)
    _set_job(run_id, status="processing", query=query)
    threading.Thread(target=_run_in_background, args=(query, run_id), daemon=True).start()
    return AnalyzeAcceptedResponse(run_id=run_id)


@app.get("/analyze/{run_id}")
def get_analysis(run_id: str):
    job = _get_job(run_id)
    if job is not None:
        return job

    # 서버 재시작 등으로 메모리에 없으면 DB에서 복원한다 (결과 이력 조회용).
    # 원본 마크다운 리포트(result)는 메모리에만 있어 복원 대상에서 제외한다 —
    # 대신 top3 구조화 데이터는 candidates 테이블에서 그대로 살아있다.
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT status, query, error_message FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="존재하지 않는 run_id입니다.")
    return {
        "status": row["status"],
        "query": row["query"],
        "top3": _fetch_top3(run_id),
        "result": None,
        "error": row["error_message"],
    }


@app.get("/analyses")
def list_analyses(limit: int = Query(20, ge=1, le=50)):
    """결과 이력 목록. 최근 분석부터 반환한다."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT run_id, query, status, error_message, created_at FROM runs ORDER BY created_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    return {"runs": [dict(r) for r in rows]}


@app.get("/analyze/{run_id}/candidates")
def get_candidates(run_id: str):
    """지도 시각화용 — 선택 자치구 중심과 이번 분석 후보를 함께 반환한다."""
    candidates = _fetch_all_candidates(run_id)
    district = next(
        (str(candidate.get("district") or "").strip() for candidate in candidates if candidate.get("district")),
        "",
    )
    center = get_district_center(district) if district else None
    return {
        "district": district,
        "map_center": {"lat": center[0], "lng": center[1]} if center else None,
        "candidates": candidates,
    }


@app.get("/analyze/{run_id}/insights")
def get_insights(run_id: str):
    """Tavily 기반 최신 상권·개발·경쟁 인사이트를 반환한다."""
    return {"insights": get_web_insights(run_id)}


@app.get("/analyze/{run_id}/rejections")
def get_rejections(run_id: str):
    return json.loads(get_rejection_log({"run_id": run_id}, run_id))


@app.get("/compare")
def compare_analyses(run_ids: str = Query(..., min_length=3)):
    """두세 분석 run을 동일한 결정론적 공식으로 지역 간 비교한다.

    예: ``GET /compare?run_ids=abcd1234,efgh5678``
    """
    parsed_ids = [run_id.strip() for run_id in run_ids.split(",") if run_id.strip()]
    try:
        return compare_runs(parsed_ids, db_path=DB_PATH)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/health")
def health():
    return {"status": "ok"}
