"""Deployment decision rules on hand-made system summaries."""
import unittest
from collections import Counter
from dataclasses import replace

from takeoff_eval.aggregate import ModelSummary, summarize
from takeoff_eval.decision import (ReviewCosts, Scenario, add_review_economics, breakeven_labor_rates, decision_map,
                                   select)
from takeoff_eval.scoring import score_run
from tests.helpers import CFG, case, row, run


def summary(name, strict_f1, cost, p90, review_minutes, missing=0):
    return ModelSummary(model=name, metrics={"strict_f1": strict_f1}, ci={}, micro={},
                        ops={"cost_mean": cost, "time_p90": p90, "review_minutes": review_minutes,
                             "expected_total_usd": None if cost is None else cost + review_minutes},
                        errors={k: Counter() for k in ("fn", "fp", "mark", "width", "room")}, n_runs=2,
                        n_missing=missing, n_invalid_runs=0, n_invalid_rows=0, n_nonwindow_rows=0, poor_run_rate=0.0)


SYSTEMS = {
    "slow_good": summary("slow_good", 0.97, 0.30, 190, 3.0),
    "mid": summary("mid", 0.80, 0.08, 90, 13.0),
    "fast_cheap": summary("fast_cheap", 0.79, 0.015, 30, 24.0),
}


class DecisionTest(unittest.TestCase):
    def test_constraints_exclude_and_objective_ranks(self):
        result = select(SYSTEMS, Scenario("x", "x", "x", max_p90_latency_s=120))
        self.assertEqual(result["winner"], "mid")
        self.assertIn("slow_good", result["excluded"])

    def test_quality_objective_ranks_by_higher_is_better(self):
        result = select(SYSTEMS, Scenario("q", "q", "q", rank_by="strict_f1"))
        self.assertEqual(result["ranking"], ["slow_good", "mid", "fast_cheap"])

    def test_systems_with_missing_outputs_are_not_eligible(self):
        systems = dict(SYSTEMS, broken=summary("broken", 0.99, 0.01, 10, 1.0, missing=1))
        self.assertIn("broken", select(systems, Scenario("x", "x", "x"))["excluded"])

    def test_breakeven_labor_rate(self):
        rows = {(r["pricier"], r["cheaper"]): r for r in breakeven_labor_rates(SYSTEMS)}
        # 0.22 USD more per plan saves 10 review minutes: worth it above 1.32 USD per hour.
        self.assertAlmostEqual(rows[("slow_good", "mid")]["breakeven_usd_per_hour"], 0.22 / 10 * 60)

    def test_missing_metric_sorts_last_even_when_lower_is_better(self):
        missing_cost = ModelSummary(
            model="unknown_cost", metrics={"strict_f1": 0.9}, ci={}, micro={},
            ops={"cost_mean": 0.05, "time_p90": 50.0, "review_minutes": None, "expected_total_usd": None},
            errors={k: Counter() for k in ("fn", "fp", "mark", "width", "room")}, n_runs=2,
            n_missing=0, n_invalid_runs=0, n_invalid_rows=0, n_nonwindow_rows=0, poor_run_rate=0.0,
        )
        systems = dict(SYSTEMS, unknown_cost=missing_cost)
        res = select(systems, Scenario("c", "c", "c", rank_by="expected_total_usd"))
        self.assertEqual(res["ranking"][-1], "unknown_cost")

    def test_decision_map_lists_the_winner_for_each_latency_cap(self):
        intervals = decision_map(SYSTEMS, "time_p90")
        self.assertEqual([(i["from"], i["winner"]) for i in intervals],
                         [(30, "fast_cheap"), (90, "mid"), (190, "slow_good")])

    def test_breakeven_rates_are_not_stated_against_a_system_with_unknown_api_cost(self):
        # Needs 20 review minutes; its API cost is unknown, so no system can be called "pricier" than it.
        systems = dict(SYSTEMS, unknown_cost=summary("unknown_cost", 0.5, None, 50, 20.0))
        rows = breakeven_labor_rates(systems)
        self.assertEqual([r for r in rows if "unknown_cost" in (r["pricier"], r["cheaper"])], [])


class UnknownApiCostTest(unittest.TestCase):
    """A system whose outputs carry no API cost has an unknown expected cost, not a free API."""

    def setUp(self):
        plan = case([row(500, 500, "A"), row(1500, 500, "B")])
        found = [row(500, 500, "A")]  # both systems miss unit B on every run: 3 review minutes per plan
        scores = [score_run(run(found, model=model, run_id=run_id, time_sec=60.0, cost_usd=cost), plan, CFG)
                  for model, cost in (("priced", 0.08), ("unpriced", None)) for run_id in (1, 2)]
        self.summaries = summarize(scores, [plan.name], replace(CFG, bootstrap_samples=10))
        add_review_economics(self.summaries, scores, [plan.name], ReviewCosts())

    def test_expected_cost_is_unknown_when_no_run_reports_an_api_cost(self):
        self.assertAlmostEqual(self.summaries["priced"].ops["expected_total_usd"], 0.08 + 3.0)  # $60/h = $1/min
        self.assertIsNone(self.summaries["unpriced"].ops["expected_total_usd"])

    def test_unpriced_copy_of_a_system_does_not_win_on_expected_cost(self):
        result = select(self.summaries, Scenario("x", "x", "x", max_p90_latency_s=120))
        self.assertEqual(result["winner"], "priced")


if __name__ == "__main__":
    unittest.main()
