from django.test import SimpleTestCase

from planner.services.geo import M_PER_MILE, PointIndex, TimedPolyline, haversine_m


class Geo(SimpleTestCase):
    def setUp(self):
        # Straight line along the equator, ~69 miles per degree.
        self.coords = [(float(i), 0.0) for i in range(11)]

    def test_haversine_one_degree(self):
        self.assertAlmostEqual(haversine_m((0, 0), (1, 0)) / M_PER_MILE, 69.1, delta=0.1)

    def test_speed_cap(self):
        fast = [1.0] * 10  # 1 second per 111 km would be absurdly fast
        line = TimedPolyline.build(self.coords, fast, max_speed_mps=30.0)
        self.assertAlmostEqual(line.driving_s, line.length_m / 30.0, places=3)

    def test_router_durations_kept_when_slower_than_cap(self):
        slow = [10_000.0] * 10
        line = TimedPolyline.build(self.coords, slow, max_speed_mps=30.0)
        self.assertEqual(line.driving_s, 100_000.0)

    def test_interpolation(self):
        line = TimedPolyline.build(self.coords, None, max_speed_mps=30.0, min_segment_m=0)
        p, t = line.at_distance(line.length_m / 2)
        self.assertAlmostEqual(p[0], 5.0, places=6)
        self.assertAlmostEqual(t, line.driving_s / 2, places=3)
        p2, d = line.at_time(line.driving_s / 4)
        self.assertAlmostEqual(d, line.length_m / 4, places=1)

    def test_point_index(self):
        idx = PointIndex([(0.0, 0.0)], radius_m=1000)
        self.assertTrue(idx.near((0.005, 0.0)))
        self.assertFalse(idx.near((0.02, 0.0)))

    def test_tiny_segments_are_merged_without_changing_totals(self):
        dense = [(i * 0.0001, 0.0) for i in range(1001)]  # ~11 m apart
        durations = [1.0] * 1000
        merged = TimedPolyline.build(dense, durations, max_speed_mps=30.0, min_segment_m=150)
        raw = TimedPolyline.build(dense, durations, max_speed_mps=30.0, min_segment_m=0)
        self.assertLess(len(merged.coords), 100)
        self.assertAlmostEqual(merged.length_m, raw.length_m, places=3)
        self.assertAlmostEqual(merged.driving_s, raw.driving_s, places=6)
