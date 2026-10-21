"""Тесты времени работы ковша по статусу датчика (без БД)."""
import unittest

from navtelecom.web.queries import STATUS_NONE, split_by_bins, status_on, work_intervals


class TestBucketWork(unittest.TestCase):
    def test_status(self):
        self.assertIs(status_on(200), True)
        self.assertIs(status_on(1), True)
        self.assertIs(status_on(0), False)
        self.assertIsNone(status_on(STATUS_NONE))
        self.assertIsNone(status_on(None))

    def test_work_until_next_record(self):
        pts = [(0, False), (60, True), (120, True), (180, False), (240, True)]
        self.assertEqual(work_intervals(pts, 0, 300), [(60, 180), (240, 300)])

    def test_clip_to_period(self):
        # сработка началась до периода и продолжается после
        pts = [(-100, True), (50, True), (500, False)]
        self.assertEqual(work_intervals(pts, 0, 200), [(0, 200)])

    def test_gap_limit(self):
        # связь пропала: работу не растягиваем дольше 15 мин
        pts = [(0, True), (7200, False)]
        self.assertEqual(work_intervals(pts, 0, 10000), [(0, 900)])

    def test_no_data_not_counted(self):
        pts = [(0, None), (60, True), (120, None)]
        self.assertEqual(work_intervals(pts, 0, 300), [(60, 120)])

    def test_bins(self):
        self.assertEqual(split_by_bins([(30, 150)], [0, 60, 120, 180]), [30, 60, 30])


if __name__ == "__main__":
    unittest.main()
