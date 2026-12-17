from django.test import SimpleTestCase

from planner.services.risk import (HIGH, LOW, MODERATE, NO_TRAVEL, SEVERE, assess, rain_level,
                                   snow_level, wind_level, wind_level_with_load)


class WindBands(SimpleTestCase):
    def test_edges(self):
        cases = [(0, LOW), (24.9, LOW), (25, MODERATE), (34.9, MODERATE), (35, HIGH),
                 (44.9, HIGH), (45, SEVERE), (54.9, SEVERE), (55, NO_TRAVEL), (80, NO_TRAVEL)]
        for mph, level in cases:
            with self.subTest(mph=mph):
                self.assertEqual(wind_level(mph), level)


class RainBands(SimpleTestCase):
    def test_edges(self):
        cases = [(0, LOW), (0.099, LOW), (0.10, MODERATE), (0.249, MODERATE), (0.25, HIGH),
                 (0.499, HIGH), (0.50, SEVERE), (1.00, SEVERE), (1.001, NO_TRAVEL)]
        for v, level in cases:
            with self.subTest(v=v):
                self.assertEqual(rain_level(v), level)


class SnowBands(SimpleTestCase):
    def test_edges(self):
        cases = [(0, LOW), (0.49, LOW), (0.5, MODERATE), (1.0, HIGH), (1.99, HIGH),
                 (2.0, SEVERE), (3.0, SEVERE), (3.01, NO_TRAVEL)]
        for v, level in cases:
            with self.subTest(v=v):
                self.assertEqual(snow_level(v), level)


class LoadRules(SimpleTestCase):
    def test_55_mph_no_travel_any_load(self):
        self.assertEqual(wind_level_with_load(55, 0)[0], NO_TRAVEL)

    def test_45_54_mph_heavy_load_no_travel(self):
        self.assertEqual(wind_level_with_load(50, 30_001)[0], NO_TRAVEL)
        self.assertEqual(wind_level_with_load(50, 30_000)[0], SEVERE)  # "over 30,000" only

    def test_35_44_mph_heavier_load_severe(self):
        self.assertEqual(wind_level_with_load(40, 40_001)[0], SEVERE)
        self.assertEqual(wind_level_with_load(40, 40_000)[0], HIGH)
        self.assertEqual(wind_level_with_load(40, 35_000)[0], HIGH)  # only >30k rule is for 45–54

    def test_light_wind_not_affected_by_load(self):
        self.assertEqual(wind_level_with_load(30, 80_000)[0], MODERATE)


class Assess(SimpleTestCase):
    def test_worst_condition_wins(self):
        a = assess(wind_mph=10, rain_in_hr=0.3, snow_in_hr=0, load_lbs=20_000)
        self.assertEqual(a.level, HIGH)
        self.assertEqual(a.drivers, ("Rain 0.30 in/hr",))

    def test_load_rule_reason_is_reported(self):
        a = assess(wind_mph=47, rain_in_hr=0, snow_in_hr=0, load_lbs=36_000)
        self.assertEqual(a.level, NO_TRAVEL)
        self.assertIn("30,000 lb", a.drivers[0])

    def test_index_matches_level(self):
        for wind in (0, 12, 25, 33, 40, 47, 54, 60):
            for rain in (0, 0.05, 0.3, 1.0, 1.5):
                for load in (10_000, 45_000):
                    a = assess(wind, rain, 0, load)
                    self.assertEqual(min(int(a.index), 4), a.level, (wind, rain, load, a))
