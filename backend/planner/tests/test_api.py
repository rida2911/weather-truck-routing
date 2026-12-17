import json
from datetime import datetime, timedelta, timezone

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

MOCK = dict(
    PROVIDERS="mock",
    ALLOWED_HOSTS=["testserver"],
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)


def body(**over):
    data = {
        "origin": {"lat": 32.7767, "lon": -96.797, "label": "Dallas"},
        "destination": {"lat": 41.8781, "lon": -87.6298, "label": "Chicago"},
        "departure": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        "load_lbs": 36000, "interval_mi": 25, "hos": True,
    }
    data.update(over)
    return json.dumps(data)


@override_settings(**MOCK)
class PlanApi(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def post(self, url, payload):
        return self.client.post(url, payload, content_type="application/json")

    def test_plan_shape(self):
        r = self.post("/api/plan", body())
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(len(d["routes"]), 3)
        self.assertEqual(sum(1 for x in d["routes"] if x["recommended"]), 1)
        self.assertTrue(d["meta"]["mock"])
        first = d["routes"][0]
        for key in ("geometry", "checkpoints", "risk_miles", "avg_risk", "timeline", "stops", "arrival"):
            self.assertIn(key, first)
        cp = first["checkpoints"][1]
        self.assertAlmostEqual(cp["mile"], 25.0)
        self.assertGreater(cp["eta"], d["meta"]["departure"])
        total = sum(first["risk_miles"].values())
        self.assertAlmostEqual(total, first["distance_mi"], delta=0.5)

    def test_interval_changes_checkpoint_count(self):
        n10 = len(self.post("/api/plan", body(interval_mi=10)).json()["routes"][0]["checkpoints"])
        n50 = len(self.post("/api/plan", body(interval_mi=50)).json()["routes"][0]["checkpoints"])
        self.assertGreater(n10, n50 * 4)

    def test_heavier_load_never_lowers_risk(self):
        light = self.post("/api/plan", body(load_lbs=10_000)).json()["routes"]
        heavy = self.post("/api/plan", body(load_lbs=45_000)).json()["routes"]
        for a, b in zip(light, heavy):
            for ca, cb in zip(a["checkpoints"], b["checkpoints"]):
                self.assertGreaterEqual(cb["level"], ca["level"])

    def test_validation(self):
        self.assertEqual(self.post("/api/plan", body(load_lbs=-5)).status_code, 400)
        self.assertEqual(self.post("/api/plan", body(interval_mi=15)).status_code, 400)
        past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        r = self.post("/api/plan", body(departure=past))
        self.assertEqual(r.status_code, 400)
        self.assertIn("departure", r.json()["fields"])

    def test_heatmap(self):
        plan = self.post("/api/plan", body()).json()
        pts = plan["heatmap_grid"]["points"]
        departure = datetime.fromtimestamp(plan["meta"]["departure"], timezone.utc).isoformat()
        r = self.post("/api/heatmap", json.dumps({"points": pts, "departure": departure, "load_lbs": 36000}))
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(len(d["hours"]), 49)
        self.assertEqual(len(d["risk"][0]), len(pts))

    def test_geocode(self):
        r = self.client.get("/api/geocode", {"q": "dallas"})
        self.assertEqual(r.json()["results"][0]["label"], "Dallas, Tx")


@override_settings(**MOCK)
class TwoStepApi(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def post(self, url, payload):
        return self.client.post(url, json.dumps(payload) if not isinstance(payload, str) else payload,
                                content_type="application/json")

    def test_prepare_then_score_matches_one_shot(self):
        prep = self.post("/api/plan/prepare", body()).json()
        self.assertEqual(prep["weather_source"], "server")  # mock mode always fetches on the server
        self.assertTrue(prep["weather_fetch"]["points"])
        scored = self.post("/api/plan/score", {"plan_id": prep["plan_id"]})
        self.assertEqual(scored.status_code, 200)
        one_shot = self.post("/api/plan", body()).json()
        self.assertEqual(scored.json()["recommended_id"], one_shot["recommended_id"])
        self.assertIn("heatmap_fetch", scored.json()["meta"])

    def test_score_with_browser_forecasts(self):
        from planner.services import mock as mk
        prep = self.post("/api/plan/prepare", body()).json()
        points = [tuple(p) for p in prep["weather_fetch"]["points"]]
        now = datetime.now(timezone.utc).timestamp()
        series = mk.forecasts(points, now, now + 3 * 86400)

        def as_open_meteo(s):
            return {"utc_offset_seconds": s.utc_offset_s, "timezone_abbreviation": s.tz_abbr,
                    "hourly": {"time": s.times, "wind_speed_10m": s.wind_mph, "wind_gusts_10m": s.gust_mph,
                               "rain": [v * 25.4 for v in s.rain_in], "showers": [0.0] * len(s.times),
                               "snowfall": [v * 2.54 for v in s.snow_in], "temperature_2m": s.temp_f}}

        from planner.services.weather import grid_key
        forecasts = [as_open_meteo(series[grid_key(*p)]) for p in points]
        r = self.post("/api/plan/score", {"plan_id": prep["plan_id"], "forecasts": forecasts})
        self.assertEqual(r.status_code, 200)
        server = self.post("/api/plan/score", {"plan_id": prep["plan_id"]}).json()
        self.assertEqual(r.json()["recommended_id"], server["recommended_id"])
        self.assertEqual([c["level"] for c in r.json()["routes"][0]["checkpoints"]],
                         [c["level"] for c in server["routes"][0]["checkpoints"]])

    def test_wrong_forecast_count_is_rejected(self):
        prep = self.post("/api/plan/prepare", body()).json()
        r = self.post("/api/plan/score", {"plan_id": prep["plan_id"], "forecasts": [{"hourly": {}}]})
        self.assertEqual(r.status_code, 502)

    def test_expired_plan(self):
        r = self.post("/api/plan/score", {"plan_id": "00000000-0000-0000-0000-000000000000"})
        self.assertEqual(r.status_code, 410)
