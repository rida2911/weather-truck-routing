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
