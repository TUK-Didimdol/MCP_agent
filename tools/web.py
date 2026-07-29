import json
import os
import sqlite3

import requests

from config import DB_PATH, TAVILY_SEARCH_URL
from districts import get_adjacent_districts

_TAVILY_KEY = os.getenv("TAVILY_API_KEY", "YOUR_KEY")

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
                    "description": "검색 쿼리 (예: '강남구 물류센터 상권 2024')",
                }
            },
            "required": ["query"],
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


def search_web(args: dict, run_id: str) -> str:
    query = args["query"]
    print(f"    └ 웹 검색: '{query}'")
    try:
        res = requests.post(
            TAVILY_SEARCH_URL,
            json={
                "api_key":        _TAVILY_KEY,
                "query":          query,
                "search_depth":   "basic",
                "max_results":    5,
                "include_answer": True,
            },
            timeout=10,
        )
        res.raise_for_status()
        data    = res.json()
        answer  = data.get("answer", "")
        results = data.get("results", [])
        summary = answer or " / ".join(r.get("content", "")[:100] for r in results[:3])
        print(f"    └ 검색 완료 ({len(results)}개 결과)")
        return json.dumps({
            "query":   query,
            "summary": summary,
            "sources": [r.get("url", "") for r in results[:3]],
        }, ensure_ascii=False)
    except Exception as e:
        print(f"    └ Tavily 오류: {e}")
        return json.dumps({
            "query":   query,
            "summary": "",
            "sources": [],
            "error":   "웹 검색에 실패했습니다. 검색 결과를 사용할 수 없습니다.",
        }, ensure_ascii=False)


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
    print(f"    └ 탈락 기록 {len(logs)}개")
    return json.dumps({"logs": logs}, ensure_ascii=False)
