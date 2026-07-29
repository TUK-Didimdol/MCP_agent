"""
hard_filter.py — Hard Filter 모듈
filter_rules 테이블에서 해당 업종의 hard 룰을 로드하여
조건에 맞지 않는 후보를 즉시 제외한다.
"""

import json
import sqlite3

from config import DB_PATH
from run_overrides import apply_overrides


# ════════════════════════════════════════════════════════════
# 1. filter_rules에서 hard 룰 로드
# ════════════════════════════════════════════════════════════
def load_hard_rules(industry: str, db_path: str = DB_PATH, run_id: str | None = None) -> list[dict]:
    """해당 업종의 Hard Filter 룰을 DB에서 읽어온다. run_id가 있으면 이번 분석의 임시 조정을 반영한다."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT field, operator, value, description
        FROM filter_rules
        WHERE industry = ? AND filter_type = 'hard'
        ORDER BY id
    """, (industry,)).fetchall()
    conn.close()
    rules = []
    for r in rows:
        try:
            val = json.loads(r["value"])
        except (json.JSONDecodeError, TypeError):
            val = r["value"]
        rules.append({
            "field":       r["field"],
            "operator":    r["operator"],
            "value":       val,
            "description": r["description"],
        })
    if run_id:
        rules = apply_overrides(rules, run_id)
    return rules


# ════════════════════════════════════════════════════════════
# 2. Hard Filter 메인 함수
# ════════════════════════════════════════════════════════════
def apply_hard_filter(
    candidates: list[dict],
    industry:   str,
    db_path:    str = DB_PATH,
    run_id:     str | None = None,
) -> tuple[list[dict], list[dict]]:
    """
    Hard Filter를 적용한다. DB의 filter_type='hard' 룰을 읽어 즉시 탈락 처리.
    반환: (통과 목록, 탈락 목록)
    """
    rules = load_hard_rules(industry, db_path, run_id)
    if not rules:
        return candidates, []

    conn = sqlite3.connect(db_path)
    cur  = conn.cursor()
    passed, excluded = [], []

    for cand in candidates:
        reject_reason = None
        for rule in rules:
            field    = rule["field"]
            operator = rule["operator"]
            value    = rule["value"]
            actual   = cand.get(field, "")

            if operator == "NOT IN" and isinstance(value, list):
                if actual in value:
                    reject_reason = f"{field}='{actual}' is in 제외목록"
                    break
            elif operator == "IN" and isinstance(value, list):
                if actual not in value:
                    reject_reason = f"{field}='{actual}' not in 허용목록"
                    break

        if reject_reason:
            cur.execute("""
                INSERT INTO rejection_log
                    (run_id, industry, address, stage, field, actual_val, rule_val, reason)
                VALUES (?, ?, ?, 'hard', ?, ?, ?, ?)
            """, (
                cand.get("run_id", ""), cand.get("industry", ""),
                cand.get("address", ""), field,
                str(actual), str(value), reject_reason,
            ))
            excluded.append({**cand, "exclusion_reason": reject_reason})
        else:
            passed.append(cand)

    conn.commit()
    conn.close()
    print(f"  [Hard Filter] 통과 {len(passed)}개 / 제외 {len(excluded)}개")
    return passed, excluded


# ════════════════════════════════════════════════════════════
# 3. 실행 예시 (직접 실행 시)
# ════════════════════════════════════════════════════════════
if __name__ == "__main__":
    dummy_candidates = [
        {
            "run_id": "test-001", "industry": "MFC",
            "address": "서울 마포구 홍대입구 OO건물 1F",
            "zone_type": "일반상업지역",
        },
        {
            "run_id": "test-001", "industry": "MFC",
            "address": "서울 강남구 역삼동 OO아파트 101동",
            "zone_type": "전용주거지역(MFC불가)",
        },
    ]

    passed, excluded = apply_hard_filter(dummy_candidates, "MFC")
    print("\n─── 통과 후보 ───────────────────────────────────────")
    for c in passed:
        print(f"  {c['address']}")

    if excluded:
        print("\n─── 제외 후보 ───────────────────────────────────────")
        for c in excluded:
            print(f"  {c['address']}  →  {c['exclusion_reason']}")
