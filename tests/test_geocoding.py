import unittest
from unittest.mock import patch

from collector import GeocodeRateLimitError, geocode_with_fallback


class GeocodingSafetyTests(unittest.TestCase):
    def test_failed_address_search_never_uses_district_center(self):
        with (
            patch("collector._get_cached_geocode", return_value=None),
            patch("collector.geocode", return_value=None),
        ):
            result = geocode_with_fallback("서울특별시 은평구 대조동 240", "은평구")

        self.assertEqual(result, (None, None, "unresolved"))

    def test_rate_limit_never_uses_district_center(self):
        with (
            patch("collector._get_cached_geocode", return_value=None),
            patch(
                "collector.geocode",
                side_effect=GeocodeRateLimitError("API limit has been exceeded."),
            ),
        ):
            result = geocode_with_fallback("서울특별시 은평구 대조동 240", "은평구")

        self.assertEqual(result, (None, None, "unresolved"))


if __name__ == "__main__":
    unittest.main()
