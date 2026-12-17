from django.test import SimpleTestCase

from planner.services.hos import HOUR, drive_at_elapsed, elapsed_seconds, stops_for_trip


class HoursOfService(SimpleTestCase):
    def test_disabled_is_identity(self):
        self.assertEqual(elapsed_seconds(30 * HOUR, enabled=False), 30 * HOUR)

    def test_short_trip_has_no_stops(self):
        self.assertEqual(elapsed_seconds(8 * HOUR), 8 * HOUR)
        self.assertEqual(stops_for_trip(8 * HOUR), [])

    def test_break_after_8h(self):
        self.assertEqual(elapsed_seconds(9 * HOUR), 9.5 * HOUR)

    def test_exactly_11h_no_rest(self):
        self.assertEqual(elapsed_seconds(11 * HOUR), 11.5 * HOUR)

    def test_rest_after_11h(self):
        # 11h drive + 0.5 break + 10 rest + 1h drive
        self.assertEqual(elapsed_seconds(12 * HOUR), 22.5 * HOUR)

    def test_two_days(self):
        # Day 1: 21.5h cycle; day 2: 8h + 0.5 + 1h
        self.assertEqual(elapsed_seconds(20 * HOUR), 21.5 * HOUR + 9.5 * HOUR)

    def test_stops(self):
        stops = stops_for_trip(20 * HOUR)
        self.assertEqual([s.kind for s in stops], ["break", "rest", "break"])
        self.assertEqual(stops[1].start_s, 11.5 * HOUR)
        self.assertEqual(stops[2].start_s, 29.5 * HOUR)

    def test_inverse(self):
        for drive in (0, 3, 8, 9, 11, 12, 19, 22, 30):
            e = elapsed_seconds(drive * HOUR)
            self.assertAlmostEqual(drive_at_elapsed(e), drive * HOUR, places=6)
        self.assertEqual(drive_at_elapsed(8.25 * HOUR), 8 * HOUR)    # on the 30-min break
        self.assertEqual(drive_at_elapsed(15 * HOUR), 11 * HOUR)     # during the 10h rest
