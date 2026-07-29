"""
run_overrides.py — 세션(run_id)별 filter_rules 임시 오버라이드.

adjust_filter_rules가 filter_rules 테이블을 직접 수정하는 대신 여기에 저장한다.
DB를 바꾸지 않으므로 오버라이드는 해당 run_id 안에서만 유효하고,
다른 사용자·다른 분석에는 전혀 영향을 주지 않는다.
"""

import json
import threading
from collections import defaultdict

_overrides: dict[str, dict[str, dict]] = defaultdict(dict)
_lock = threading.Lock()   # 웹 서버 환경에서 여러 요청이 동시에 _overrides에 접근할 수 있으므로 보호


def _parse_value(raw):
    """filter_rules.value 컬럼과 동일한 규칙으로 문자열을 파싱한다."""
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        try:
            return float(raw)
        except (ValueError, TypeError):
            return raw


def set_override(run_id: str, field: str, *,
                  new_value=None, new_threshold=None, new_weight=None) -> None:
    with _lock:
        entry = _overrides[run_id].setdefault(field, {})
        if new_value is not None:
            entry["value"] = _parse_value(new_value)
        if new_threshold is not None:
            entry["threshold"] = float(new_threshold)
        if new_weight is not None:
            entry["weight"] = float(new_weight)


def apply_overrides(rules: list[dict], run_id: str) -> list[dict]:
    """
    base rules(리스트, dict마다 'field' 키 필요)에 run_id 오버라이드를 병합한
    새 리스트를 반환한다. 원본 rules는 변경하지 않는다.
    """
    with _lock:
        run_over = _overrides.get(run_id)
        if not run_over:
            return rules
        # 공유 딕셔너리 접근은 락 안에서 스냅샷만 뜨고, 병합·재정규화 계산은
        # 락 밖에서 수행해 락을 오래 잡지 않는다.
        run_over = {field: dict(v) for field, v in run_over.items()}

    merged = [{**r, **run_over.get(r["field"], {})} for r in rules]

    # soft filter 가중치가 조정됐다면, 100점 만점 가정이 깨지지 않도록
    # 이 run_id의 soft 룰 전체를 비례 재정규화한다 (합계 1.0 유지).
    weight_changed = any("weight" in ov for ov in run_over.values())
    if weight_changed:
        weighted = [r for r in merged if r.get("weight") not in (None, "")]
        total = sum(float(r["weight"] or 0) for r in weighted)
        if weighted and total > 0 and abs(total - 1.0) > 1e-9:
            for r in merged:
                if r.get("weight") not in (None, ""):
                    r["weight"] = round(float(r["weight"]) / total, 4)
    return merged


def clear_overrides(run_id: str) -> None:
    with _lock:
        _overrides.pop(run_id, None)
