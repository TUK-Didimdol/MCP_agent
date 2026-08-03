"""
ranker.py — Gemini API 순위화 모듈
Soft Filter 통과 TOP 10 후보를 Gemini에게 넘겨
최종 순위와 추천 이유를 자연어로 생성한다.
"""

import os
import sqlite3
import json
import httpx
from google import genai
from google.genai import errors as genai_errors

from config import DB_PATH, GEMINI_MODEL
from tools.web import get_web_insights
from utils import gemini_with_retry

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY", "YOUR_GEMINI_API_KEY"))

MFC_CONTEXT = (
    "MFC(Micro Fulfillment Center)는 퀵커머스 수요 밀도와 물류 운영 가능 여부가 핵심입니다. "
    "주민등록 총인구·20~59세 인구 비율이 현재 데이터에서 수요 대리 지표로 유효하며, "
    "근린생활·업무·창고 용도 건물에서만 운영 가능합니다."
)


def _fallback_top3(candidates: list[dict], reason: str) -> list[dict]:
    return [
        {
            "rank": index + 1,
            "address": candidate["address"],
            "score": candidate.get("soft_score", 0),
            "reason": reason,
        }
        for index, candidate in enumerate(candidates[:3])
    ]


def _sanitize_top3(items: list[dict], candidates: list[dict]) -> list[dict]:
    """Gemini 결과를 실제 후보 주소로 제한하고 누락분은 결정론적으로 채운다."""
    candidate_by_address = {candidate["address"]: candidate for candidate in candidates}
    selected: list[dict] = []
    used_addresses: set[str] = set()

    for item in items:
        if not isinstance(item, dict):
            continue
        address = item.get("address")
        if not isinstance(address, str) or not address.strip():
            continue
        candidate = candidate_by_address.get(address)
        if not candidate or address in used_addresses or len(selected) >= 3:
            continue
        used_addresses.add(address)
        reason = item.get("reason")
        selected.append({
            "rank": len(selected) + 1,
            "address": address,
            "score": candidate.get("soft_score", 0),
            "reason": (
                reason.strip()
                if isinstance(reason, str) and reason.strip()
                else "후보 지표를 종합해 선정했습니다."
            ),
        })

    for candidate in candidates:
        address = candidate["address"]
        if address in used_addresses or len(selected) >= 3:
            continue
        used_addresses.add(address)
        selected.append({
            "rank": len(selected) + 1,
            "address": address,
            "score": candidate.get("soft_score", 0),
            "reason": "Soft Filter 점수 기준으로 보완 선정했습니다.",
        })
    return selected


def _format_web_insights(insights: list[dict]) -> str:
    if not insights:
        return "수집된 웹 인사이트 없음"
    lines = []
    for item in insights[:9]:
        area = " ".join(part for part in (item.get("district"), item.get("adm_dong")) if part)
        sources = item.get("sources") or []
        source_text = ", ".join(sources[:2]) if sources else "출처 없음"
        summary = item.get("summary") or item.get("error") or "요약 없음"
        lines.append(
            f"- [{item.get('intent', 'general')}] {area or '지역 미상'}: {summary}\n"
            f"  출처: {source_text}"
        )
    return "\n".join(lines)


def _build_prompt(candidates: list[dict], industry: str, web_insights: list[dict] | None = None) -> str:
    cand_lines = []
    for i, c in enumerate(candidates, 1):
        worker = c.get("worker_ratio")
        floor_area = c.get("floor_area")
        floors = c.get("floors")
        basement = c.get("basement_floors")
        population_scope = (
            " (자치구 행정동 중앙값 근사)"
            if c.get("population_match_level") == "district_median_proxy"
            else ""
        )
        line = (
            f"{i}. 주소: {c['address']}\n"
            f"   - 배후 인구(주민등록){population_scope}: {c.get('pop_density', 0):,.0f}명"
            + (f"  20~59세 인구 비율: {worker:.1%}" if worker is not None else "")
            + f"\n   - Soft Filter 점수: {c.get('soft_score', 0):.1f}점"
            + (f"\n   - 연면적: {floor_area:,.0f}㎡" if floor_area else "")
            + (f"  지상 {int(floors)}층" if floors is not None else "")
            + (f" / 지하 {int(basement)}층" if basement is not None else "")
        )
        cand_lines.append(line)

    candidates_text = "\n".join(cand_lines)
    web_insights_text = _format_web_insights(web_insights or [])

    return f"""당신은 소상공인 창업 입지 분석 전문가입니다.

[업종]
{industry}

[업종 특성]
{MFC_CONTEXT}

[후보지 목록 (Soft Filter 점수 상위 {len(candidates)}개)]
{candidates_text}

[최신 웹 인사이트]
{web_insights_text}

[요청]
위 후보지를 종합적으로 검토하여 TOP 3를 선정하고 각각의 추천 이유를 작성해주세요.
수치 점수 외에 업종 특성과 최신 웹 인사이트를 고려한 정성적 판단을 포함해주세요.

주의:
- 지번 번호(예: '123-45') 자체는 입지의 장단점과 무관한 단순 식별자입니다.
  "구체적인 지번이라 위치 파악이 용이하다" 같은 이유는 쓰지 마세요.
- Soft Filter 점수가 동일한 후보들은 실제로 동일한 조건(동일 행정동의 배후 인구·20~59세 비율)을
  공유하는 것입니다. 이 경우 연면적·층수·지하층 여부 등 건물 특성 차이로 구분하고,
  건물 특성마저 비슷하다면 "두 후보는 입지 조건이 사실상 동일하다"고 솔직하게 밝히세요.

반드시 아래 JSON 형식으로만 응답하세요. 다른 텍스트는 포함하지 마세요.
{{
  "top3": [
    {{
      "rank": 1,
      "address": "주소",
      "score": 점수,
      "reason": "추천 이유 (2~3문장)"
    }},
    {{
      "rank": 2,
      "address": "주소",
      "score": 점수,
      "reason": "추천 이유 (2~3문장)"
    }},
    {{
      "rank": 3,
      "address": "주소",
      "score": 점수,
      "reason": "추천 이유 (2~3문장)"
    }}
  ]
}}"""


def rank_candidates(
    candidates: list[dict],
    industry:   str,
    top_n:      int = 10,
    db_path:    str = DB_PATH,
) -> dict:
    """Soft Filter 통과 후보를 Gemini로 순위화한다. { "top3": [...], "raw_response": "..." } 반환."""
    top_candidates = candidates[:top_n]
    if not top_candidates:
        print("  [ranker] 후보 없음")
        return {"top3": [], "summary": "후보 없음", "raw_response": ""}

    print(f"\n[Gemini 순위화] '{industry}' 후보 {len(top_candidates)}개 분석 중...")

    run_id = candidates[0].get("run_id") if candidates else None
    web_insights = get_web_insights(run_id) if run_id else []
    prompt   = _build_prompt(top_candidates, industry, web_insights)
    raw = ""
    try:
        response = gemini_with_retry(
            client.models.generate_content,
            model=GEMINI_MODEL,
            contents=prompt,
        )
        raw = (response.text or "").strip()
        clean = raw.replace("```json", "").replace("```", "").strip()
        result = json.loads(clean)
        if not isinstance(result, dict) or not isinstance(result.get("top3"), list):
            raise ValueError("Gemini 응답이 top3 배열을 가진 JSON 객체가 아닙니다.")
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        print(f"  [ranker] JSON 형식 오류: {e}\n  raw: {raw[:200]}")
        result = {
            "top3": _fallback_top3(
                top_candidates,
                "Soft Filter 점수 기준 자동 선정 (Gemini 응답 형식 오류)",
            ),
        }
    except (genai_errors.ServerError, genai_errors.ClientError) as e:
        code = getattr(e, "code", 0) or 0
        if isinstance(e, genai_errors.ClientError) and code not in (429,):
            raise
        print(f"  [ranker] Gemini API 오류 — 결정론적 순위로 대체: {e}")
        result = {
            "top3": _fallback_top3(
                top_candidates,
                "AI 순위화 일시 오류로 Soft Filter 점수 기준 자동 선정",
            ),
        }
    except (httpx.TimeoutException, httpx.TransportError, TimeoutError, ConnectionError) as e:
        print(f"  [ranker] Gemini 연결 오류 — 결정론적 순위로 대체: {e}")
        result = {
            "top3": _fallback_top3(
                top_candidates,
                "AI 연결 일시 오류로 Soft Filter 점수 기준 자동 선정",
            ),
        }

    raw_top3 = result.get("top3", [])
    result["top3"] = _sanitize_top3(raw_top3 if isinstance(raw_top3, list) else [], top_candidates)

    result["raw_response"] = raw

    # DB final_rank 업데이트
    conn   = sqlite3.connect(db_path)
    cur    = conn.cursor()
    for item in result.get("top3", []):
        cur.execute("""
            UPDATE candidates SET final_rank = ?, final_reason = ?
            WHERE address = ? AND industry = ? AND (run_id = ? OR ? IS NULL)
        """, (item["rank"], item.get("reason", ""), item["address"], industry, run_id, run_id))
    conn.commit()
    conn.close()

    print("  [Gemini] 순위화 완료")
    return result


# ── 실행 예시 ──────────────────────────────────────────────
if __name__ == "__main__":
    dummy_scored = [
        {"run_id": "test", "address": "서울 영등포구 여의도동 OO빌딩 1F",
         "pop_density": 33981, "worker_ratio": 0.52, "soft_score": 71.9},
        {"run_id": "test", "address": "서울 영등포구 문래동 OO빌딩 1F",
         "pop_density": 31064, "worker_ratio": 0.48, "soft_score": 68.1},
        {"run_id": "test", "address": "서울 영등포구 당산동 OO빌딩 1F",
         "pop_density": 21073, "worker_ratio": 0.35, "soft_score": 58.2},
    ]
    result = rank_candidates(dummy_scored, "MFC")
    for item in result.get("top3", []):
        print(f"  {item['rank']}위  {item['address']}  {item['score']:.1f}점")
        print(f"     {item['reason']}")
