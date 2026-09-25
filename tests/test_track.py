"""Тесты обработки трека для карты (без БД)."""
import unittest

from navtelecom.web.track import _event_visible, filter_outliers, haversine_m, simplify


class TestTrack(unittest.TestCase):
    def test_haversine(self):
        # 1° широты ≈ 111,2 км
        self.assertAlmostEqual(haversine_m(55.0, 61.0, 56.0, 61.0) / 1000, 111.2, delta=0.3)

    def test_outlier_removed(self):
        pts = [(0, 55.0, 61.0, 0.0), (10, 55.0001, 61.0, 4.0),
               (20, 55.5, 61.0, 0.0),          # скачок на 55 км за 10 с
               (30, 55.0003, 61.0, 4.0)]
        kept = filter_outliers(pts)
        self.assertEqual([p[0] for p in kept], [0, 10, 30])

    def test_duplicates_removed(self):
        pts = [(0, 55.0, 61.0, 0.0), (0, 55.0, 61.0, 0.0), (5, 55.00001, 61.0, 1.0)]
        self.assertEqual(len(filter_outliers(pts)), 2)

    def test_simplify_straight_line(self):
        pts = [(i, 55.0 + i * 1e-4, 61.0, 10.0) for i in range(100)]
        out = simplify(pts, 5.0)
        self.assertEqual([p[0] for p in out], [0, 99])

    def test_simplify_keeps_corner(self):
        pts = [(i, 55.0 + i * 1e-4, 61.0, 10.0) for i in range(50)]
        pts += [(50 + i, 55.0049, 61.0 + (i + 1) * 1e-4, 10.0) for i in range(50)]
        out = simplify(pts, 5.0)
        self.assertEqual(len(out), 3)

    def test_event_visibility(self):
        self.assertFalse(_event_visible(5899, "GPS_TIMER"))
        self.assertFalse(_event_visible(4548, "SH3_N"))
        self.assertFalse(_event_visible(0xFF00, "-"))
        self.assertTrue(_event_visible(4513, "SH1_Y"))
        self.assertTrue(_event_visible(4561, "SH4_Y"))


if __name__ == "__main__":
    unittest.main()
