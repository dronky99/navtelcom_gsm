"""ОТКЛЮЧЕНО: тесты подсчёта циклов по счётчику user_2u_2 (код в queries.py закомментирован)."""
# import unittest
#
# from navtelecom.web.queries import cycle_increments
#
#
# def total(values):
#     pts = [(i, v) for i, v in enumerate(values)]
#     return sum(inc for _, inc in cycle_increments(pts))
#
#
# class TestBucketCycles(unittest.TestCase):
#     def test_simple(self):
#         self.assertEqual(total([1, 1, 2, 2, 3]), 2)
#
#     def test_first_value_is_baseline(self):
#         self.assertEqual(total([500, 501]), 1)
#
#     def test_reset_to_zero(self):
#         self.assertEqual(total([5, 6, 0, 1, 2]), 3)
#
#     def test_overflow(self):
#         self.assertEqual(total([65533, 65534, 0, 1]), 2)
#
#     def test_small_drop_ignored(self):
#         # запоздавшая запись со старым значением не даёт лишних циклов
#         self.assertEqual(total([3, 4, 3, 4, 5]), 2)
#
#     def test_big_jump_rebaseline(self):
#         self.assertEqual(total([2, 3, 30000, 30001]), 2)
#
#     def test_indexes(self):
#         self.assertEqual(cycle_increments([(10, 1), (20, 1), (30, 3)]), [(2, 2)])
#
#
# if __name__ == "__main__":
#     unittest.main()
