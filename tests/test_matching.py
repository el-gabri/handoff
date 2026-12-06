"""Field comparison rules: what counts as the same mark, room and width."""
import unittest

from takeoff_eval.matching import compare_mark, compare_room, compare_width, normalize_mark, normalize_room
from tests.helpers import CFG


class MarkTest(unittest.TestCase):
    def test_marks_compare_case_and_separator_insensitively(self):
        self.assertEqual(normalize_mark(" w-05 "), "W05")
        self.assertEqual(compare_mark("w-05", "W05"), "ok")

    def test_different_marks_are_wrong(self):
        self.assertEqual(compare_mark("W12", "W05"), "wrong")

    def test_mark_invented_where_reference_has_none(self):
        self.assertEqual(compare_mark("W1", None), "invented")

    def test_mark_omitted_where_reference_has_one(self):
        self.assertEqual(compare_mark(None, "A"), "omitted")

    def test_both_marks_unknown_is_correct(self):
        self.assertEqual(compare_mark(None, None), "ok")


class RoomTest(unittest.TestCase):
    def test_rooms_compare_after_case_space_and_punctuation_normalization(self):
        self.assertEqual(normalize_room("  ADU Bedroom+ Living "), "adu bedroom living")
        self.assertEqual(compare_room("Primary  Bath", "primary bath"), "ok")

    def test_numbered_rooms_are_not_interchangeable(self):
        self.assertEqual(compare_room("bedroom 1", "bedroom 2"), "wrong")

    def test_room_omitted_or_invented(self):
        self.assertEqual(compare_room(None, "kitchen"), "omitted")
        self.assertEqual(compare_room("kitchen", None), "invented")


class WidthTest(unittest.TestCase):
    def test_scheduled_fraction_retained_is_exact(self):
        self.assertEqual(compare_width(61.375, 61.375, CFG), "exact")
        self.assertEqual(compare_width(40, 40.0, CFG), "exact")

    def test_rounded_fraction_is_close_but_not_exact(self):
        self.assertEqual(compare_width(38, 38.5, CFG), "close")

    def test_relative_tolerance_applies_to_wide_units(self):
        # 2% of 252 in is 5.04 in.
        self.assertEqual(compare_width(256, 252, CFG), "close")
        self.assertEqual(compare_width(260, 252, CFG), "wrong")

    def test_different_nominal_size_is_wrong(self):
        self.assertEqual(compare_width(48, 36, CFG), "wrong")

    def test_assembly_width_reported_for_a_unit_is_flagged(self):
        self.assertEqual(compare_width(120, 40, CFG), "assembly")  # 3 x 40
        self.assertEqual(compare_width(569, 220, CFG, assembly_widths=(569.0,)), "assembly")

    def test_unknown_reference_width_expects_null(self):
        self.assertEqual(compare_width(None, None, CFG), "exact")
        self.assertEqual(compare_width(36, None, CFG), "invented")

    def test_missing_or_unreadable_predicted_width(self):
        self.assertEqual(compare_width(None, 36, CFG), "omitted")
        self.assertEqual(compare_width(None, 36, CFG, pred_invalid=True), "invalid")


if __name__ == "__main__":
    unittest.main()
