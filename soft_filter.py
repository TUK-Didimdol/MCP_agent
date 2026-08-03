"""
soft_filter.py — Soft Filter 모듈
filter_rules 테이블에서 해당 업종의 soft 룰을 로드하여
후보를 점수화한다.
기준 미달 시 감점, threshold 초과 시 제외 + rejection_log 기록.
"""

import json
import sqlite3

from config import DB_PATH, SCORE_AT_STANDARD, FULL_SCORE_MULTIPLIER
from run_overrides import apply_overrides

MAX_SCORE = 100.0


def _relax_rules(rules: list[dict], multiplier: float) -> list[dict]:
    """연산자 방향에 맞춰 제외 임계값을 완화한 새 룰 목록을 반환한다."""
    if multiplier < 1.0:
        raise ValueError("relax_multiplier는 1.0 이상이어야 합니다.")
    relaxed = []
    for rule in rules:
        threshold = rule.get("threshold")
        if threshold is None:
            relaxed.append(dict(rule))
            continue

        if rule.get("operator") == ">=":
            threshold = threshold / multiplier
        elif rule.get("operator") == "<=":
            threshold = threshold * multiplier
        relaxed.append({**rule, "threshold": threshold})
    return relaxed


# ════════════════════════════════════════════════════════════
# 1. filter_rules에서 soft 룰 로드
# ════════════════════════════════════════════════════════════
def load_soft_rules(industry: str, db_path: str = DB_PATH, run_id: str | None = None) -> list[dict]:
    """
    해당 업종의 Soft Filter 룰을 DB에서 읽어온다.
    run_id가 있으면 이번 분석에서만 유효한 임시 조정(adjust_filter_rules)을 반영한다.

    반환 예시:
    [
        {"field": "pop_density", "operator": ">=", "value": 3000.0,
         "weight": 0.35, "threshold": 1000.0, "description": "..."},
        ...
    ]
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT field, operator, value, weight, threshold, description
        FROM filter_rules
        WHERE industry = ? AND filter_type = 'soft'
        ORDER BY id
    """, (industry,)).fetchall()
    conn.close()

    rules = []
    for r in rows:
        try:
            val = json.loads(r["value"])
        except (json.JSONDecodeError, TypeError):
            try:
                val = float(r["value"])
            except (ValueError, TypeError):
                val = r["value"]
        rules.append({
            "field":       r["field"],
            "operator":    r["operator"],
            "value":       val,
            "weight":      float(r["weight"] or 0),
            "threshold":   float(r["threshold"]) if r["threshold"] else None,
            "description": r["description"],
        })
    if run_id:
        rules = apply_overrides(rules, run_id)
    return rules


# ════════════════════════════════════════════════════════════
# 2. 지표 하나를 0~1 점수로 정규화
# ════════════════════════════════════════════════════════════
def _normalize(actual: float, standard: float, operator: str) -> float:
    """
    실제값과 기준값을 비교해 0.0~1.0 점수를 반환한다.

    operator '>=' : 기준 이상일수록 높은 점수
        - actual >= standard * 2 → 1.0 (만점)
        - actual == standard     → 0.6 (기준 충족)
        - actual == 0            → 0.0
    operator '<=' : 기준 이하일수록 높은 점수
        - actual == 0            → 1.0 (최고)
        - actual == standard     → 0.6 (기준 충족)
        - actual >= standard * 2 → 0.0
    """
    if standard == 0:
        return 1.0

    above = 1.0 - SCORE_AT_STANDARD   # 0.4

    if operator == ">=":
        if actual >= standard * FULL_SCORE_MULTIPLIER:
            return 1.0
        elif actual >= standard:
            return SCORE_AT_STANDARD + above * (actual - standard) / standard
        else:
            return SCORE_AT_STANDARD * (actual / standard)

    elif operator == "<=":
        if actual <= 0:
            return 1.0
        elif actual <= standard:
            return 1.0 - above * (actual / standard)
        else:
            ratio = (actual - standard) / standard
            return max(0.0, SCORE_AT_STANDARD - SCORE_AT_STANDARD * ratio)

    return 0.5  # 알 수 없는 operator


# ════════════════════════════════════════════════════════════
# 3. 탈락 기록
# ════════════════════════════════════════════════════════════
def _log_rejection(
    candidate: dict,
    rule: dict,
    reason: str,
    cur: sqlite3.Cursor,
    actual_label: str | None = None,
):
    cur.execute("""
        INSERT INTO rejection_log
            (run_id, industry, address, stage, field,
             actual_val, rule_val, reason)
        VALUES (?, ?, ?, 'soft', ?, ?, ?, ?)
    """, (
        candidate.get("run_id", ""),
        candidate.get("industry", ""),
        candidate.get("address", ""),
        rule["field"],
        actual_label if actual_label is not None else str(candidate.get(rule["field"], "")),
        str(rule["value"]),
        reason,
    ))


# ════════════════════════════════════════════════════════════
# 4. Soft Filter 메인 함수
# ════════════════════════════════════════════════════════════
def apply_soft_filter(
    candidates:      list[dict],
    industry:        str,
    db_path:         str = DB_PATH,
    run_id:          str | None = None,
    relax_multiplier: float = 1.0,
) -> tuple[list[dict], list[dict]]:
    """
    Soft Filter를 적용해 후보를 점수화하고 threshold 초과 후보를 제외한다.

    Parameters
    ----------
    candidates : collector.collect_candidates()의 반환값
    industry   : 'MFC'
    db_path    : SQLite DB 경로
    run_id     : 이번 분석의 adjust_filter_rules 임시 조정을 반영하려면 지정
    relax_multiplier : 1.0보다 크면 연산자 방향에 맞게 threshold를 완화한다
                       (`>=`는 나누고 `<=`는 곱함). 이번 호출에만 적용되며
                       DB나 다른 호출에는 전혀 영향 없음.

    Returns
    -------
    scored   : 점수순 정렬된 통과 후보 (soft_score, score_detail 포함)
    excluded : threshold 초과로 제외된 후보
    """
    rules = load_soft_rules(industry, db_path, run_id)
    if not rules:
        print(f"  [soft_filter] '{industry}' 룰 없음 — 점수 없이 반환")
        return candidates, []

    if relax_multiplier != 1.0:
        rules = _relax_rules(rules, relax_multiplier)

    total_weight = sum(r["weight"] for r in rules)
    if abs(total_weight - 1.0) > 0.01:
        raise ValueError(
            f"'{industry}' soft filter 가중치 합이 {total_weight:.3f}로 1.0이 아닙니다. "
            f"filter_rules 테이블을 확인하거나 adjust_filter_rules로 재정규화하세요."
        )

    conn = sqlite3.connect(db_path)
    cur  = conn.cursor()

    scored, excluded, db_updates = [], [], []

    print(f"\n[Soft Filter] '{industry}' 룰 {len(rules)}개 적용 — "
          f"후보 {len(candidates)}개")
    print(f"  {'':6}{'주소':<30} {'인구':>8} {'점수':>7}")
    print("  " + "─" * 54)

    for cand in candidates:
        total_score  = 0.0
        score_detail = {}
        exclude_reason = None

        for rule in rules:
            field     = rule["field"]
            operator  = rule["operator"]
            standard  = float(rule["value"])
            weight    = rule["weight"]
            threshold = rule["threshold"]
            raw_actual = cand.get(field)
            try:
                actual = float(raw_actual if raw_actual is not None else 0)
            except (TypeError, ValueError):
                actual = 0.0

            if threshold is not None:
                failed = (operator == ">=" and actual < threshold) or \
                         (operator == "<=" and actual > threshold)
                if failed:
                    if raw_actual is None and field in ("pop_density", "worker_ratio", "elderly_ratio"):
                        exclude_reason = (
                            f"{field} 데이터 없음 — 주민등록 인구 행정동 매칭 실패로 제외 기준을 확인할 수 없음"
                        )
                        _log_rejection(cand, rule, exclude_reason, cur, actual_label="데이터 없음")
                    else:
                        direction = "<" if operator == ">=" else ">"
                        exclude_reason = f"{field}={actual:.2f} {direction} 제외 임계값 {threshold}"
                        _log_rejection(cand, rule, exclude_reason, cur)
                    break

            # 정규화 점수 계산
            norm  = _normalize(actual, standard, operator)
            score = norm * weight * MAX_SCORE
            total_score += score
            score_detail[field] = round(score, 2)

        if exclude_reason:
            excluded.append({**cand, "exclusion_reason": exclude_reason})
            print(f"  {'✗':<6} {cand['address'][:30]:<30}  제외: {exclude_reason}")
            continue

        total_score = round(total_score, 2)
        scored.append({
            **cand,
            "soft_score":   total_score,
            "score_detail": score_detail,
        })
        db_updates.append((total_score, cand.get("run_id", ""), cand["address"]))

        pop = float(cand.get("pop_density", 0) or 0)
        print(f"  {'✓':<6} {cand['address'][:30]:<30} "
              f"{pop:>8,.0f} {total_score:>7.1f}점")

    cur.executemany(
        "UPDATE candidates SET soft_score = ? WHERE run_id = ? AND address = ?",
        db_updates,
    )
    conn.commit()
    conn.close()

    # 점수 내림차순 정렬
    scored.sort(key=lambda x: x["soft_score"], reverse=True)

    print(f"\n  → 통과 {len(scored)}개 / 제외 {len(excluded)}개")
    return scored, excluded


# ════════════════════════════════════════════════════════════
# 5. 점수 상세 출력
# ════════════════════════════════════════════════════════════
def print_score_report(scored: list[dict], top_n: int = 10):
    """Soft Filter 통과 후보의 점수 리포트를 출력한다."""
    print(f"\n─── Soft Filter 점수 리포트 (상위 {top_n}개) ────────")
    for i, c in enumerate(scored[:top_n], 1):
        detail = c.get("score_detail", {})
        detail_str = "  ".join(f"{k}={v}" for k, v in detail.items())
        print(f"  {i:>2}위  {c['soft_score']:>5.1f}점  "
              f"{c['address'][:28]:<28}  [{detail_str}]")


# ════════════════════════════════════════════════════════════
# 6. 실행 예시 (직접 실행 시)
# ════════════════════════════════════════════════════════════
if __name__ == "__main__":
    # Hard Filter 통과 더미 후보
    dummy_passed = [
        {
            "run_id": "test-002", "industry": "MFC",
            "address": "서울 마포구 홍대입구 OO건물 1F",
            "lat": 37.5573, "lng": 126.9248,
            "zone_type":     "일반상업지역",
            "pop_density":   7800, "elderly_ratio": 0.06,
            "worker_ratio":  0.42,
        },
        {
            "run_id": "test-002", "industry": "MFC",
            "address": "서울 강남구 역삼동 OO빌딩 1F",
            "lat": 37.4988, "lng": 127.0285,
            "zone_type":     "제2종일반주거지역",
            "pop_density":   4200, "elderly_ratio": 0.10,
            "worker_ratio":  0.38,
        },
        {
            "run_id": "test-002", "industry": "MFC",
            "address": "서울 종로구 인사동 OO상가 2F",
            "lat": 37.5740, "lng": 126.9856,
            "zone_type":     "일반상업지역",
            "pop_density":   5600, "elderly_ratio": 0.12,
            "worker_ratio":  0.28,
        },
        {
            "run_id": "test-002", "industry": "MFC",
            "address": "서울 성동구 성수동 OO빌딩 1F",
            "lat": 37.5443, "lng": 127.0557,
            "zone_type":     "준주거지역",
            "pop_density":   6100, "elderly_ratio": 0.07,
            "worker_ratio":  0.45,
        },
    ]

    scored, excluded = apply_soft_filter(dummy_passed, "MFC")
    print_score_report(scored)

    if excluded:
        print("\n─── 제외 후보 ───────────────────────────────────────")
        for c in excluded:
            print(f"  {c['address']}  →  {c['exclusion_reason']}")
