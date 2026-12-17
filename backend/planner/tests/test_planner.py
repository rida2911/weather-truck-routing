from django.test import SimpleTestCase

from planner.services.geo import M_PER_MILE, TimedPolyline
from planner.services.planner import explain, make_checkpoints, ranking_key, summarize


def straight_line(miles: float) -> TimedPolyline:
    deg = miles / 69.09
    coords = [(deg * i / 100, 0.0) for i in range(101)]
    return TimedPolyline.build(coords, None, max_speed_mps=60 * M_PER_MILE / 3600)


class Checkpoints(SimpleTestCase):
    def test_spacing_and_destination(self):
        line = straight_line(110)
        cps = make_checkpoints(line, 25, hos_enabled=False)
        miles = [round(c.mile, 1) for c in cps]
        self.assertEqual(miles[:5], [0, 25, 50, 75, 100])
        self.assertAlmostEqual(cps[-1].mile, line.length_m / M_PER_MILE, places=3)

    def test_coverage_sums_to_route_length(self):
        for interval in (10, 25, 50):
            line = straight_line(237)
            cps = make_checkpoints(line, interval, hos_enabled=False)
            self.assertAlmostEqual(sum(c.covers_mi for c in cps), line.length_m / M_PER_MILE, places=6)

    def test_eta_uses_truck_speed_and_hos(self):
        line = straight_line(600)  # 10h at 60 mph -> a 30 min break before the end
        cps = make_checkpoints(line, 50, hos_enabled=True)
        self.assertAlmostEqual(cps[-1].drive_s / 3600, line.driving_s / 3600, places=3)
        self.assertAlmostEqual(cps[-1].elapsed_s - cps[-1].drive_s, 1800, places=3)


def route(rid, severe=0.0, high=0.0, no_travel=0.0, avg=0.0, hours=10.0):
    return {"id": rid, "avg_risk": avg, "elapsed_s": int(hours * 3600),
            "risk_miles": {"Low": 0.0, "Moderate": 0.0, "High": high, "Severe": severe, "No Travel": no_travel}}


class Recommendation(SimpleTestCase):
    def best(self, routes):
        return min(routes, key=ranking_key)["id"]

    def test_severe_miles_beat_travel_time(self):
        self.assertEqual(self.best([route("A", severe=20, hours=10), route("B", severe=0, hours=13)]), "B")

    def test_high_miles_break_severe_tie(self):
        self.assertEqual(self.best([route("A", high=40), route("B", high=10, hours=12)]), "B")

    def test_average_risk_then_time(self):
        self.assertEqual(self.best([route("A", avg=0.4), route("B", avg=0.2, hours=11)]), "B")
        self.assertEqual(self.best([route("A", hours=11), route("B", hours=10)]), "B")

    def test_tiny_average_risk_difference_does_not_beat_much_shorter_time(self):
        self.assertEqual(self.best([route("A", avg=0.04, hours=9.5), route("B", avg=0.02, hours=21.7)]), "A")

    def test_no_travel_is_worst(self):
        self.assertEqual(self.best([route("A", no_travel=5), route("B", severe=200)]), "B")

    def test_explanation_names_deciding_criterion(self):
        a, b = route("A", severe=0, hours=12), route("B", severe=42, hours=10)
        self.assertIn("Severe miles", explain(a, [b]))
        same_a, same_b = route("A", hours=9), route("B", hours=10)
        self.assertIn("faster", explain(same_a, [same_b]))

    def test_summary(self):
        rows = [{"level": 0, "covers_mi": 30}, {"level": 3, "covers_mi": 10}]
        s = summarize(rows, 40)
        self.assertEqual(s["risk_miles"]["Severe"], 10)
        self.assertAlmostEqual(s["avg_risk"], 0.75)
        self.assertEqual(s["max_level_name"], "Severe")
