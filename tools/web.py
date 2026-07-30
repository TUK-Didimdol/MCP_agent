import json
import os
import sqlite3

import requests

from config import DB_PATH, TAVILY_SEARCH_URL
from districts import get_adjacent_districts

_TAVILY_KEY = os.getenv("TAVILY_API_KEY", "YOUR_KEY")
_TAVILY_INTENTS = {"trend", "competitor", "development", "risk", "general"}
_INSIGHT_KEYWORDS = ("최신", "상권", "호재", "개발", "경쟁", "트렌드", "뉴스", "이슈")
_COMPETITOR_KEYWORDS = ("경쟁", "경쟁사", "출점")
_TAVILY_TIMEOUT_SECONDS = 4
_MAX_VISIBLE_INSIGHTS = 3

DECLARATIONS = [
    {
        "name": "search_web",
        "description": (
            "Tavily API로 실시간 웹 검색을 수행한다. "
            "상권 트렌드, 개발 호재, 경쟁사 동향 등 DB에 없는 최신 정보를 수집할 때 사용한다."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "검색 쿼리. 생략하면 district/adm_dong/intent로 템플릿을 만든다.",
                },
                "district": {
                    "type": "string",
                    "description": "검색 대상 자치구명 (예: 강남구)",
                },
                "adm_dong": {
                    "type": "string",
                    "description": "검색 대상 행정동/법정동명 (예: 역삼1동)",
                },
                "intent": {
                    "type": "string",
                    "description": "검색 목적: trend, competitor, development, risk, general 중 하나",
                },
            },
        },
    },
    {
        "name": "expand_search_area",
        "description": "현재 지역 후보가 부족할 때 인접 자치구로 검색 범위를 확장한다.",
        "parameters": {
            "type": "object",
            "properties": {
                "industry":          {"type": "string"},
                "original_district": {"type": "string", "description": "원래 분석 지역"},
            },
            "required": ["industry", "original_district"],
        },
    },
    {
        "name": "get_rejection_log",
        "description": "탈락 후보의 탈락 사유를 조회한다. 사용자가 이유를 물을 때 호출.",
        "parameters": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"}
            },
            "required": ["run_id"],
        },
    },
]


def _build_query(district: str = "", adm_dong: str = "", intent: str = "general") -> str:
    area = " ".join(part for part in (district, adm_dong) if part).strip() or "서울"
    templates = {
        "trend": "{area} 상권 변화 퀵커머스 배달 수요 최신 한국어",
        "competitor": "{area} 퀵커머스 배달 대형마트 물류 경쟁사 출점 한국어",
        "development": "{area} 개발 호재 재개발 교통 호재 업무지구 최신 한국어",
        "risk": "{area} 교통 혼잡 민원 물류센터 규제 상권 리스크 한국어",
        "general": "{area} MFC 입지 상권 변화 개발 호재 퀵커머스 한국어",
    }
    return templates.get(intent, templates["general"]).format(area=area)


def _korean_score(text: str) -> int:
    return sum(1 for ch in text if "가" <= ch <= "힣")


def _latin_score(text: str) -> int:
    return sum(1 for ch in text if ("a" <= ch.lower() <= "z"))


def _is_korean_readable(text: str) -> bool:
    korean = _korean_score(text)
    latin = _latin_score(text)
    return korean >= 20 and korean >= latin


def _compact_text(text: str, max_length: int = 220) -> str:
    normalized = " ".join(text.split())
    return normalized[:max_length].rstrip() + ("..." if len(normalized) > max_length else "")


def _pick_korean_summary(answer: str, results: list[dict]) -> str:
    if answer and _is_korean_readable(answer):
        return _compact_text(answer)

    snippets = [
        str(item.get("content", ""))
        for item in results
        if _is_korean_readable(str(item.get("content", "")))
    ]
    if not snippets:
        return ""
    return _compact_text(" ".join(snippets[:2]))


def _save_web_insight(
    run_id: str,
    district: str,
    adm_dong: str,
    intent: str,
    query: str,
    summary: str,
    sources: list[str],
    error: str | None = None,
) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS web_insights (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id       TEXT NOT NULL,
            district     TEXT,
            adm_dong     TEXT,
            intent       TEXT NOT NULL,
            query        TEXT NOT NULL,
            summary      TEXT,
            sources      TEXT NOT NULL DEFAULT '[]',
            error        TEXT,
            created_at   TEXT DEFAULT (datetime('now','localtime'))
        )
    """)
    conn.execute("""
        INSERT INTO web_insights
            (run_id, district, adm_dong, intent, query, summary, sources, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        run_id,
        district or None,
        adm_dong or None,
        intent,
        query,
        summary,
        json.dumps(sources, ensure_ascii=False),
        error,
    ))
    conn.commit()
    conn.close()


def get_web_insights(run_id: str, db_path: str = DB_PATH) -> list[dict]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS web_insights (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id       TEXT NOT NULL,
            district     TEXT,
            adm_dong     TEXT,
            intent       TEXT NOT NULL,
            query        TEXT NOT NULL,
            summary      TEXT,
            sources      TEXT NOT NULL DEFAULT '[]',
            error        TEXT,
            created_at   TEXT DEFAULT (datetime('now','localtime'))
        )
    """)
    rows = conn.execute("""
        SELECT district, adm_dong, intent, query, summary, sources, error, created_at
        FROM web_insights
        WHERE run_id = ?
        ORDER BY id DESC
    """, (run_id,)).fetchall()
    conn.close()
    insights = []
    seen: set[tuple[str | None, str | None, str]] = set()
    for row in rows:
        item = dict(row)
        summary = item.get("summary") or ""
        if not _is_korean_readable(summary):
            continue
        key = (item.get("district"), item.get("adm_dong"), item.get("intent"))
        if key in seen:
            continue
        seen.add(key)
        try:
            item["sources"] = json.loads(item["sources"] or "[]")
        except json.JSONDecodeError:
            item["sources"] = []
        insights.append(item)
        if len(insights) >= _MAX_VISIBLE_INSIGHTS:
            break
    return list(reversed(insights))


def search_web(args: dict, run_id: str) -> str:
    district = args.get("district", "")
    adm_dong = args.get("adm_dong", "")
    intent = args.get("intent", "general")
    intent = intent if intent in _TAVILY_INTENTS else "general"
    query = args.get("query") or _build_query(district, adm_dong, intent)
    print(f"    └ 웹 검색: '{query}'")
    if not _TAVILY_KEY or _TAVILY_KEY == "YOUR_KEY":
        error = "TAVILY_API_KEY가 설정되지 않아 웹 검색을 건너뜁니다."
        _save_web_insight(run_id, district, adm_dong, intent, query, "", [], error)
        return json.dumps({
            "query": query, "summary": "", "sources": [], "error": error,
        }, ensure_ascii=False)

    try:
        res = requests.post(
            TAVILY_SEARCH_URL,
            json={
                "api_key":        _TAVILY_KEY,
                "query":          query,
                "search_depth":   "basic",
                "max_results":    3,
                "include_answer": True,
            },
            timeout=_TAVILY_TIMEOUT_SECONDS,
        )
        res.raise_for_status()
        data    = res.json()
        answer  = data.get("answer", "")
        results = data.get("results", [])
        summary = _pick_korean_summary(answer, results)
        sources = [r.get("url", "") for r in results[:3] if r.get("url")]
        _save_web_insight(run_id, district, adm_dong, intent, query, summary, sources)
        print(f"    └ 검색 완료 ({len(results)}개 결과)")
        return json.dumps({
            "query":   query,
            "summary": summary,
            "sources": sources,
        }, ensure_ascii=False)
    except Exception as e:
        error = "웹 검색에 실패했습니다. 검색 결과를 사용할 수 없습니다."
        _save_web_insight(run_id, district, adm_dong, intent, query, "", [], error)
        print(f"    └ Tavily 오류: {e}")
        return json.dumps({
            "query":   query,
            "summary": "",
            "sources": [],
            "error":   error,
        }, ensure_ascii=False)


def should_collect_web_insights(query: str, candidates: list[dict]) -> bool:
    if any(keyword in query for keyword in _INSIGHT_KEYWORDS):
        return True
    top3 = candidates[:3]
    if len(top3) < 2:
        return False
    scores = [float(c.get("soft_score", 0) or 0) for c in top3]
    return max(scores) - min(scores) <= 5


def collect_web_insights_for_candidates(query: str, candidates: list[dict], run_id: str) -> None:
    if not should_collect_web_insights(query, candidates):
        return
    seen: set[tuple[str, str]] = set()
    for cand in candidates[:2]:
        district = str(cand.get("district", "") or "")
        adm_dong = str(cand.get("adm_dong", "") or "")
        key = (district, adm_dong)
        if key in seen:
            continue
        seen.add(key)
        intents = ["trend", "development"]
        if any(keyword in query for keyword in _COMPETITOR_KEYWORDS):
            intents.append("competitor")
        for intent in intents:
            search_web({"district": district, "adm_dong": adm_dong, "intent": intent}, run_id)
        break


def expand_search_area(args: dict, run_id: str) -> str:
    orig     = args["original_district"]
    adjacent = get_adjacent_districts(orig)
    if not adjacent:
        print(f"    └ '{orig}' 인접 구 정보 없음")
        return json.dumps({
            "original_district": orig,
            "expanded_to":       [],
            "message":           f"'{orig}'의 인접 구 정보가 없습니다. 수동으로 인근 구를 지정해주세요.",
        }, ensure_ascii=False)
    print(f"    └ '{orig}' → 인접 {adjacent} 확장")
    return json.dumps({
        "original_district": orig,
        "expanded_to":       adjacent,
        "message":           f"{adjacent}에 대해 search_buildings를 호출하세요.",
    }, ensure_ascii=False)


def get_rejection_log(args: dict, run_id: str) -> str:
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute("""
        SELECT address, stage, field, actual_val, rule_val, reason
        FROM rejection_log WHERE run_id = ? ORDER BY id
    """, (args["run_id"],)).fetchall()
    conn.close()
    logs = [
        {"address": r[0], "stage": r[1], "field": r[2],
         "actual": r[3], "rule": r[4], "reason": r[5]}
        for r in rows
    ]
    for log in logs:
        if (
            log.get("field") == "pop_density"
            and str(log.get("actual")) in ("0", "0.0", "0.00")
            and "pop_density=0.00" in str(log.get("reason", ""))
        ):
            log["reason"] = "생활인구 데이터가 행정동 기준으로 매칭되지 않아 제외 기준을 확인할 수 없습니다."
    print(f"    └ 탈락 기록 {len(logs)}개")
    return json.dumps({"logs": logs}, ensure_ascii=False)
