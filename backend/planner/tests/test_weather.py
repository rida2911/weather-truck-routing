import time
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from planner.services import weather


def fake_location(t0):
    return {
        "utc_offset_seconds": -21600, "timezone_abbreviation": "CST",
        "hourly": {
            "time": [t0, t0 + 3600],
            "wind_speed_10m": [20.0, 40.0], "wind_gusts_10m": [30.0, 50.0],
            "rain": [2.54, 5.08], "showers": [0.0, 2.54],      # mm
            "snowfall": [0.0, 2.54],                            # cm
            "temperature_2m": [30.0, 32.0],
        },
    }


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class Weather(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_units_and_interpolation(self):
        t0 = int(time.time() // 3600 * 3600)
        s = weather._parse(fake_location(t0))
        self.assertAlmostEqual(s.rain_in[0], 0.1)    # 2.54 mm
        self.assertAlmostEqual(s.rain_in[1], 0.3)    # rain + showers
        self.assertAlmostEqual(s.snow_in[1], 1.0)    # 2.54 cm
        mid = s.at(t0 + 1800)
        self.assertAlmostEqual(mid["wind_mph"], 30.0)
        self.assertAlmostEqual(mid["rain_in_hr"], 0.2)
        self.assertIsNone(s.at(t0 + 5 * 3600))

    def test_forecasts_batches_and_caches(self):
        t0 = int(time.time() // 3600 * 3600)
        points = [(-96.8, 32.78), (-96.801, 32.781), (-90.0, 35.0)]  # first two share a grid cell
        calls = []

        def fake_get(service, url, params=None, timeout=0):
            n = len(params["latitude"].split(","))
            calls.append(n)
            return [fake_location(t0) for _ in range(n)] if n > 1 else fake_location(t0)

        with mock.patch.object(weather, "get_json", side_effect=fake_get):
            out = weather.forecasts(points, t0, t0 + 3600)
            self.assertEqual(len(out), 2)
            weather.forecasts(points, t0, t0 + 3600)
        self.assertEqual(calls, [2])  # second call served from cache

    def test_horizon_check(self):
        with self.assertRaises(weather.UpstreamError):
            weather.window_days(time.time(), time.time() + 20 * 86400)

    def test_parse_client_data(self):
        t0 = int(time.time() // 3600 * 3600)
        out = weather.parse_client([(-96.8, 32.8)], [fake_location(t0)])
        self.assertIn(weather.grid_key(-96.8, 32.8), out)
        with self.assertRaises(weather.UpstreamError):
            weather.parse_client([(-96.8, 32.8), (-90.0, 35.0)], [fake_location(t0)])
        with self.assertRaises(weather.UpstreamError):
            weather.parse_client([(-96.8, 32.8)], [{"hourly": "nope"}])
