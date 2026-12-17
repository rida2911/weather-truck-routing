from unittest import mock

from django.test import SimpleTestCase

from planner.services import routing


def osrm_route(coords, seconds_per_seg=60.0, summary="I 35"):
    return {"geometry": {"coordinates": coords},
            "legs": [{"summary": summary, "annotation": {"duration": [seconds_per_seg] * (len(coords) - 1)}}]}


def line(lon0, lat0, lon1, lat1, bend=0.0, n=60):
    pts = []
    for i in range(n + 1):
        t = i / n
        off = bend * (1 - (2 * t - 1) ** 2)
        pts.append([lon0 + (lon1 - lon0) * t, lat0 + (lat1 - lat0) * t + off])
    return pts


class RouteOptions(SimpleTestCase):
    def test_via_points_fill_up_to_three_distinct_routes(self):
        o, d = (-97.0, 33.0), (-88.0, 41.0)
        calls = []

        def fake_osrm(coords, alternatives):
            calls.append(len(coords))
            if len(coords) == 2:   # main request: one route plus a near-duplicate
                return [osrm_route(line(*o, *d)), osrm_route(line(*o, *d, bend=0.002))]
            via = coords[1]
            return [osrm_route([[o[0], o[1]], [via[0], via[1]], [d[0], d[1]]], summary="US 69")]

        with mock.patch.object(routing, "_osrm", side_effect=fake_osrm):
            options = routing.route_options(o, d, 3)
        self.assertEqual(len(options), 3)
        self.assertEqual(options[0].source, "osrm")
        self.assertTrue(all(opt.source == "osrm-via" for opt in options[1:]))
        times = [opt.line.driving_s for opt in options]
        self.assertEqual(times, sorted(times))

    def test_too_close(self):
        with self.assertRaises(routing.UpstreamError):
            routing.route_options((-97.0, 33.0), (-97.0, 33.001))
