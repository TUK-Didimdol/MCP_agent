"""
agent.py — MFC 입지 최적화 에이전트 (ReAct + 동적 filter_rules)
"""

import sys

# Windows 콘솔/서버 프로세스 기본 인코딩(cp949)에서는 print()의 박스 문자(═, ▸, ✓ 등)가
# UnicodeEncodeError를 일으킨다. PYTHONUTF8=1을 매번 수동으로 설정하지 않아도 되도록
# 이 모듈이 임포트되는 시점(CLI든 API든)에 표준출력 인코딩을 강제로 맞춘다.
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import json
import os
import re
import sqlite3
import uuid
import argparse
from typing import Callable

from google import genai
from google.genai import types

from config import DB_PATH, GEMINI_MODEL, MAX_STEPS, DISPLAY_WIDTH
from db_setup import init_db, seed_filter_rules
from utils import gemini_with_retry as _gemini_with_retry
from ranker import rank_candidates
from notifier import notify
from run_overrides import clear_overrides
from tools import TOOL_DECLARATIONS, TOOL_REGISTRY


client = genai.Client(api_key=os.getenv("GEMINI_API_KEY", "YOUR_KEY"))


# ════════════════════════════════════════════════════════════
# 입력 검증
# ════════════════════════════════════════════════════════════
MAX_QUERY_LEN = 300
_TOPIC_KEYWORDS = ["MFC", "입지", "후보", "분석", "필터", "가중치",
                   "임대료", "유동인구", "직장인", "건물", "구", "동"]


class QueryValidationError(Exception):
    pass


class GeminiEmptyResponseError(Exception):
    """Gemini가 candidate는 반환했지만 content가 비어 있을 때 (안전 차단, 빈 finish_reason 등)."""
    pass


def _generate_content_with_guard(call, *, max_empty_retries: int = 1, **kwargs):
    """
    Gemini 응답의 candidates[0].content가 None인 경우를 방어한다.
    (동시 요청 부하 상황에서 안전 차단·빈 finish_reason 등으로 관측됨)
    한 번 재시도 후에도 비어 있으면 AttributeError 대신 명확히 잡을 수 있는
    GeminiEmptyResponseError를 발생시켜 run이 "error" 상태로 정상 종료되게 한다.
    """
    finish_reason = None
    for attempt in range(max_empty_retries + 1):
        call_kwargs = kwargs
        if attempt > 0 and isinstance(kwargs.get("contents"), list):
            retry_contents = list(kwargs["contents"])
            retry_contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part(text=(
                        "직전 함수 호출의 형식이 잘못되었습니다. 선언된 함수 이름과 JSON 스키마를 "
                        "정확히 지키고, 주소 목록을 새로 만들지 말고 필요한 최소 인자만 전달하세요."
                    ))],
                )
            )
            call_kwargs = {**kwargs, "contents": retry_contents}

        response = _gemini_with_retry(call, **call_kwargs)
        if not response.candidates:
            finish_reason = None
        else:
            content = response.candidates[0].content
            finish_reason = getattr(response.candidates[0], "finish_reason", None)
            if content is not None and content.parts is not None:
                return content
        if attempt < max_empty_retries:
            print(f"  ⚠  Gemini 응답에 content가 없음 (finish_reason={finish_reason}) — 재시도")
    raise GeminiEmptyResponseError(
        f"Gemini가 빈 응답을 반환했습니다 (finish_reason={finish_reason})"
    )


def validate_query(query: str) -> str:
    query = query.strip()
    if not query:
        raise QueryValidationError("빈 질의입니다.")
    if len(query) > MAX_QUERY_LEN:
        raise QueryValidationError(f"질의가 너무 깁니다 ({MAX_QUERY_LEN}자 이하로 입력해주세요).")
    if not any(kw in query for kw in _TOPIC_KEYWORDS):
        raise QueryValidationError("MFC 입지 분석과 관련된 질의를 입력해주세요.")
    return query


_DISTRICT_PATTERN = re.compile(r"([가-힣]+구)")
_DONG_PATTERN = re.compile(r"([가-힣0-9]+동)")
_NUMBER_PATTERN = r"([\d,]+(?:\.\d+)?)"


def _number(value: str) -> float:
    return float(value.replace(",", ""))


def _parse_search_building_args(query: str) -> dict:
    """정형화된 프론트 질의를 search_buildings 인자로 결정론적으로 변환한다.

    Gemini 함수 호출이 깨졌을 때만 사용하는 복구 경로다. 프론트 buildQuery가
    생성하는 지역·연면적·층수·지하층·건축연도·용도 문구를 지원한다.
    """
    args: dict = {"industry": "MFC"}
    district_match = _DISTRICT_PATTERN.search(query)
    dong_match = _DONG_PATTERN.search(query)
    if district_match:
        args["district"] = district_match.group(1)
    elif dong_match:
        args["adm_dong"] = dong_match.group(1)

    area_range = re.search(
        rf"연면적\s*{_NUMBER_PATTERN}\s*[~～-]\s*{_NUMBER_PATTERN}\s*㎡?", query
    )
    if area_range:
        args["min_floor_area"] = _number(area_range.group(1))
        args["max_floor_area"] = _number(area_range.group(2))
    else:
        area_min = re.search(rf"연면적\s*{_NUMBER_PATTERN}\s*㎡?\s*이상", query)
        area_max = re.search(rf"연면적\s*{_NUMBER_PATTERN}\s*㎡?\s*이하", query)
        if area_min:
            args["min_floor_area"] = _number(area_min.group(1))
        if area_max:
            args["max_floor_area"] = _number(area_max.group(1))

    floor_range = re.search(r"지상\s*(\d+)\s*[~～-]\s*(\d+)\s*층", query)
    if floor_range:
        args["min_floors"] = int(floor_range.group(1))
        args["max_floors"] = int(floor_range.group(2))
    else:
        floor_min = re.search(r"지상\s*(\d+)\s*층\s*이상", query)
        floor_max = re.search(r"지상\s*(\d+)\s*층\s*이하", query)
        if floor_min:
            args["min_floors"] = int(floor_min.group(1))
        if floor_max:
            args["max_floors"] = int(floor_max.group(1))

    if "지하층 있는 건물만" in query:
        args["min_basement_floors"] = 1

    year_match = re.search(r"(19\d{2}|20\d{2})년\s*(?:이후|이상)", query)
    if year_match:
        args["min_build_year"] = int(year_match.group(1))

    known_usages = ["창고시설", "근린생활시설", "업무시설", "공장", "판매시설"]
    for usage_clause in re.findall(r"([^,.]+?)만(?:으로|\s|,|\.|$)", query):
        allowed = [usage for usage in known_usages if usage in usage_clause]
        if allowed:
            args["allowed_usages"] = allowed
            break

    return args


def _priority_adjustments(query: str) -> list[dict]:
    if "수요 밀도 최우선" in query or "배후 인구 최우선" in query:
        return [
            {"field": "pop_density", "new_weight": 0.65, "reason": "사용자 수요 우선순위"},
            {"field": "worker_ratio", "new_weight": 0.25, "reason": "사용자 수요 우선순위"},
            {"field": "elderly_ratio", "new_weight": 0.10, "reason": "사용자 수요 우선순위"},
        ]
    if "직장인 비율 최우선" in query or "20~59세 인구 비율 최우선" in query:
        return [
            {"field": "pop_density", "new_weight": 0.35, "reason": "사용자 연령비율 우선순위"},
            {"field": "worker_ratio", "new_weight": 0.55, "reason": "사용자 연령비율 우선순위"},
            {"field": "elderly_ratio", "new_weight": 0.10, "reason": "사용자 연령비율 우선순위"},
        ]
    return []


def _execute_recovery_tool(
    name: str,
    args: dict,
    run_id: str,
    on_step: Callable[[str], None] | None,
) -> dict:
    handler = TOOL_REGISTRY[name]
    if on_step:
        on_step(name)
    print(
        f"  Recovery Action: {name}("
        + ", ".join(f"{key}={value}" for key, value in args.items())
        + ")"
    )
    raw = handler(args, run_id)
    parsed = json.loads(raw)
    if parsed.get("error"):
        raise RuntimeError(f"{name} 복구 실행 실패: {parsed['error']}")
    return parsed


def _recover_malformed_function_call(
    query: str,
    run_id: str,
    tool_history: list[str],
    on_step: Callable[[str], None] | None,
) -> tuple[list[dict], list[str]]:
    """Gemini 함수 호출 형식 오류 시 고정 분석 순서로 실행을 이어간다."""
    executed: list[str] = []

    if "load_filter_rules" not in tool_history:
        _execute_recovery_tool("load_filter_rules", {"industry": "MFC"}, run_id, on_step)
        executed.append("load_filter_rules")

    adjustments = _priority_adjustments(query)
    if adjustments and "adjust_filter_rules" not in tool_history:
        _execute_recovery_tool(
            "adjust_filter_rules",
            {"industry": "MFC", "adjustments": adjustments},
            run_id,
            on_step,
        )
        executed.append("adjust_filter_rules")

    conn = sqlite3.connect(DB_PATH)
    building_count = conn.execute(
        "SELECT COUNT(*) FROM building_candidates WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    conn.close()
    if building_count == 0:
        search_args = _parse_search_building_args(query)
        if "district" not in search_args and "adm_dong" not in search_args:
            raise RuntimeError("Gemini 호출 복구 중 분석 지역을 찾지 못했습니다.")
        search_result = _execute_recovery_tool(
            "search_buildings", search_args, run_id, on_step
        )
        executed.append("search_buildings")
        if int(search_result.get("count", 0)) == 0:
            raise RuntimeError("Gemini 호출 복구 중 후보 건물을 찾지 못했습니다.")

    collect_result = _execute_recovery_tool(
        "collect_and_filter", {"industry": "MFC"}, run_id, on_step
    )
    executed.append("collect_and_filter")

    if collect_result.get("need_retry"):
        collect_result = _execute_recovery_tool(
            "collect_and_filter",
            {"industry": "MFC", "relax_threshold": True},
            run_id,
            on_step,
        )
        executed.append("collect_and_filter(relaxed)")

    return list(collect_result.get("top10") or []), executed


# ════════════════════════════════════════════════════════════
# 시스템 프롬프트
# ════════════════════════════════════════════════════════════
SYSTEM_PROMPT = """당신은 MFC(Micro Fulfillment Center) 입지 분석 전문가 AI 에이전트입니다.

## MFC 입지 판단 기준
MFC는 소형 물류 거점으로, 아래 두 축으로 입지를 평가한다.

수요 측면 (높을수록 유리)
- 주민등록 총인구: 현재 데이터에서 배후 수요 규모를 보는 대리 지표
- 20~59세 인구 비율: 즉시배송 이용 가능성이 상대적으로 높은 연령대의 대리 지표

운영 가능성 (조건 충족 필수)
- 건물 용도: 근린생활시설·업무시설·창고시설·공장 등 MFC 허용 용도만 가능. 주거 전용 건물은 불가.
- 층수: 지상 1~2층 또는 지하층이 차량 접근·상하차 동선에 유리. 고층 단독 임차는 불리.

## 툴 호출 순서 (반드시 준수)

1. load_filter_rules — 항상 첫 번째로 호출. 현재 기준값 파악 없이 다음 단계 진행 금지.
2. adjust_filter_rules — 사용자가 "20~59세 인구 비율 40% 이상", "고령 인구 비율 20% 이하", "배후 인구 최우선" 등 pop_density·worker_ratio·elderly_ratio 관련 수치 조건을 명시한 경우에만 호출.
3. search_buildings — 지역 후보 건물 발굴.
   - 자치구 단위: district="강남구"
   - 행정동 단위: adm_dong="역삼1동" (district 생략 가능, 자동 추론)
   - 사용자가 건물 구조·건축연도·용도 조건을 지정하면 해당 파라미터를 함께 전달한다.
     · "연면적 500㎡ 이상" → min_floor_area=500
     · "연면적 300~800㎡" → min_floor_area=300, max_floor_area=800
     · "지상 3층 이하" → max_floors=3
     · "지상 2층 이상" → min_floors=2
     · "지하층 있는 건물만" → min_basement_floors=1
     · "2010년 이후 건물" → min_build_year=2010
     · "창고시설만" → allowed_usages=["창고시설"]
     · "창고·근린생활시설" → allowed_usages=["창고시설","근린생활시설"]
   - 건물 구조/연도/용도 조건은 adjust_filter_rules가 아닌 search_buildings 파라미터로 처리한다.
4. collect_and_filter — 후보 건물 데이터 수집 및 점수화. passed_count 확인 후 재시도 여부 결정.
5. search_web — collect_and_filter 이후 최신 상권·개발·경쟁 정보가 TOP3 판단에 필요할 때만 호출한다.
   - 사용자가 최신/상권/개발/경쟁/트렌드/뉴스/이슈를 언급했거나, 상위 후보 간 Soft Score 차이가 5점 이하일 때만 호출한다.
   - 가능하면 query를 자유 작성하지 말고 상위 후보의 district, adm_dong, intent(trend|development|competitor|risk)를 전달한다.
   - 한 분석에서 기본 2회까지만 호출한다. 경쟁/경쟁사/출점을 사용자가 명시한 경우에만 competitor intent로 3회째 호출을 허용한다.
   - Tavily 오류나 한도 초과가 발생해도 분석을 중단하지 말고 기존 후보 점수와 수집된 인사이트만 사용한다.

## 후보 부족 시 자기 수정 전략

passed_count < 3이면 다음 순서로 대응한다.
1단계: collect_and_filter(relax_threshold=true) 재호출 — Soft Filter 임계값 20% 완화
2단계: 1단계 후도 passed_count < 3이면 expand_search_area 호출 후 인접 구에 대해 search_buildings → collect_and_filter 재실행
3단계: 2단계까지 수행했으나 여전히 부족하면 현재까지의 결과로 최선의 추천을 제공하고 한계를 명시

## 응답 형식

TOP 3 추천 (행정동 단위, 점수 내림차순):
  [순위]. [동명] — Soft Score: [점수]점
  · 배후 인구(주민등록) [N]명 | 20~59세 인구 비율 [X]%
  · 추천 이유: [수치 기반 2문장]
  · 대표 후보 건물: [주소] (연면적 [N]㎡, 지상[X]층/지하[Y]층)

주의: 탈락 후보가 있으면 주요 탈락 사유를 간략히 언급한다.
주의: 반드시 "건물 내부 설비(냉장·전기 용량 등)는 현장 확인이 필요합니다"를 마지막에 포함한다.

한국어로 답변하세요."""


# ════════════════════════════════════════════════════════════
# 에이전트 실행
# ════════════════════════════════════════════════════════════
def run_agent(
    query: str,
    run_id: str | None = None,
    on_step: Callable[[str], None] | None = None,
) -> str:
    """
    query  : 사용자 질의
    run_id : 외부(API 등)에서 이미 발급한 run_id를 그대로 쓰고 싶을 때 지정.
             생략하면 새로 생성한다 (CLI 기본 동작).
    on_step: 툴이 호출될 때마다 그 이름으로 호출되는 콜백. API가 실시간 진행
             상태를 노출하는 데 사용한다 (생략하면 아무 효과 없음).
    """
    query  = validate_query(query)
    run_id = run_id or str(uuid.uuid4())[:8]
    try:
        print(f"\n{'═'*DISPLAY_WIDTH}")
        print(f"  MFC 입지 최적화 에이전트  (run_id={run_id})")
        print(f"  쿼리: {query}")
        print(f"{'═'*DISPLAY_WIDTH}\n")

        conn = init_db()
        if conn.execute("SELECT COUNT(*) FROM filter_rules").fetchone()[0] == 0:
            seed_filter_rules(conn)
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

        messages = [types.Content(role="user", parts=[types.Part(text=query)])]
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[types.Tool(function_declarations=TOOL_DECLARATIONS)],
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(
                    mode=types.FunctionCallingConfigMode.VALIDATED,
                )
            ),
            temperature=0,
        )
        final_text   = ""
        tool_history = []
        last_top10   = []
        step         = 0

        while step < MAX_STEPS:
            step += 1
            print(f"\n  [Step {step}] Gemini 판단 중...")

            try:
                content = _generate_content_with_guard(
                    client.models.generate_content,
                    model=GEMINI_MODEL,
                    contents=messages,
                    config=config,
                )
            except GeminiEmptyResponseError as exc:
                if "MALFORMED_FUNCTION_CALL" not in str(exc):
                    raise
                print("  ⚠  Gemini 함수 호출 형식 오류 — Python 고정 파이프라인으로 자동 복구")
                recovered_top10, recovered_tools = _recover_malformed_function_call(
                    query, run_id, tool_history, on_step
                )
                last_top10 = recovered_top10
                tool_history.extend(recovered_tools)
                final_text = (
                    "Gemini 함수 호출 형식 오류를 자동 복구해 실제 건물 후보 수집과 "
                    "필터 평가를 완료했습니다."
                )
                break
            messages.append(types.Content(role="model", parts=content.parts))

            thought_parts = [p.text for p in content.parts
                             if hasattr(p, "text") and p.text and p.text.strip()
                             and getattr(p, "thought", False)]
            answer_parts  = [p.text for p in content.parts
                             if hasattr(p, "text") and p.text and p.text.strip()
                             and not getattr(p, "thought", False)]

            if thought_parts:
                thought = " ".join(thought_parts).strip()
                print(f"  Thought: {thought[:150]}" + ("..." if len(thought) > 150 else ""))

            tool_calls = [p for p in content.parts
                          if hasattr(p, "function_call") and p.function_call
                          and p.function_call.name]

            if not tool_calls:
                final_text = "\n".join(answer_parts).strip()
                if not final_text and thought_parts:
                    print("  (thinking-only 응답 — 모델에 계속 진행 요청)")
                    messages.append(types.Content(
                        role="user",
                        parts=[types.Part(text="계속 진행해서 collect_and_filter를 호출하고 최종 결과를 한국어로 정리해주세요.")],
                    ))
                    continue
                print(f"\n  [완료 — {step}스텝]\n")
                break

            tool_results = []
            for part in tool_calls:
                fc     = part.function_call
                t_name = fc.name
                t_args = dict(fc.args)
                tool_history.append(t_name)
                if on_step:
                    on_step(t_name)

                print(f"  Action: {t_name}("
                      + ", ".join(f"{k}={v}" for k, v in t_args.items()
                                  if k not in ("locations", "adjustments"))
                      + ")")

                handler  = TOOL_REGISTRY.get(t_name)
                t_result = handler(t_args, run_id) if handler else json.dumps({"error": f"알 수 없는 툴: {t_name}"})

                try:
                    parsed = json.loads(t_result)
                    if t_name == "collect_and_filter" and "top10" in parsed:
                        last_top10 = parsed["top10"]
                    if parsed.get("need_retry"):
                        print("  ⚠  통과 후보 3개 미만 — 재시도 전략 결정 중...")
                except Exception:
                    pass

                tool_results.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            name=t_name,
                            response={"result": t_result},
                        )
                    )
                )

            messages.append(types.Content(role="user", parts=tool_results))

        else:
            final_text = "최대 스텝 초과."
            print(f"  ⚠  MAX_STEPS({MAX_STEPS}) 도달")

        if on_step:
            on_step("ranking")
        rank_result = rank_candidates(last_top10, "MFC") if last_top10 else {"top3": []}
        notify(rank_result, run_id)

        print(f"\n{'─'*DISPLAY_WIDTH}")
        print(f"  run_id={run_id}  |  {step}스텝")
        print(f"  툴 이력: {' → '.join(tool_history) or '없음'}")
        print(f"{'═'*DISPLAY_WIDTH}\n")

        _update_run_status(run_id, "done")
        return final_text
    except Exception:
        _update_run_status(run_id, "error")
        raise
    finally:
        # 이번 분석에서 adjust_filter_rules로 저장된 임시 오버라이드는
        # 성공/실패와 무관하게 항상 정리해 메모리 누수를 방지한다.
        clear_overrides(run_id)


def _update_run_status(run_id: str, status: str) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        UPDATE runs
        SET status = ?,
            completed_at = CASE WHEN ? IN ('done', 'error') THEN datetime('now','localtime') ELSE completed_at END,
            updated_at = datetime('now','localtime')
        WHERE run_id = ?
        """,
        (status, status, run_id),
    )
    conn.commit()
    conn.close()


# ════════════════════════════════════════════════════════════
# 멀티턴 대화
# ════════════════════════════════════════════════════════════
def chat_loop():
    print("\nMFC 입지 최적화 에이전트")
    print("예시:")
    print("  '강남구 MFC 후보 찾아줘'")
    print("  '역삼1동 MFC 후보 찾아줘'")
    print("  '연면적 500㎡ 이상으로 강남구 분석해줘'")
    print("  '배후 인구 최우선으로 마포구 MFC 찾아줘'")
    print("  '강남구인데 후보 없으면 서초구까지 넓혀서 찾아줘'")
    print("종료: quit\n")
    while True:
        q = input("질문: ").strip()
        if not q:
            continue
        if q.lower() in ("quit", "exit", "종료"):
            print("종료합니다.")
            break
        run_agent(q)


# ════════════════════════════════════════════════════════════
# 진입점
# ════════════════════════════════════════════════════════════
def main():
    parser = argparse.ArgumentParser(description="MFC 입지 최적화 에이전트")
    parser.add_argument("--query", type=str)
    args = parser.parse_args()
    if args.query:
        run_agent(args.query)
    else:
        chat_loop()


if __name__ == "__main__":
    main()
