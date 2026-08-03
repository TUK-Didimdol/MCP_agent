import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import agent


class AgentRecoveryTests(unittest.TestCase):
    def test_parse_standard_frontend_query(self):
        args = agent._parse_search_building_args(
            "양천구 MFC 후보 찾아줘. 연면적 500~800㎡, 지상 2~5층, "
            "지하층 있는 건물만, 2010년 이후 건물, 창고시설·업무시설만으로 분석해줘."
        )

        self.assertEqual(args["district"], "양천구")
        self.assertEqual(args["industry"], "MFC")
        self.assertEqual(args["min_floor_area"], 500)
        self.assertEqual(args["max_floor_area"], 800)
        self.assertEqual(args["min_floors"], 2)
        self.assertEqual(args["max_floors"], 5)
        self.assertEqual(args["min_basement_floors"], 1)
        self.assertEqual(args["min_build_year"], 2010)
        self.assertEqual(args["allowed_usages"], ["창고시설", "업무시설"])

    def test_recovery_uses_saved_buildings_and_relaxes_once(self):
        handle, db_path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        try:
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE building_candidates (run_id TEXT, address TEXT)"
            )
            conn.execute(
                "INSERT INTO building_candidates (run_id, address) VALUES (?, ?)",
                ("run-1", "서울특별시 양천구 목동 1"),
            )
            conn.commit()
            conn.close()

            calls = []

            def fake_collect(args, run_id):
                calls.append((dict(args), run_id))
                if not args.get("relax_threshold"):
                    return json.dumps(
                        {"need_retry": True, "passed_count": 1, "top10": [{"address": "A"}]}
                    )
                return json.dumps(
                    {"need_retry": False, "passed_count": 3, "top10": [{"address": "A"}, {"address": "B"}, {"address": "C"}]}
                )

            with (
                patch.object(agent, "DB_PATH", db_path),
                patch.dict(agent.TOOL_REGISTRY, {"collect_and_filter": fake_collect}),
            ):
                top10, executed = agent._recover_malformed_function_call(
                    "양천구 MFC 후보 찾아줘. 분석해줘.",
                    "run-1",
                    ["load_filter_rules", "search_buildings"],
                    None,
                )

            self.assertEqual([item["address"] for item in top10], ["A", "B", "C"])
            self.assertEqual(
                executed, ["collect_and_filter", "collect_and_filter(relaxed)"]
            )
            self.assertEqual(calls[0][0], {"industry": "MFC"})
            self.assertTrue(calls[1][0]["relax_threshold"])
        finally:
            os.unlink(db_path)

    def test_priority_adjustments_are_deterministic(self):
        adjustments = agent._priority_adjustments("직장인 비율 최우선으로 분석해줘")
        weights = {item["field"]: item["new_weight"] for item in adjustments}
        self.assertEqual(weights, {
            "pop_density": 0.35,
            "worker_ratio": 0.55,
            "elderly_ratio": 0.10,
        })


if __name__ == "__main__":
    unittest.main()
