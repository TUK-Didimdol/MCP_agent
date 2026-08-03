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
            "반드시 search_buildings 직후 호출한다. 발굴한 실제 건물 데이터는 "
            "run_id로 DB에서 직접 가져오므로 주소 목록을 인자로 전달하지 않는다. "
            "통과 후보가 부족하면 relax_threshold=true로 기준 완화 가능."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "industry": {"type": "string"},
                "relax_threshold": {
                    "type": "boolean",
                    "default": False,
                    "description": "True면 Soft threshold 20% 완화",
                },
            },
            "required": ["industry"],
        },
    }
]


def _locations_from_db(run_id: str) -> list[dict]:
    """이번 run_id에서 search_buildings가 실제로 발굴해 DB에 저장한 건물 목록을 그대로 가져온다."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT district, address, adm_dong, usage, basement_floors, floor_area, floors
        FROM building_candidates WHERE run_id = ?
    """, (run_id,)).fetchall()
    conn.close()
    unique: dict[str, dict] = {}
    for r in rows:
        unique[r["address"]] = {
            "address":         r["address"],
            "adm_dong":        r["adm_dong"] or "",
            "district":        r["district"],
            "usage":           r["usage"] or "",
            "basement_floors": r["basement_floors"],
            "floor_area":      r["floor_area"],
            "floors":          r["floors"],
        }
    return list(unique.values())


def _clear_previous_candidate_evaluation(run_id: str) -> None:
    """완화·확장 재평가 전에 이전 후보/탈락 결과를 지워 run 내 중복을 막는다."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM candidates WHERE run_id = ?", (run_id,))
    conn.execute("DELETE FROM rejection_log WHERE run_id = ?", (run_id,))
    conn.commit()
    conn.close()


def collect_and_filter(args: dict, run_id: str) -> str:
    industry = args["industry"]
    relax    = args.get("relax_threshold", False)

    locations = _locations_from_db(run_id)
    if locations:
        print(f"    └ building_candidates DB에서 실제 건물 {len(locations)}개 로드 "
              f"(search_buildings 결과 그대로 사용, Gemini 입력 무시)")
    else:
        # search_buildings 없이 사용자가 직접 지정한 주소 — 검증 불가능한 입력이므로 최선을 다해 보강한다.
        locations = args.get("locations", [])
        print(f"    └ DB에 저장된 건물 없음 — 직접 제공된 locations {len(locations)}개 사용")

        df = _load_buildings()
        if not df.empty:
            for loc in locations:
                addr = loc["address"]
                # 전체 주소로 완전 일치 우선, 없으면 공백 기준 앞 4토큰으로 재시도
                matched = df[df["대지위치"].str.fullmatch(addr, na=False)]
                if matched.empty:
                    prefix = " ".join(addr.split()[:4])
                    matched = df[df["대지위치"].str.startswith(prefix, na=False)]
                if not matched.empty:
                    # 한 지번에 여러 건물(동)이 등록된 경우 연면적이 가장 큰 건물을 결정적으로 선택
                    # (search_buildings의 선택 기준과 동일하게 유지 — 호출 순서에 따라 결과가 바뀌지 않도록)
                    row = matched.nlargest(1, "연면적").iloc[0]
                    if not loc.get("usage"):
                        loc["usage"] = str(row.get("주용도코드명", ""))
                    if loc.get("basement_floors") is None:
                        loc["basement_floors"] = int(float(row.get("지하층수", 0) or 0))
                    if loc.get("floor_area") is None:
                        loc["floor_area"] = float(row.get("연면적", 0) or 0)
                    if loc.get("floors") is None:
                        loc["floors"] = int(float(row.get("지상층수", 0) or 0))

    if not locations:
        return json.dumps({"error": "수집할 후보 위치가 없습니다."})

    print(f"    └ {len(locations)}개 후보 수집·필터링" + (" [완화 모드]" if relax else ""))

    candidates = collect_candidates(industry, locations, run_id)
    if not candidates:
        return json.dumps({"error": "데이터 수집 실패"})
    _clear_previous_candidate_evaluation(run_id)
    save_candidates(candidates)

    candidates, hard_excluded = apply_hard_filter(candidates, industry, run_id=run_id)
    if not candidates:
        return json.dumps({
            "run_id": run_id, "total": 0,
            "soft_excluded": 0, "passed_count": 0,
            "need_retry": True, "top10": [],
            "excluded_sample": [{"address": r["address"], "reason": r.get("exclusion_reason", "")}
                                 for r in hard_excluded[:3]],
        })

    # relax_threshold는 이번 호출 한 번만 완화하는 옵션이므로 DB나 run_overrides에
    # 기록하지 않고, apply_soft_filter의 relax_multiplier 인자로 그때그때만 적용한다.
    scored, excluded = apply_soft_filter(
        candidates, industry, run_id=run_id,
        relax_multiplier=RELAX_MULTIPLIER if relax else 1.0,
    ) if candidates else ([], [])

    result = {
        "run_id":        run_id,
        "total":         len(candidates),
        "soft_excluded": len(excluded),
        "passed_count":  len(scored),
        "need_retry":    len(scored) < 3,
        "top10": [{
            "run_id":          run_id,
            "address":         c["address"],
            "district":        c.get("district", ""),
            "adm_dong":        c.get("adm_dong", ""),
            "geocode_source":   c.get("geocode_source"),
            "zone_type":       c.get("zone_type", ""),
            "pop_density":     round(c.get("pop_density", 0)),
            "worker_ratio":    round(c.get("worker_ratio", 0), 3),
            "population_match_level": c.get("population_match_level"),
            "soft_score":      round(c.get("soft_score", 0), 1),
            "floor_area":      c.get("floor_area"),
            "floors":          c.get("floors"),
            "basement_floors": c.get("basement_floors"),
        } for c in scored[:10]],
        "excluded_sample": [{
            "address": r["address"],
            "reason":  r.get("exclusion_reason", ""),
        } for r in excluded[:3]],
    }
    print(f"    └ 통과 {len(scored)}개 / 제외 {len(excluded)}개")
    return json.dumps(result, ensure_ascii=False)
