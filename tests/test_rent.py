import unittest

from rent import (
    RentalMarket,
    RentalMatcher,
    enrich_candidate_with_rent,
    score_rent_against_seoul_min,
    summarize_candidate_rents,
)


class RentMatchingTests(unittest.TestCase):
    def setUp(self):
        self.matcher = RentalMatcher([
            RentalMarket(
                name="화곡",
                districts=("강서구",),
                market_type="area",
                lat=37.5415,
                lng=126.8404,
                radius_m=2000,
                keywords=("화곡동", "화곡"),
                rate_thousand_sqm=30.1,
            ),
            RentalMarket(
                name="까치산역",
                districts=("강서구",),
                market_type="station",
                lat=37.53223,
                lng=126.84644,
                radius_m=900,
                keywords=("까치산역",),
                rate_thousand_sqm=31.8,
            ),
            RentalMarket(
                name="목동",
                districts=("양천구",),
                market_type="area",
                lat=37.5261,
                lng=126.8643,
                radius_m=2200,
                keywords=("목동",),
                rate_thousand_sqm=40.4,
            ),
        ])

    def test_nearby_station_beats_broad_dong_name(self):
        result = enrich_candidate_with_rent({
            "address": "서울 강서구 화곡동 24-198",
            "district": "강서구",
            "adm_dong": "화곡동",
            "lat": 37.5323,
            "lng": 126.8465,
            "floor_area": 500,
        }, self.matcher)
        self.assertEqual(result["rent_market"], "까치산역")
        self.assertEqual(result["rent_match_level"], "역세권 거리")
        self.assertEqual(result["rent_rate_thousand_sqm"], 31.8)
        self.assertEqual(result["estimated_monthly_rent_won"], 15_900_000)

    def test_dong_name_is_used_when_no_station_is_nearby(self):
        result = enrich_candidate_with_rent({
            "address": "서울 강서구 화곡동 1008-17",
            "district": "강서구",
            "adm_dong": "화곡동",
            "lat": 37.5414,
            "lng": 126.8405,
            "floor_area": 499,
        }, self.matcher)
        self.assertEqual(result["rent_market"], "화곡")
        self.assertEqual(result["rent_match_quality"], "direct")

    def test_region_summary_averages_candidate_specific_rates(self):
        candidates = [
            {
                "address": "서울 강서구 화곡동 A", "district": "강서구", "adm_dong": "화곡동",
                "lat": 37.5414, "lng": 126.8405, "floor_area": 500,
            },
            {
                "address": "서울 강서구 화곡동 B", "district": "강서구", "adm_dong": "화곡동",
                "lat": 37.5323, "lng": 126.8465, "floor_area": 500,
            },
        ]
        summary = summarize_candidate_rents(candidates, self.matcher)
        self.assertEqual(summary["representative_rate_thousand_sqm"], 30.95)
        self.assertEqual(summary["matched_count"], 2)
        self.assertCountEqual(summary["markets"], ["화곡", "까치산역"])

    def test_rent_score_uses_fixed_seoul_minimum_not_compared_region_minimum(self):
        result = score_rent_against_seoul_min(
            {"강서구": 30.0, "양천구": 40.0},
            seoul_min_rate=24.8,
        )
        self.assertEqual(result["강서구"], 82.67)
        self.assertEqual(result["양천구"], 62.0)

    def test_district_name_is_not_mistaken_for_market_keyword(self):
        matcher = RentalMatcher([
            RentalMarket(
                name="동대문", districts=("동대문구",), market_type="market",
                lat=37.5711, lng=127.0096, radius_m=1000,
                keywords=("동대문",), rate_thousand_sqm=53.1,
            ),
            RentalMarket(
                name="장안동", districts=("동대문구",), market_type="area",
                lat=37.5707, lng=127.0717, radius_m=1600,
                keywords=("장안동",), rate_thousand_sqm=34.5,
            ),
        ])
        result = enrich_candidate_with_rent({
            "address": "서울특별시 동대문구 장안동 100",
            "district": "동대문구",
            "adm_dong": "장안동",
            "lat": 37.5707,
            "lng": 127.0717,
            "floor_area": 500,
        }, matcher)
        self.assertEqual(result["rent_market"], "장안동")


if __name__ == "__main__":
    unittest.main()
