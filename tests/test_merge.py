"""What-if: run a system twice on a plan and merge the outputs (run 1 plus the run-2 rows it lacks)."""
import unittest

from takeoff_eval.pipeline import merge_runs
from takeoff_eval.scoring import score_run
from tests.helpers import CFG, case, row, run


class MergeRunsTest(unittest.TestCase):
    def setUp(self):
        self.case = case([row(500, 500, "A"), row(1500, 500, "B"), row(2500, 500, "C")])

    def test_second_run_fills_first_run_misses_without_duplicating_shared_finds(self):
        first = run([row(505, 500, "A")], run_id=1, time_sec=10.0, cost_usd=0.10)
        second = run([row(503, 502, "A"), row(1502, 500, "B")], run_id=2, time_sec=30.0, cost_usd=0.20)
        merged = merge_runs(first, second, self.case, CFG)
        score = score_run(merged, self.case, CFG)
        self.assertEqual((score.strict_tp, score.fp, score.fn), (2, 0, 1))
        self.assertAlmostEqual(merged.cost_usd, 0.30)  # both runs are paid for
        self.assertEqual(merged.time_sec, 30.0)  # run in parallel: the slower run sets the latency

    def test_rows_of_other_kinds_in_the_second_run_are_not_added(self):
        first = run([row(505, 500, "A")])
        second = run([row(1502, 500, "D1", kind="door")], run_id=2)
        self.assertEqual(len(merge_runs(first, second, self.case, CFG).rows), 1)

    def test_a_missing_second_run_leaves_the_first_unchanged(self):
        first = run([row(505, 500, "A")], cost_usd=0.10)
        second = run([], run_id=2, status="missing", time_sec=None, cost_usd=None)
        merged = merge_runs(first, second, self.case, CFG)
        self.assertEqual((len(merged.rows), merged.cost_usd, merged.status), (1, 0.10, "ok"))

    def test_a_missing_first_run_is_replaced_by_the_second(self):
        first = run([], status="missing", time_sec=None, cost_usd=None)
        second = run([row(1502, 500, "B")], run_id=2, cost_usd=0.20)
        merged = merge_runs(first, second, self.case, CFG)
        self.assertEqual((len(merged.rows), merged.status), (1, "ok"))

    def test_merged_cost_is_unknown_when_one_run_reports_no_cost(self):
        # Both runs are paid for, so the known half is not the cost of the pair.
        first = run([row(505, 500, "A")], cost_usd=0.10)
        second = run([row(1502, 500, "B")], run_id=2, cost_usd=None)
        self.assertIsNone(merge_runs(first, second, self.case, CFG).cost_usd)

    def test_merged_latency_is_unknown_when_one_run_reports_no_time(self):
        # The slower run sets the latency, and the run without a time may be the slower one.
        first = run([row(505, 500, "A")], time_sec=10.0)
        second = run([row(1502, 500, "B")], run_id=2, time_sec=None)
        self.assertIsNone(merge_runs(first, second, self.case, CFG).time_sec)

    def test_invalid_rows_from_both_runs_are_preserved(self):
        first = run([row(505, 500, "A")], invalid_rows=1)
        second = run([row(1502, 500, "B")], run_id=2, invalid_rows=2)
        merged = merge_runs(first, second, self.case, CFG)
        self.assertEqual(merged.invalid_rows, 3)


if __name__ == "__main__":
    unittest.main()
