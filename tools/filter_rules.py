import json
import math
import sqlite3

from config import DB_PATH
from run_overrides import set_override, apply_overrides

ADJUSTABLE_SOFT_FIELDS = {"pop_density", "worker_ratio", "elderly_ratio"}
RATIO_FIELDS = {"worker_ratio", "elderly_ratio"}

DECLARATIONS = [
    {
        "name": "load_filter_rules",
        "description": "DB에서 해당 업종의 Hard/Soft Filter 기준을 불러온다. 분석 시작 전 반드시 호출.",
        "parameters": {
            "type": "object",
            "properties": {
                "industry": {"type": "string", "description": "분석 업종 (MFC 고정)"}
            },
            "required": ["industry"],
        },
    },
    {
        "name": "adjust_filter_rules",
        "description": (
            "사용자 요청에 따라 filter_rules를 동적으로 조정한다. "
            "'65세 이상 비율 20% 이하', '배후 인구 최우선' 같은 "
            "조건을 파싱해서 해당 룰의 value·threshold·weight를 조정한다. "
            "이 조정은 이번 분석(run_id)에만 적용되며 DB나 다른 분석에는 영향을 주지 않는다."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "industry": {"type": "string"},
                "adjustments": {
                    "type": "array",
                    "description": "수정할 룰 목록",
                    "items": {
                        "type": "object",
                        "properties": {
                            "field": {
                                "type": "string",
                                "enum": ["pop_density", "worker_ratio", "elderly_ratio"],
                                "description": "수정할 Soft Filter 필드명",
                            },
                            "new_value":     {"type": "number",  "description": "새 기준값"},
                            "new_threshold": {"type": "number",  "description": "새 제외 임계값 (선택)"},
                            "new_weight":    {"type": "number",  "description": "새 가중치 0~1 (선택)"},
                            "reason":        {"type": "string",  "description": "수정 이유"},
                        },
                        "required": ["field", "reason"],
                    },
                },
            },
            "required": ["industry", "adjustments"],
        },
    },
]


def load_filter_rules(args: dict, run_id: str) -> str:
    industry = args["industry"]
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT filter_type, field, operator, value, weight, threshold, description
        FROM filter_rules WHERE industry = ? ORDER BY filter_type DESC, id
    """, (industry,)).fetchall()
    conn.close()
    if not rows:
        return json.dumps({"error": f"'{industry}' 룰 없음. db_setup.py 실행 필요."})
    rules = [dict(r) for r in rows]
    rules = apply_overrides(rules, run_id)   # 이번 분석에서 이미 조정된 값이 있으면 반영
    print(f"    └ {len(rules)}개 룰 로드")
    return json.dumps({"industry": industry, "rules": rules}, ensure_ascii=False)


def _validate_adjustments(adjustments: list[dict], base_rows: list[dict]) -> tuple[list[dict], str | None]:
    """LLM이 만든 동적 필터 값을 실제 룰의 숫자 범위에 맞게 검증한다."""
    if not isinstance(adjustments, list):
        return [], "adjustments는 배열이어야 합니다."
    base_fields = {
        row["field"]
        for row in base_rows
        if row.get("filter_type") == "soft" and row.get("field") in ADJUSTABLE_SOFT_FIELDS
    }
    validated = []

    for adjustment in adjustments:
        if not isinstance(adjustment, dict):
            return [], "각 adjustment는 객체여야 합니다."
        field = adjustment.get("field", "")
        if field not in base_fields:
            return [], f"조정할 수 없는 필드입니다: {field or '(없음)'}"

        normalized = dict(adjustment)
        for key in ("new_value", "new_threshold", "new_weight"):
            raw = adjustment.get(key)
            if raw is None:
                continue
            if isinstance(raw, bool):
                return [], f"{field}.{key}는 숫자여야 합니다."
            try:
                number = float(raw)
            except (TypeError, ValueError):
                return [], f"{field}.{key}는 숫자여야 합니다: {raw}"
            if not math.isfinite(number):
                return [], f"{field}.{key}는 유한한 숫자여야 합니다."

            if key == "new_weight":
                if not 0 < number <= 1:
                    return [], f"{field}.new_weight는 0보다 크고 1 이하여야 합니다."
            elif field in RATIO_FIELDS:
                if not 0 <= number <= 1:
                    return [], f"{field}.{key}는 0~1 범위여야 합니다."
            elif number < 0:
                return [], f"{field}.{key}는 0 이상이어야 합니다."

            normalized[key] = number

        if not any(normalized.get(key) is not None for key in ("new_value", "new_threshold", "new_weight")):
            return [], f"{field}에 적용할 값이 없습니다."
        validated.append(normalized)

    return validated, None


def adjust_filter_rules(args: dict, run_id: str) -> str:
    """
    filter_rules를 DB에 직접 쓰지 않고 run_overrides에 저장한다.
    조정은 이번 run_id 안에서만 유효하며, 분석이 끝나면 자동으로 사라져
    다른 사용자·다음 분석에 영향을 주지 않는다.
    """
    industry    = args["industry"]
    adjustments = args["adjustments"]
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    base_rows = [dict(r) for r in conn.execute(
        "SELECT * FROM filter_rules WHERE industry = ?", (industry,)
    ).fetchall()]
    conn.close()

    adjustments, validation_error = _validate_adjustments(adjustments, base_rows)
    if validation_error:
        print(f"    └ filter_rules 조정 거부: {validation_error}")
        return json.dumps(
            {"error": validation_error, "applied": [], "message": "기본 필터를 유지합니다."},
            ensure_ascii=False,
        )

    original = apply_overrides(base_rows, run_id)   # 이번 조정 전, 이번 분석의 현재 유효 상태

    applied = []
    for adj in adjustments:
        field         = adj["field"]
        new_value     = adj.get("new_value")
        new_threshold = adj.get("new_threshold")
        new_weight    = adj.get("new_weight")
        if new_value is None and new_threshold is None and new_weight is None:
            continue
        set_override(run_id, field,
                      new_value=new_value, new_threshold=new_threshold, new_weight=new_weight)
        applied.append({"field": field, "reason": adj.get("reason", "")})
        print(f"    └ [run={run_id}] filter_rules 임시 조정: {field} → {adj} "
              f"(이번 분석에만 적용, DB는 변경 안 됨)")

    modified = apply_overrides(base_rows, run_id)   # 조정 반영된 이번 분석의 유효 상태

    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        INSERT INTO filter_rules_snapshot (run_id, industry, original, modified, reason)
        VALUES (?, ?, ?, ?, ?)
    """, (run_id, industry,
          json.dumps(original, ensure_ascii=False),
          json.dumps(modified, ensure_ascii=False),
          json.dumps([a["reason"] for a in applied], ensure_ascii=False)))
    conn.commit()
    conn.close()
    return json.dumps(
        {"status": "조정 완료 (이번 분석에만 적용)", "applied": applied,
         "message": f"{len(applied)}개 룰이 이번 분석에서만 조정됨"},
        ensure_ascii=False,
    )
