import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from comparison import (
    aggregate_district_population,
    compare_runs,
    deduplicate_passed_candidates,
    extract_requested_district,
    parse_target_area,
    score_building_fit,
    score_relative_demand,
)


class ComparisonPureFunctionTests(unittest.TestCase):
    def test_parse_target_area_uses_range_or_maximum(self):
        self.assertEqual(parse_target_area("연면적 200~500㎡로 분석"), 500)
        self.assertEqual(parse_target_area("연면적 800㎡ 이하"), 800)
        self.assertEqual(parse_target_area("연면적 500㎡ 이상"), 1000)
        self.assertEqual(parse_target_area("조건 없음"), 1000)

    def test_requested_district_is_first_district_in_query(self):
        self.assertEqual(
            extract_requested_district("마포구 MFC를 분석하고 강남구 사례도 참고해줘"),
            "마포구",
        )

    def test_population_aggregation_uses_latest_seoul_snapshot(self):
        rows = [
            {"기준연월": "2026-03", "시도명": "서울특별시", "시군구명": "강서구", "계": "999", "20세남자": "999"},
            {"기준연월": "2026-04", "시도명": "서울특별시", "시군구명": "강서구", "계": "100", "20세남자": "20", "59세여자": "10", "65세남자": "10", "110세이상 여자": "5"},
            {"기준연월": "2026-04", "시도명": "서울특별시", "시군구명": "강서구", "계": "200", "30세여자": "40", "70세여자": "20"},
            {"기준연월": "2026-04", "시도명": "부산광역시", "시군구명": "강서구", "계": "5000", "20세남자": "5000"},
        ]
        result, month = aggregate_district_population(rows)
        self.assertEqual(month, "2026-04")
        self.assertEqual(result["강서구"]["total_population"], 300)
        self.assertEqual(result["강서구"]["core_age_population"], 70)
        self.assertEqual(result["강서구"]["elderly_population"], 35)
        self.assertTrue(result["강서구"]["age_data_complete"])

    def test_population_aggregation_marks_missing_age_columns(self):
        result, _ = aggregate_district_population([
            {"기준연월": "2026-04", "시도명": "서울특별시", "시군구명": "강서구", "계": "100"},
        ])
        self.assertFalse(result["강서구"]["age_data_complete"])

    def test_dedupe_scopes_to_requested_district_and_keeps_best_address(self):
        candidates = [
            {"address": "서울 강서구 A", "district": "서울특별시 강서구", "soft_score": 80, "floor_area": 400, "basement_floors": 0},
            {"address": "서울 강서구 A", "district": "강서구", "soft_score": 90, "floor_area": 300, "basement_floors": 1},
            {"address": "서울 양천구 B", "district": "양천구", "soft_score": 99, "floor_area": 500, "basement_floors": 1},
            {"address": "서울 강서구 C", "district": "강서구", "soft_score": None, "floor_area": 500, "basement_floors": 1},
        ]
        unique, stats = deduplicate_passed_candidates(candidates, "강서구")
        self.assertEqual([row["soft_score"] for row in unique], [90])
        self.assertEqual(stats["passed_count"], 1)
        self.assertEqual(stats["duplicate_count"], 1)
        self.assertEqual(stats["excluded_out_of_district_count"], 1)
        self.assertEqual(stats["excluded_not_passed_count"], 1)

    def test_building_fit_formula(self):
        result = score_building_fit(
            {"floor_area": 500, "floors": 2, "basement_floors": 1},
            target_area_sqm=500,
        )
        self.assertEqual(result["score"], 90)
        result = score_building_fit(
            {"floor_area": 250, "floors": 4, "basement_floors": 0},
            target_area_sqm=500,
        )
        self.assertEqual(result["score"], 50)

    def test_each_basement_floor_adds_points_until_three_floor_cap(self):
        scores = [
            score_building_fit(
                {"floor_area": 250, "floors": 4, "basement_floors": basement},
                target_area_sqm=500,
            )["score"]
            for basement in range(5)
        ]
        self.assertEqual(scores, [50, 55, 60, 65, 65])

    def test_relative_demand_is_ratio_to_best_not_binary_minmax(self):
        scores = score_relative_demand({
            "강서구": {"total_population": 1000, "core_age_ratio": 0.60, "elderly_ratio": 0.20},
            "양천구": {"total_population": 900, "core_age_ratio": 0.57, "elderly_ratio": 0.22},
        })
        self.assertEqual(scores["강서구"]["score"], 100)
        self.assertGreater(scores["양천구"]["score"], 80)
        self.assertLess(scores["양천구"]["score"], 100)


class CompareRunsIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.db"
        self.population_path = Path(self.temp_dir.name) / "population.csv"
        self.rent_path = Path(self.temp_dir.name) / "rent.csv"
        self.rent_market_path = Path(self.temp_dir.name) / "rent_markets.csv"
        conn = sqlite3.connect(self.db_path)
        conn.executescript("""
            CREATE TABLE runs (
                run_id TEXT PRIMARY KEY, query TEXT, status TEXT, error_message TEXT
            );
            CREATE TABLE candidates (
                run_id TEXT, address TEXT, district TEXT, adm_dong TEXT,
                lat REAL, lng REAL, geocode_source TEXT, zone_type TEXT,
                pop_density REAL, worker_ratio REAL, elderly_ratio REAL,
                floor_area REAL, floors INTEGER, basement_floors INTEGER,
                soft_score REAL, final_rank INTEGER, final_reason TEXT
            );
        """)
        conn.executemany(
            "INSERT INTO runs VALUES (?, ?, ?, ?)",
            [
                ("run-a", "강서구 MFC 후보. 연면적 200~500㎡", "done", None),
                ("run-b", "양천구 MFC 후보. 연면적 200~500㎡", "done", None),
                ("run-error", "마포구 MFC 후보", "error", "외부 API 오류"),
            ],
        )
        candidates = []
        for index in range(1, 12):
            candidates.append((
                "run-a", f"서울 강서구 후보 {index}", "강서구", "화곡동",
                37.0, 126.0, "kakao", "기타용도", 1000, 0.6, 0.2,
                500, 2, 1, 100 - index, None, None,
            ))
        candidates.extend([
            ("run-a", "서울 강서구 후보 1", "강서구", "화곡동", 37.0, 126.0, "kakao", "기타용도", 1000, 0.6, 0.2, 100, 9, 0, 1, None, None),
            ("run-a", "서울 양천구 확장 후보", "양천구", "신월동", 37.0, 126.0, "kakao", "기타용도", 1000, 0.6, 0.2, 500, 2, 1, 100, None, None),
            ("run-b", "서울 양천구 후보 1", "양천구", "신월동", 37.0, 126.0, "kakao", "기타용도", 1000, 0.6, 0.2, 400, 4, 0, 95, None, None),
        ])
        conn.executemany(
            "INSERT INTO candidates VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            candidates,
        )
        conn.commit()
        conn.close()

        headers = [
            "기준연월", "시도명", "시군구명", "읍면동명", "계",
            "20세남자", "40세여자", "65세남자", "80세여자",
        ]
        with self.population_path.open("w", encoding="cp949", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=headers)
            writer.writeheader()
            writer.writerows([
                {"기준연월": "2026-04", "시도명": "서울특별시", "시군구명": "강서구", "읍면동명": "화곡동", "계": 1000, "20세남자": 300, "40세여자": 300, "65세남자": 100, "80세여자": 100},
                {"기준연월": "2026-04", "시도명": "서울특별시", "시군구명": "양천구", "읍면동명": "신월동", "계": 900, "20세남자": 260, "40세여자": 260, "65세남자": 100, "80세여자": 100},
                {"기준연월": "2026-04", "시도명": "서울특별시", "시군구명": "마포구", "읍면동명": "공덕동", "계": 5000, "20세남자": 2500, "40세여자": 1500, "65세남자": 100, "80세여자": 100},
            ])

        self._write_rent_rates(30.0, 40.0)
        with self.rent_market_path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["market_name", "districts", "market_type", "lat", "lng", "radius_m", "keywords"])
            writer.writerow(["화곡", "강서구", "area", 37.54, 126.84, 2000, "화곡동;화곡"])
            writer.writerow(["목동", "양천구", "area", 37.53, 126.86, 2000, "목동;신월동"])
            writer.writerow(["상계역", "노원구", "station", 37.66, 127.07, 1000, "상계역;상계동"])

    def _write_rent_rates(self, gangseo_rate: float, yangcheon_rate: float):
        with self.rent_path.open("w", encoding="cp949", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["No", "지역", "지역", "지역", "2026년 1분기"])
            writer.writerow(["No", "지역", "지역", "지역", "임대료"])
            writer.writerow(["No", "지역", "지역", "지역", "천원/㎡"])
            writer.writerow([1, "서울", "기타", "화곡", gangseo_rate])
            writer.writerow([2, "서울", "기타", "목동", yangcheon_rate])
            writer.writerow([3, "서울", "기타", "상계역", 20.0])

    def compare(self, run_ids):
        return compare_runs(
            run_ids,
            self.db_path,
            self.population_path,
            self.rent_path,
            self.rent_market_path,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_compare_runs_uses_all_unique_in_district_passed_candidates(self):
        result = self.compare(["run-a", "run-b"])
        region_a, region_b = result["regions"]
        self.assertEqual(region_a["candidate_stats"]["passed_count"], 11)
        self.assertEqual(region_a["candidate_stats"]["duplicate_count"], 1)
        self.assertEqual(region_a["candidate_stats"]["excluded_out_of_district_count"], 1)
        self.assertEqual(region_a["candidate_availability"]["score"], 100)
        self.assertEqual(len(region_a["top3"]), 3)
        self.assertEqual(
            [candidate["comparison_rank"] for candidate in region_a["top3"]],
            [1, 2, 3],
        )
        self.assertEqual(region_b["candidate_availability"]["score"], 10)
        self.assertEqual(result["recommendation"]["status"], "recommended")
        self.assertEqual(result["recommendation"]["recommended_run_ids"], ["run-a"])
        self.assertEqual(result["formula"]["version"], "comparison-v6")
        self.assertTrue(result["formula"]["rent"]["applied"])
        self.assertEqual(result["formula"]["rent"]["seoul_min_rate_thousand_sqm"], 20.0)
        self.assertEqual(result["formula"]["rent"]["seoul_min_markets"], ["상계역"])
        self.assertEqual(region_a["rent"]["representative_rate_thousand_sqm"], 30.0)
        self.assertEqual(region_a["rent"]["score"], 66.67)
        self.assertEqual(region_b["rent"]["score"], 50.0)

    def test_failed_and_missing_runs_return_structured_insufficient_result(self):
        result = self.compare(["run-error", "does-not-exist"])
        self.assertFalse(result["regions"][0]["eligible"])
        self.assertEqual(result["regions"][1]["run_status"], "not_found")
        self.assertEqual(result["recommendation"]["status"], "insufficient_data")

    def test_one_eligible_region_does_not_receive_relative_or_final_score(self):
        result = self.compare(["run-a", "run-error"])
        self.assertTrue(result["regions"][0]["eligible"])
        self.assertIsNone(result["regions"][0]["demand"])
        self.assertIsNone(result["regions"][0]["final_score"])
        self.assertEqual(result["recommendation"]["status"], "insufficient_data")

    def test_duplicate_district_runs_are_rejected(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?)",
            ("run-a-copy", "강서구 MFC 후보. 연면적 200~500㎡", "done", None),
        )
        conn.commit()
        conn.close()

        with self.assertRaisesRegex(ValueError, "서로 다른 자치구"):
            self.compare(["run-a", "run-a-copy"])

    def test_different_analysis_conditions_do_not_produce_a_recommendation(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "UPDATE runs SET query = ? WHERE run_id = ?",
            ("양천구 MFC 후보. 연면적 500㎡ 이하", "run-b"),
        )
        conn.commit()
        conn.close()

        result = self.compare(["run-a", "run-b"])
        self.assertFalse(result["conditions_consistent"])
        self.assertTrue(any("세부 조건" in warning for warning in result["warnings"]))
        self.assertEqual(result["recommendation"]["status"], "insufficient_data")
        self.assertTrue(all(region["final_score"] is None for region in result["regions"]))

    def test_ineligible_region_is_not_used_for_relative_demand_normalization(self):
        baseline = self.compare(["run-a", "run-b"])
        with_failed = self.compare(["run-a", "run-b", "run-error"])
        baseline_scores = [region["demand"]["score"] for region in baseline["regions"]]
        compared_scores = [region["demand"]["score"] for region in with_failed["regions"][:2]]
        self.assertEqual(compared_scores, baseline_scores)
        self.assertIsNone(with_failed["regions"][2]["demand"])

    def test_score_gap_under_one_returns_joint_recommendation(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "INSERT INTO candidates SELECT 'run-b', '서울 양천구 복제 ' || address, '양천구', adm_dong, lat, lng, geocode_source, zone_type, pop_density, worker_ratio, elderly_ratio, floor_area, floors, basement_floors, soft_score, final_rank, final_reason FROM candidates WHERE run_id='run-a' AND district='강서구'"
        )
        conn.commit()
        conn.close()
        # Make population inputs identical so only identical candidate metrics remain.
        with self.population_path.open("w", encoding="cp949", newline="") as file:
            headers = ["기준연월", "시도명", "시군구명", "읍면동명", "계", "20세남자", "65세남자"]
            writer = csv.DictWriter(file, fieldnames=headers)
            writer.writeheader()
            for district in ("강서구", "양천구"):
                writer.writerow({"기준연월": "2026-04", "시도명": "서울특별시", "시군구명": district, "읍면동명": "테스트동", "계": 1000, "20세남자": 600, "65세남자": 200})
        self._write_rent_rates(30.0, 30.0)
        result = self.compare(["run-a", "run-b"])
        self.assertEqual(result["recommendation"]["status"], "joint_recommendation")
        self.assertCountEqual(result["recommendation"]["recommended_run_ids"], ["run-a", "run-b"])


if __name__ == "__main__":
    unittest.main()
