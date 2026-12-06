"""End to end: a perfect, a partial and an empty system on a synthetic two-plan benchmark."""
import json
import tempfile
import unittest
from pathlib import Path

from takeoff_eval.config import EvalConfig
from takeoff_eval.pipeline import evaluate
from takeoff_eval.report import write_outputs


def ref_rows(n, y):
    return [{"kind": "window", "mark": f"M{i}", "location": [200.0 + 300 * i, y], "width_in": 36, "room": "room"}
            for i in range(n)]


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.refs, self.preds, self.out = root / "refs", root / "preds", root / "out"
        self.refs.mkdir()
        self.preds.mkdir()
        refs = {"example_01": ref_rows(4, 500.0), "example_02": ref_rows(6, 900.0)}
        for name, rows in refs.items():
            (self.refs / f"{name}.json").write_text(json.dumps({
                "test_n": 1, "input": "", "floor_plan": f"inputs/{name}/floor_plan.png",
                "floor_plan_size_px": [3000, 4000], "supporting_rois": [], "project_group": name, "rows": rows}))

        def model(name, rows_for, cost):
            preds = [{"valid_file_name": c, "run_id": r, "rows": rows_for(rows), "time_to_takeoff_sec": 10.0 * cost,
                      "cost_usd": cost} for c, rows in refs.items() for r in (1, 2)]
            (self.preds / f"{name}.json").write_text(json.dumps({"model_id": name, "takeoff_preds": preds}))

        model("perfect", lambda rows: rows, 0.30)
        model("half", lambda rows: rows[: len(rows) // 2], 0.05)
        model("empty", lambda rows: [], 0.01)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ranking_follows_quality_and_outputs_are_written(self):
        ev = evaluate(self.refs, self.preds, EvalConfig(bootstrap_samples=200))
        f1 = {m: s.metrics["strict_f1"] for m, s in ev.summaries.items()}
        self.assertEqual(f1["perfect"], 1.0)
        self.assertAlmostEqual(f1["half"], 2 / 3)
        self.assertEqual(f1["empty"], 0.0)
        self.assertEqual(len(ev.scores), 12)

        write_outputs(ev, self.out, figures=False)
        for name in ("summary.md", "leaderboard.csv", "per_run.csv", "per_case.csv", "errors.csv", "config.json",
                     "issues.csv", "viewer.html", "merged_runs.csv"):
            self.assertTrue((self.out / name).exists(), name)
        summary = (self.out / "summary.md").read_text(encoding="utf-8")
        self.assertIn("run twice and the outputs merged", summary)
        self.assertIn("sharing an opening anchor", summary)
        self.assertTrue((self.out / "shared_anchor_slice.csv").exists())
        leaderboard = (self.out / "leaderboard.csv").read_text()
        self.assertIn("perfect", leaderboard)
        self.assertIn("empty", leaderboard)

    def test_score_lookup_returns_none_for_a_run_that_was_not_evaluated(self):
        ev = evaluate(self.refs, self.preds, EvalConfig(bootstrap_samples=10))
        self.assertEqual(ev.score("perfect", "example_01", 1).strict_f1, 1.0)
        self.assertIsNone(ev.score("4", "example_01", 1))    # system not in the predictions folder
        self.assertIsNone(ev.score("perfect", "example_09", 1))  # plan not in the references
        self.assertIsNone(ev.score("perfect", "example_01", 7))  # run the system did not report

    def test_system_without_api_costs_has_unknown_costs_in_the_two_run_merge_table(self):
        from takeoff_eval.pipeline import merged_runs_table

        preds = [{"valid_file_name": c, "run_id": r, "rows": [], "time_to_takeoff_sec": 5.0}
                 for c in ("example_01", "example_02") for r in (1, 2)]  # no cost_usd on any run
        (self.preds / "unpriced.json").write_text(json.dumps({"model_id": "unpriced", "takeoff_preds": preds}))
        ev = evaluate(self.refs, self.preds, EvalConfig(bootstrap_samples=50))
        merged = {r["system"]: r for r in merged_runs_table(ev)}
        self.assertIsNone(merged["unpriced"]["api_usd_per_plan_merged"])
        self.assertIsNone(merged["unpriced"]["expected_usd_per_plan_merged"])
        self.assertAlmostEqual(merged["half"]["api_usd_per_plan_merged"], 0.10)  # two runs at $0.05 each

        write_outputs(ev, self.out, figures=False)  # unknown costs must not break the report
        summary = (self.out / "summary.md").read_text(encoding="utf-8")
        self.assertIn("unpriced", summary)

    def test_system_with_all_missing_runs_generates_report_and_cli_without_crashing(self):
        import io
        from contextlib import redirect_stdout
        from takeoff_eval.__main__ import main

        (self.preds / "absent.json").write_text(json.dumps({"model_id": "absent", "takeoff_preds": []}))
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["--refs", str(self.refs), "--preds", str(self.preds), "--out", str(self.out),
                       "--bootstrap", "100"])
        self.assertEqual(rc, 0)
        summary = (self.out / "summary.md").read_text(encoding="utf-8")
        self.assertIn("absent", summary)
        self.assertIn("4 missing/invalid outputs", summary)
        issues = (self.out / "issues.csv").read_text(encoding="utf-8")
        self.assertIn("missing output", issues)


if __name__ == "__main__":
    unittest.main()
