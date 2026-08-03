import concurrent.futures
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from google.genai import errors as genai_errors

from collector import _normalize_district_name, get_population, load_population
from ranker import _sanitize_top3, rank_candidates
from soft_filter import _relax_rules
from tools.buildings import search_buildings
from tools.filter_rules import _validate_adjustments
from tools.pipeline import (
    _clear_previous_candidate_evaluation,
    _locations_from_db,
    collect_and_filter,
)


class DistrictPopulationTests(unittest.TestCase):
    def test_population_cache_is_initialized_once_under_concurrent_access(self):
        source = pd.DataFrame([{
            "기준연월": "2026-07",
            "시도명": "서울특별시",
            "시군구명": "강서구",
            "행정동명": "화곡1동",
            "계": "1000",
            "20세 남자": "300",
            "20세 여자": "300",
            "65세 남자": "50",
            "65세 여자": "50",
        }])

        def slow_csv_load(*_args, **_kwargs):
            time.sleep(0.03)
            return source.copy()

        with (
            patch("collector._pop_df", None),
            patch("collector._pop_df_loaded_at", 0.0),
            patch(
                "collector.read_csv_with_encoding_fallback",
                side_effect=slow_csv_load,
            ) as csv_loader,
        ):
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                frames = list(executor.map(
                    lambda _: load_population("population-test.csv"),
                    range(8),
                ))

        self.assertEqual(csv_loader.call_count, 1)
        self.assertTrue(all(frame is frames[0] for frame in frames))
        self.assertEqual(float(frames[0].loc[0, "worker_pop"]), 600)
        self.assertEqual(float(frames[0].loc[0, "elder_pop"]), 100)

    def test_normalizes_full_seoul_district_name(self):
        self.assertEqual(_normalize_district_name("서울특별시 강서구"), "강서구")
        self.assertEqual(_normalize_district_name("서울시은평구"), "은평구")

    def test_population_is_scoped_to_seoul_district(self):
        population = pd.DataFrame([
            {
                "시도명": "서울특별시",
                "시군구명": "강서구",
                "adm_dong": "화곡1동",
                "tot_pop": 1000,
                "elder_pop": 100,
                "worker_pop": 600,
            },
            {
                "시도명": "부산광역시",
                "시군구명": "강서구",
                "adm_dong": "화곡1동",
                "tot_pop": 9000,
                "elder_pop": 3000,
                "worker_pop": 1000,
            },
        ])

        with (
            patch("collector.load_population", return_value=population),
            patch("collector.map_legal_to_admin_dong", return_value=None),
        ):
            result = get_population("화곡1동", "MFC", "서울특별시 강서구")

        self.assertEqual(result["pop_density"], 1000)
        self.assertAlmostEqual(result["worker_ratio"], 0.6)

    def test_missing_district_does_not_fall_back_nationwide(self):
        population = pd.DataFrame([
            {
                "시도명": "서울특별시",
                "시군구명": "마포구",
                "adm_dong": "서교동",
                "tot_pop": 5000,
                "elder_pop": 500,
                "worker_pop": 3000,
            }
        ])
        with patch("collector.load_population", return_value=population):
            result = get_population("화곡동", "MFC", "서울특별시 강서구")

        self.assertFalse(result["matched"])
        self.assertIsNone(result["pop_density"])

    def test_legal_dong_stem_aggregates_all_matching_admin_dongs(self):
        population = pd.DataFrame([
            {
                "시도명": "서울특별시", "시군구명": "양천구", "adm_dong": "목1동",
                "tot_pop": 100, "elder_pop": 20, "worker_pop": 60,
            },
            {
                "시도명": "서울특별시", "시군구명": "양천구", "adm_dong": "목2동",
                "tot_pop": 300, "elder_pop": 40, "worker_pop": 150,
            },
            {
                "시도명": "대전광역시", "시군구명": "중구", "adm_dong": "목동",
                "tot_pop": 9999, "elder_pop": 100, "worker_pop": 100,
            },
        ])
        with (
            patch("collector.load_population", return_value=population),
            patch("collector.map_legal_to_admin_dong", return_value=None),
        ):
            result = get_population("목동", "MFC", "서울특별시 양천구")

        self.assertEqual(result["pop_density"], 400)
        self.assertAlmostEqual(result["worker_ratio"], 210 / 400)
        self.assertAlmostEqual(result["elderly_ratio"], 60 / 400)
        self.assertEqual(result["matched_dongs"], ["목1동", "목2동"])

    def test_explicit_legal_admin_mapping_takes_priority_over_stem(self):
        population = pd.DataFrame([
            {
                "시도명": "서울특별시", "시군구명": "종로구", "adm_dong": "종로1.2.3.4가동",
                "tot_pop": 100, "elder_pop": 10, "worker_pop": 50,
            },
            {
                "시도명": "서울특별시", "시군구명": "종로구", "adm_dong": "청진동",
                "tot_pop": 999, "elder_pop": 10, "worker_pop": 50,
            },
        ])
        with (
            patch("collector.load_population", return_value=population),
            patch("collector.map_legal_to_admin_dong", return_value="종로1.2.3.4가동"),
        ):
            result = get_population("청진동", "MFC", "서울특별시 종로구")

        self.assertEqual(result["pop_density"], 100)
        self.assertEqual(result["matched_dongs"], ["종로1.2.3.4가동"])

    def test_unmapped_legal_dong_uses_only_its_seoul_district_median_proxy(self):
        population = pd.DataFrame([
            {
                "시도명": "서울특별시", "시군구명": "종로구", "adm_dong": "사직동",
                "tot_pop": 100, "elder_pop": 10, "worker_pop": 60,
            },
            {
                "시도명": "서울특별시", "시군구명": "종로구", "adm_dong": "청운효자동",
                "tot_pop": 300, "elder_pop": 50, "worker_pop": 120,
            },
            {
                "시도명": "서울특별시", "시군구명": "중구", "adm_dong": "명동",
                "tot_pop": 9999, "elder_pop": 1, "worker_pop": 1,
            },
        ])
        with (
            patch("collector.load_population", return_value=population),
            patch("collector.map_legal_to_admin_dong", return_value=None),
        ):
            result = get_population("관철동", "MFC", "서울특별시 종로구")

        self.assertEqual(result["pop_density"], 200)
        self.assertAlmostEqual(result["worker_ratio"], 180 / 400)
        self.assertAlmostEqual(result["elderly_ratio"], 60 / 400)
        self.assertEqual(result["match_level"], "district_median_proxy")


class FilterSafetyTests(unittest.TestCase):
    def test_relaxation_respects_operator_direction(self):
        rules = [
            {"field": "pop_density", "operator": ">=", "threshold": 1000.0},
            {"field": "elderly_ratio", "operator": "<=", "threshold": 0.4},
        ]
        relaxed = _relax_rules(rules, 1.2)

        self.assertAlmostEqual(relaxed[0]["threshold"], 1000 / 1.2)
        self.assertAlmostEqual(relaxed[1]["threshold"], 0.48)

    def test_rejects_non_numeric_filter_value(self):
        base_rows = [
            {"filter_type": "soft", "field": "pop_density"},
            {"filter_type": "soft", "field": "worker_ratio"},
        ]
        validated, error = _validate_adjustments(
            [{"field": "pop_density", "new_value": "pop_density"}],
            base_rows,
        )

        self.assertEqual(validated, [])
        self.assertIn("숫자", error or "")

    def test_rejects_non_finite_filter_values_atomically(self):
        base_rows = [
            {"filter_type": "soft", "field": "pop_density"},
            {"filter_type": "soft", "field": "worker_ratio"},
        ]
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                validated, error = _validate_adjustments(
                    [
                        {"field": "pop_density", "new_value": 5000},
                        {"field": "worker_ratio", "new_weight": value},
                    ],
                    base_rows,
                )
                self.assertEqual(validated, [])
                self.assertIn("유한", error or "")

    def test_rejects_unsupported_filter_field(self):
        validated, error = _validate_adjustments(
            [{"field": "floor_area", "new_value": 500}],
            [{"filter_type": "soft", "field": "pop_density"}],
        )
        self.assertEqual(validated, [])
        self.assertIn("조정할 수 없는", error or "")


class RankerSafetyTests(unittest.TestCase):
    def test_sanitizes_hallucinated_and_duplicate_addresses(self):
        candidates = [
            {"address": "A", "soft_score": 90},
            {"address": "B", "soft_score": 80},
            {"address": "C", "soft_score": 70},
        ]
        result = _sanitize_top3(
            [
                {"address": "없는 주소", "reason": "잘못된 후보"},
                {"address": "B", "reason": "유효"},
                {"address": "B", "reason": "중복"},
            ],
            candidates,
        )

        self.assertEqual([item["address"] for item in result], ["B", "A", "C"])
        self.assertEqual([item["rank"] for item in result], [1, 2, 3])

    def test_sanitizer_ignores_non_object_items(self):
        candidates = [
            {"address": "A", "soft_score": 90},
            {"address": "B", "soft_score": 80},
        ]
        result = _sanitize_top3(
            ["A", None, 123, {"address": ["A"]}, {"address": "A", "reason": ["잘못된 타입"]}],
            candidates,
        )
        self.assertEqual([item["address"] for item in result], ["A", "B"])
        self.assertEqual(result[0]["reason"], "후보 지표를 종합해 선정했습니다.")

    def test_non_object_gemini_json_falls_back_and_updates_db(self):
        candidates = [
            {"run_id": "run-1", "address": "A", "soft_score": 90},
            {"run_id": "run-1", "address": "B", "soft_score": 80},
            {"run_id": "run-1", "address": "C", "soft_score": 70},
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "ranker.db"
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE candidates (run_id TEXT, industry TEXT, address TEXT, "
                "final_rank INTEGER, final_reason TEXT)"
            )
            conn.executemany(
                "INSERT INTO candidates VALUES ('run-1', 'MFC', ?, NULL, NULL)",
                [("A",), ("B",), ("C",)],
            )
            conn.commit()
            conn.close()

            with (
                patch("ranker.get_web_insights", return_value=[]),
                patch("ranker.gemini_with_retry", return_value=SimpleNamespace(text="[]")),
            ):
                result = rank_candidates(candidates, "MFC", db_path=str(db_path))

            self.assertEqual([item["address"] for item in result["top3"]], ["A", "B", "C"])
            conn = sqlite3.connect(db_path)
            ranks = conn.execute(
                "SELECT address, final_rank FROM candidates ORDER BY final_rank"
            ).fetchall()
            conn.close()
            self.assertEqual(ranks, [("A", 1), ("B", 2), ("C", 3)])

    def test_gemini_503_falls_back_to_soft_score_order(self):
        candidates = [
            {"run_id": "run-503", "address": "A", "soft_score": 91},
            {"run_id": "run-503", "address": "B", "soft_score": 82},
            {"run_id": "run-503", "address": "C", "soft_score": 73},
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "ranker-503.db"
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE candidates (run_id TEXT, industry TEXT, address TEXT, "
                "final_rank INTEGER, final_reason TEXT)"
            )
            conn.executemany(
                "INSERT INTO candidates VALUES ('run-503', 'MFC', ?, NULL, NULL)",
                [("A",), ("B",), ("C",)],
            )
            conn.commit()
            conn.close()

            unavailable = genai_errors.ServerError(
                503,
                {"error": {"message": "temporarily unavailable", "status": "UNAVAILABLE"}},
            )
            with (
                patch("ranker.get_web_insights", return_value=[]),
                patch("ranker.gemini_with_retry", side_effect=unavailable),
            ):
                result = rank_candidates(candidates, "MFC", db_path=str(db_path))

            self.assertEqual([item["address"] for item in result["top3"]], ["A", "B", "C"])
            conn = sqlite3.connect(db_path)
            ranks = conn.execute(
                "SELECT address, final_rank FROM candidates ORDER BY final_rank"
            ).fetchall()
            conn.close()
            self.assertEqual(ranks, [("A", 1), ("B", 2), ("C", 3)])


class BuildingSearchSafetyTests(unittest.TestCase):
    def test_valid_zero_result_does_not_inject_demo_buildings(self):
        buildings = pd.DataFrame([
            {
                "대지위치": "서울 강남구 테스트 1", "시군구코드명": "강남구",
                "법정동코드명": "역삼동", "연면적": 850.0, "지상층수": 8,
                "지하층수": 2, "주용도코드명": "업무시설", "build_year": 2020,
            }
        ])
        with patch("tools.buildings._load_buildings", return_value=buildings):
            result = json.loads(search_buildings({
                "industry": "MFC", "district": "강남구", "max_floor_area": 100,
            }, "run-zero"))

        self.assertEqual(result["count"], 0)
        self.assertEqual(result["buildings"], [])
        self.assertIsNone(result["source_error"])


class PipelineDeduplicationTests(unittest.TestCase):
    def test_locations_and_previous_evaluation_are_deduplicated_per_run(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "pipeline.db"
            conn = sqlite3.connect(db_path)
            conn.executescript("""
                CREATE TABLE building_candidates (
                    run_id TEXT, district TEXT, address TEXT, adm_dong TEXT,
                    usage TEXT, basement_floors INTEGER, floor_area REAL, floors INTEGER
                );
                CREATE TABLE candidates (run_id TEXT, address TEXT);
                CREATE TABLE rejection_log (run_id TEXT, address TEXT);
            """)
            conn.executemany(
                "INSERT INTO building_candidates VALUES ('run-1','강서구','A','화곡동','업무시설',1,500,2)",
                [(), ()],
            )
            conn.executemany("INSERT INTO candidates VALUES ('run-1','A')", [(), ()])
            conn.execute("INSERT INTO rejection_log VALUES ('run-1','A')")
            conn.commit()
            conn.close()

            with patch("tools.pipeline.DB_PATH", str(db_path)):
                locations = _locations_from_db("run-1")
                _clear_previous_candidate_evaluation("run-1")

            self.assertEqual([item["address"] for item in locations], ["A"])
            conn = sqlite3.connect(db_path)
            self.assertEqual(conn.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT count(*) FROM rejection_log").fetchone()[0], 0)
            conn.close()

    def test_failed_retry_collection_preserves_previous_candidates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "pipeline-retry.db"
            conn = sqlite3.connect(db_path)
            conn.executescript("""
                CREATE TABLE building_candidates (
                    run_id TEXT, district TEXT, address TEXT, adm_dong TEXT,
                    usage TEXT, basement_floors INTEGER, floor_area REAL, floors INTEGER
                );
                CREATE TABLE candidates (run_id TEXT, address TEXT);
                CREATE TABLE rejection_log (run_id TEXT, address TEXT);
                INSERT INTO building_candidates
                VALUES ('run-1','강서구','A','화곡동','업무시설',1,500,2);
                INSERT INTO candidates VALUES ('run-1','기존 후보');
            """)
            conn.commit()
            conn.close()

            with (
                patch("tools.pipeline.DB_PATH", str(db_path)),
                patch("tools.pipeline.collect_candidates", return_value=[]),
            ):
                result = json.loads(collect_and_filter({"industry": "MFC"}, "run-1"))

            self.assertIn("error", result)
            conn = sqlite3.connect(db_path)
            addresses = conn.execute("SELECT address FROM candidates").fetchall()
            conn.close()
            self.assertEqual(addresses, [("기존 후보",)])


if __name__ == "__main__":
    unittest.main()
