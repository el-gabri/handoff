"""Run-level sanity checks on clear successes and failures.

All plans here are 3000 x 4000 px, so the association radius is 2% x 5000 = 100 px.
"""
import random
import unittest

from takeoff_eval.scoring import score_run
from tests.helpers import CFG, case, row, run

REFS = [
    row(1000, 1000, "A", 40, "tv room"),
    row(1000, 1000, "A", 40, "tv room"),
    row(1000, 1000, "A", 40, "tv room"),
    row(2000, 3000, "B", 24, "bathroom 3"),
    row(600, 2500, "K", 36, "art studio"),
]


class ClearSuccessesTest(unittest.TestCase):
    def test_reference_rows_as_prediction_score_perfectly(self):
        s = score_run(run(REFS), case(REFS), CFG)
        self.assertEqual((s.tp, s.fp, s.fn), (5, 0, 0))
        self.assertEqual((s.precision, s.recall, s.f1, s.strict_f1), (1.0, 1.0, 1.0, 1.0))
        self.assertEqual(s.count_error, 0)
        self.assertEqual((s.mark_acc, s.width_acc, s.width_exact_acc, s.room_acc), (1.0, 1.0, 1.0, 1.0))
        self.assertEqual(s.order_f1, 1.0)

    def test_small_placement_jitter_still_matches(self):
        preds = [row(r.x + 30, r.y - 20, r.mark, r.width_in, r.room) for r in REFS]
        s = score_run(run(preds), case(REFS), CFG)
        self.assertEqual((s.tp, s.strict_tp), (5, 5))
        self.assertAlmostEqual(s.loc_err_median_px, (30 ** 2 + 20 ** 2) ** 0.5)

    def test_units_sharing_an_anchor_are_paired_by_attributes(self):
        refs = [row(500, 500, "W5", 83.5, "great room"), row(500, 500, "TW1", 83.5, "great room")]
        preds = [row(503, 500, "TW1", 83.5, "great room"), row(498, 501, "W5", 83.5, "great room")]
        s = score_run(run(preds), case(refs), CFG)
        self.assertEqual((s.tp, s.strict_tp, s.mark_acc), (2, 2, 1.0))

    def test_shared_anchor_prefers_exact_width_over_swapped_close_width(self):
        refs = [row(500, 500, None, 42.0, "living room"), row(500, 500, None, 43.0, "living room")]
        preds = [row(504.3, 500.0, None, 43.0, "living room"), row(504.2, 500.0, None, 42.0, "living room")]
        s = score_run(run(preds), case(refs), CFG)
        self.assertEqual((s.tp, s.strict_tp, s.width_exact_acc), (2, 2, 1.0))

    def test_adjacent_openings_resolve_to_the_nearest_reference(self):
        refs = [row(1000, 1000, "K"), row(1096, 1000, "K")]
        preds = [row(1090, 1003, "K"), row(1004, 998, "K")]
        s = score_run(run(preds), case(refs), CFG)
        self.assertEqual(s.tp, 2)
        self.assertTrue(all(m.distance < 10 for m in s.matches))

    def test_scores_do_not_depend_on_row_order(self):
        preds = [row(r.x + 5, r.y, r.mark, 48 if r.mark == "K" else r.width_in, r.room) for r in REFS]
        preds.append(row(2500, 200, "Z", 30, "garage"))
        baseline = score_run(run(preds), case(REFS), CFG)
        rng = random.Random(3)
        for _ in range(20):
            shuffled_preds, shuffled_refs = preds[:], REFS[:]
            rng.shuffle(shuffled_preds)
            rng.shuffle(shuffled_refs)
            s = score_run(run(shuffled_preds), case(shuffled_refs), CFG)
            self.assertEqual((s.tp, s.fp, s.fn, s.strict_tp), (baseline.tp, baseline.fp, baseline.fn, baseline.strict_tp))


class ClearFailuresTest(unittest.TestCase):
    def test_empty_prediction_has_zero_recall_precision_and_f1(self):
        s = score_run(run([]), case(REFS), CFG)
        self.assertEqual((s.tp, s.fp, s.fn), (0, 0, 5))
        self.assertEqual((s.precision, s.recall, s.f1, s.strict_f1), (0.0, 0.0, 0.0, 0.0))
        self.assertEqual({u.reason for u in s.false_negatives}, {"missed"})

    def test_missing_output_is_scored_as_empty_and_keeps_its_status(self):
        s = score_run(run([], status="missing", time_sec=None, cost_usd=None), case(REFS), CFG)
        self.assertEqual((s.status, s.recall, s.fn), ("missing", 0.0, 5))

    def test_prediction_beyond_the_gate_is_a_false_positive_and_a_miss(self):
        refs = [row(1000, 1000)]
        s = score_run(run([row(1150, 1000)]), case(refs), CFG)
        self.assertEqual((s.tp, s.fp, s.fn), (0, 1, 1))
        self.assertEqual(s.false_positives[0].reason, "mislocated")
        self.assertEqual(s.false_negatives[0].reason, "mislocated")

    def test_prediction_far_from_every_reference_is_unexplained(self):
        s = score_run(run([row(1000, 1000), row(2900, 3900)]), case([row(1000, 1000)]), CFG)
        self.assertEqual((s.tp, s.fp), (1, 1))
        self.assertEqual(s.false_positives[0].reason, "no_nearby_reference")

    def test_collapsed_assembly_reports_missing_units_at_the_shared_anchor(self):
        refs = REFS[:3]  # three 40 in units of one 120 in assembly
        s = score_run(run([row(1003, 998, "A", 120, "tv room")]), case(refs), CFG)
        self.assertEqual((s.tp, s.fn, s.strict_tp), (1, 2, 0))
        self.assertEqual([u.reason for u in s.false_negatives], ["assembly_collapsed", "assembly_collapsed"])
        self.assertEqual(s.matches[0].width, "assembly")

    def test_joined_units_with_different_marks_flag_their_combined_width(self):
        # Two joined units 28 px apart (75.75 in + 38.5 in); reporting 114.25 in for one is an assembly width.
        refs = [row(2294, 2120, "N108", 75.75, "office"), row(2322, 2120, "N107", 38.5, "office")]
        preds = [row(2294, 2120, "N108", 114.25, "office"), row(2322, 2120, "N107", 38.5, "office")]
        s = score_run(run(preds), case(refs), CFG)
        self.assertEqual(sorted(m.width for m in s.matches), ["assembly", "exact"])

    def test_duplicate_prediction_is_an_extra_unit(self):
        refs = [row(1000, 1000, "E")]
        s = score_run(run([row(1000, 1000, "E"), row(1002, 1001, "E")]), case(refs), CFG)
        self.assertEqual((s.tp, s.fp), (1, 1))
        self.assertEqual(s.false_positives[0].reason, "extra_unit")
        self.assertEqual(s.count_error, 1)

    def test_duplicate_at_matched_opening_is_not_mislocated_onto_unrelated_miss(self):
        refs = [row(1000, 1000, "E", 36, "entry"), row(910, 1060, "D", 36, "mudroom")]
        preds = [row(1002, 1000, "E", 36, "entry"), row(925, 975, "E", 36, "entry")]
        s = score_run(run(preds), case(refs), CFG)
        self.assertEqual((s.tp, s.fp, s.fn), (1, 1, 1))
        self.assertEqual(s.false_positives[0].reason, "extra_unit")
        self.assertEqual(s.false_negatives[0].reason, "missed")

    def test_unrelated_mark_within_3r_is_not_called_mislocated(self):
        refs = [row(1000, 1000, "101", 20, "pwr.")]
        preds = [row(1250, 1000, "104A", 37.5, "kitchen")]
        s = score_run(run(preds), case(refs), CFG)
        self.assertEqual(s.false_positives[0].reason, "no_nearby_reference")
        self.assertEqual(s.false_negatives[0].reason, "missed")

    def test_distant_prediction_with_two_conflicting_attributes_is_not_matched(self):
        # 85 px = 0.85 of the radius, plus 0.1 per disagreeing field: 0.85 + 0.2 >= 1.0.
        # Attribute-aware association rejects it (tp=0, strict_f1=0), while purely spatial detection counts it.
        refs = [row(1000, 1000, "D", 36, "mudroom")]
        s = score_run(run([row(1085, 1000, "E", 36, "entry")]), case(refs), CFG)
        self.assertEqual((s.tp, s.strict_tp, s.strict_f1), (0, 0, 0.0))
        self.assertEqual((s.spatial_tp, s.f1, s.precision, s.recall), (1, 1.0, 1.0, 1.0))

    def test_duplicate_at_found_opening_never_counts_as_detecting_a_nearby_miss(self):
        # The second E row is 79 px from the found E and 86 px from the missed D: a duplicate, not D's detection.
        refs = [row(1000, 1000, "E", 36, "entry"), row(910, 1060, "D", 36, "mudroom")]
        preds = [row(1002, 1000, "E", 36, "entry"), row(925, 975, "E", 36, "entry")]
        s = score_run(run(preds), case(refs), CFG)
        self.assertEqual((s.spatial_tp, s.precision, s.recall), (1, 0.5, 0.5))

    def test_row_rejected_only_for_its_fields_is_mislocated_like_detection_says(self):
        # With no found opening nearby, the E row is D's detection with wrong fields: the error classes must agree.
        refs = [row(1000, 1000, "D", 36, "mudroom")]
        s = score_run(run([row(1085, 1000, "E", 36, "entry")]), case(refs), CFG)
        self.assertEqual(s.spatial_tp, 1)
        self.assertEqual((s.false_positives[0].reason, s.false_negatives[0].reason), ("mislocated", "mislocated"))

    def test_stray_row_explains_at_most_one_miss(self):
        # One unmarked 36 in row between two missed unmarked 36 in units, 150 px and 170 px away (beyond the gate).
        refs = [row(1000, 1000, None), row(1000, 1320, None)]
        s = score_run(run([row(1000, 1150, None)]), case(refs), CFG)
        self.assertEqual([u.reason for u in s.false_negatives], ["mislocated", "missed"])
        self.assertEqual(s.spatial_tp, 0)

    def test_distant_prediction_with_one_conflicting_attribute_still_matches(self):
        refs = [row(1000, 1000, "D", 36, "mudroom")]
        s = score_run(run([row(1085, 1000, "D", 36, "entry")]), case(refs), CFG)
        self.assertEqual((s.tp, s.strict_tp), (1, 0))
        self.assertEqual(s.matches[0].room, "wrong")

    def test_invented_mark_breaks_strict_correctness(self):
        refs = [row(1000, 1000, None, 27, "office")]
        s = score_run(run([row(1000, 1000, "W1", 27, "office")]), case(refs), CFG)
        self.assertEqual((s.tp, s.strict_tp, s.mark_acc), (1, 0, 0.0))
        self.assertEqual(s.matches[0].mark, "invented")

    def test_invalid_rows_count_as_false_positives(self):
        s = score_run(run(REFS, invalid_rows=2), case(REFS), CFG)
        self.assertEqual((s.tp, s.fp), (5, 2))
        self.assertAlmostEqual(s.precision, 5 / 7)


class ScopeTest(unittest.TestCase):
    def test_door_rows_are_excluded_from_window_scoring(self):
        preds = list(REFS) + [row(2900, 100, "100A", 96, "garage", kind="door")]
        s = score_run(run(preds), case(REFS), CFG)
        self.assertEqual((s.tp, s.fp, s.n_nonwindow), (5, 0, 1))
        self.assertEqual(s.precision, 1.0)

    def test_window_reported_as_door_is_a_miss_explained_by_kind(self):
        refs = [row(1000, 1000)]
        s = score_run(run([row(1004, 1000, kind="door")]), case(refs), CFG)
        self.assertEqual((s.tp, s.fp, s.fn), (0, 0, 1))
        self.assertEqual(s.false_negatives[0].reason, "labeled_non_window")


class CountAndOrderTest(unittest.TestCase):
    def test_count_error_is_signed_prediction_minus_reference(self):
        s = score_run(run(REFS[:2]), case(REFS), CFG)
        self.assertEqual(s.count_error, -3)

    def test_order_level_score_ignores_location(self):
        far = [row(r.x + 700, r.y + 700, r.mark, r.width_in, r.room) for r in REFS]
        s = score_run(run(far), case(REFS), CFG)
        self.assertEqual(s.tp, 0)
        self.assertEqual(s.order_f1, 1.0)

    def test_order_level_score_penalizes_wrong_sizes(self):
        wrong = [row(r.x, r.y, r.mark, (r.width_in or 0) + 12, r.room) for r in REFS]
        s = score_run(run(wrong), case(REFS), CFG)
        self.assertEqual((s.tp, s.order_f1), (5, 0.0))


if __name__ == "__main__":
    unittest.main()


class SharedAnchorSliceTest(unittest.TestCase):
    def test_recall_is_split_between_units_sharing_an_anchor_and_the_rest(self):
        from takeoff_eval.aggregate import shared_anchor_slice
        refs = [row(500, 500, "A"), row(500, 500, "A"), row(1500, 500, "B")]
        preds = [row(505, 500, "A"), row(1500, 505, "B", width=48.0)]  # one A of two; B found, wrong width
        s = score_run(run(preds), case(refs), CFG)
        out = shared_anchor_slice([s], {"example_99": case(refs)})["m"]
        self.assertEqual((out["shared_units"], out["other_units"]), (2, 1))
        self.assertAlmostEqual(out["shared_recall"], 0.5)
        self.assertAlmostEqual(out["shared_strict_recall"], 0.5)
        self.assertAlmostEqual(out["other_recall"], 1.0)
        self.assertAlmostEqual(out["other_strict_recall"], 0.0)
