"""
api.py — FastAPI 웹 레이어

run_agent()는 Gemini ReAct 루프 때문에 짧으면 10초, 길면 1분 넘게 걸리는
블로킹 함수다. 요청-응답 안에서 그대로 기다리게 하면 여러 사용자가 동시에
쓸 때 서버가 막힐 수 있으므로, 접수 즉시 run_id를 반환하고 백그라운드
스레드에서 실행한 뒤 폴링으로 결과를 확인하는 방식을 쓴다.

실행:
    uvicorn api:app --reload
"""

import json
import sqlite3
import threading
import time
import uuid
from contextlib import asynccontextmanager
from collections import defaultdict

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from config import DB_PATH
from db_setup import init_db
from agent import run_agent, validate_query, QueryValidationError
from tools.web import get_rejection_log, get_web_insights


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = init_db()
    conn.close()
    yield


app = FastAPI(title="MFC 입지 최적화 에이전트 API", lifespan=lifespan)

# 프론트엔드 도메인이 정해지면 allow_origins를 그 도메인으로 좁힌다.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ════════════════════════════════════════════════════════════
# 요청/응답 모델
# ════════════════════════════════════════════════════════════
class AnalyzeRequest(BaseModel):
    query: str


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


def _fetch_top3(run_id: str) -> list[dict]:
    """rank_candidates()가 채운 final_rank/final_reason을 프론트가 카드로 그릴 수 있는
    구조화된 형태로 가져온다. result(마크다운 텍스트)만으로는 신뢰성 있게 파싱할 수 없다."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT final_rank, address, lat, lng, zone_type, pop_density, worker_ratio,
               floor_area, floors, basement_floors, soft_score, final_reason
        FROM candidates
        WHERE run_id = ? AND final_rank IS NOT NULL
        ORDER BY final_rank
    """, (run_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _fetch_all_candidates(run_id: str) -> list[dict]:
    """지도 표시용 — 이번 run_id에서 수집된 모든 후보(탈락 포함)를 좌표와 함께 가져온다.
    soft_score가 NULL이면 hard/soft filter에서 제외된 후보, final_rank가 있으면 TOP3다."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT address, lat, lng, zone_type, pop_density, worker_ratio,
               floor_area, floors, basement_floors, soft_score, final_rank
        FROM candidates
        WHERE run_id = ? AND lat IS NOT NULL AND lng IS NOT NULL
        ORDER BY COALESCE(final_rank, 999), soft_score DESC
    """, (run_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _run_in_background(query: str, run_id: str) -> None:
    def on_step(step: str) -> None:
        _set_job(run_id, step=step)

    try:
        result = run_agent(query, run_id=run_id, on_step=on_step)
        _set_job(run_id, status="done", result=result, top3=_fetch_top3(run_id))
    except QueryValidationError as e:
        _set_job(run_id, status="error", error=str(e))
    except Exception as e:
        print(f"  [api] run_id={run_id} 처리 중 오류: {e}")
        _set_job(run_id, status="error", error="분석 중 오류가 발생했습니다.")


# ════════════════════════════════════════════════════════════
# IP당 분당 요청 수 제한 (Gemini/Tavily 비용 보호)
# ════════════════════════════════════════════════════════════
_RATE_LIMIT_PER_MINUTE = 10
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
    client_ip = request.client.host if request.client else "unknown"
    if not _check_rate_limit(client_ip):
        raise HTTPException(status_code=429, detail="요청이 너무 많습니다. 잠시 후 다시 시도해주세요.")

    try:
        query = validate_query(req.query)
    except QueryValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    run_id = str(uuid.uuid4())[:8]
    _set_job(run_id, status="processing")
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
        "SELECT status, query FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="존재하지 않는 run_id입니다.")
    return {
        "status": row["status"],
        "query": row["query"],
        "top3": _fetch_top3(run_id),
        "result": None,
    }


@app.get("/analyses")
def list_analyses(limit: int = 20):
    """결과 이력 목록. 최근 분석부터 반환한다."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT run_id, query, status, created_at FROM runs ORDER BY created_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    return {"runs": [dict(r) for r in rows]}


@app.get("/analyze/{run_id}/candidates")
def get_candidates(run_id: str):
    """지도 시각화용 — 이번 분석에서 수집된 모든 후보의 좌표를 반환한다."""
    return {"candidates": _fetch_all_candidates(run_id)}


@app.get("/analyze/{run_id}/insights")
def get_insights(run_id: str):
    """Tavily 기반 최신 상권·개발·경쟁 인사이트를 반환한다."""
    return {"insights": get_web_insights(run_id)}


@app.get("/analyze/{run_id}/rejections")
def get_rejections(run_id: str):
    return json.loads(get_rejection_log({"run_id": run_id}, run_id))


@app.get("/health")
def health():
    return {"status": "ok"}
