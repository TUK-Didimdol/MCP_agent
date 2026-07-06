import json
import sqlite3

from config import DB_PATH, RELAX_MULTIPLIER
from collector import collect_candidates, save_candidates
from hard_filter import apply_hard_filter
from soft_filter import apply_soft_filter
from tools.buildings import _load_buildings

DECLARATIONS = [
    {
        "name": "collect_and_filter",
        "description": (
            "후보 건물에 데이터를 수집하고 Hard/Soft Filter를 적용해 점수화한다. "
            "search_buildings 또는 사용자 제공 주소 목록 이후에 호출한다. "
            "통과 후보가 부족하면 relax_threshold=true로 기준 완화 가능."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "industry": {"type": "string"},
                "locations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "address":         {"type": "string"},
                            "adm_dong":        {"type": "string"},
                            "district":        {"type": "string"},
                            "rent":            {"type": "number"},
                            "usage":           {"type": "string",
                                                "description": "건물 주용도코드명"},
                            "basement_floors": {"type": "integer",
                                                "description": "지하층수"},
                        },
                        "required": ["address", "adm_dong", "district"],
                    },
                },
                "relax_threshold": {
                    "type": "boolean",
                    "default": False,
                    "description": "True면 Soft threshold 20% 완화",
                },
                "max_rent_per_sqm": {
                    "type": "number",
                    "description": "임대료 절대값 상한 (원/㎡). rent > 0인 후보에만 적용",
                },
            },
            "required": ["industry", "locations"],
        },
    }
]


def collect_and_filter(args: dict, run_id: str) -> str:
    industry         = args["industry"]
    locations        = args["locations"]
    relax            = args.get("relax_threshold", False)
    max_rent_per_sqm = args.get("max_rent_per_sqm")

    print(f"    └ {len(locations)}개 후보 수집·필터링"
          + (" [완화 모드]" if relax else "")
          + (f" [임대료 ≤ {max_rent_per_sqm:,}원/㎡]" if max_rent_per_sqm else ""))

    df = _load_buildings()
    for loc in locations:
        if (not loc.get("usage") or loc.get("basement_floors") is None) and not df.empty:
            addr = loc["address"]
            # 전체 주소로 완전 일치 우선, 없으면 공백 기준 앞 4토큰으로 재시도
            matched = df[df["대지위치"].str.fullmatch(addr, na=False)]
            if matched.empty:
                prefix = " ".join(addr.split()[:4])
                matched = df[df["대지위치"].str.startswith(prefix, na=False)]
            if not matched.empty:
                row = matched.iloc[0]
                if not loc.get("usage"):
                    loc["usage"] = str(row.get("주용도코드명", ""))
                if loc.get("basement_floors") is None:
                    loc["basement_floors"] = int(float(row.get("지하층수", 0) or 0))

    candidates = collect_candidates(industry, locations, run_id)
    save_candidates(candidates)
    if not candidates:
        return json.dumps({"error": "데이터 수집 실패"})

    if max_rent_per_sqm:
        before = len(candidates)
        candidates = [
            c for c in candidates
            if not c.get("rent_per_sqm") or c["rent_per_sqm"] <= max_rent_per_sqm
        ]
        print(f"    └ 임대료 하드컷: {before - len(candidates)}개 제외")

    candidates, hard_excluded = apply_hard_filter(candidates, industry)
    if not candidates:
        return json.dumps({
            "run_id": run_id, "total": 0,
            "soft_excluded": 0, "passed_count": 0,
            "need_retry": True, "top10": [],
            "excluded_sample": [{"address": r["address"], "reason": r.get("exclusion_reason", "")}
                                 for r in hard_excluded[:3]],
        })

    original_thresholds = {}
    if relax:
        conn = sqlite3.connect(DB_PATH)
        rows = conn.execute(
            "SELECT id, threshold FROM filter_rules WHERE industry=? AND filter_type='soft' AND threshold IS NOT NULL",
            (industry,),
        ).fetchall()
        original_thresholds = {row[0]: row[1] for row in rows}
        for rid, thr in original_thresholds.items():
            conn.execute(
                "UPDATE filter_rules SET threshold=? WHERE id=?",
                (thr / RELAX_MULTIPLIER, rid),
            )
        conn.commit()
        conn.close()

    try:
        scored, excluded = apply_soft_filter(candidates, industry) if candidates else ([], [])
    finally:
        if relax and original_thresholds:
            conn = sqlite3.connect(DB_PATH)
            for rid, thr in original_thresholds.items():
                conn.execute("UPDATE filter_rules SET threshold=? WHERE id=?", (thr, rid))
            conn.commit()
            conn.close()

    result = {
        "run_id":        run_id,
        "total":         len(candidates),
        "soft_excluded": len(excluded),
        "passed_count":  len(scored),
        "need_retry":    len(scored) == 0,
        "top10": [{
            "run_id":       run_id,
            "address":      c["address"],
            "adm_dong":     c.get("adm_dong", ""),
            "zone_type":    c.get("zone_type", ""),
            "pop_density":  round(c.get("pop_density", 0)),
            "worker_ratio": round(c.get("worker_ratio", 0), 3),
            "soft_score":   round(c.get("soft_score", 0), 1),
        } for c in scored[:10]],
        "excluded_sample": [{
            "address": r["address"],
            "reason":  r.get("exclusion_reason", ""),
        } for r in excluded[:3]],
    }
    print(f"    └ 통과 {len(scored)}개 / 제외 {len(excluded)}개")
    return json.dumps(result, ensure_ascii=False)
