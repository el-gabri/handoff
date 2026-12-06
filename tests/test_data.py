"""Loading and validation: missing or invalid outputs must be visible, not silently dropped."""
import json
import tempfile
import unittest
from pathlib import Path

from takeoff_eval.data import load_cases, load_models, parse_width


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def reference(name="example_01", rows=None):
    return {
        "test_n": 1,
        "input": "Identify every wall-window unit.",
        "floor_plan": f"inputs/{name}/floor_plan.png",
        "floor_plan_size_px": [3000, 4000],
        "supporting_rois": [],
        "project_group": "project_01",
        "rows": rows if rows is not None else [
            {"kind": "window", "mark": "A", "location": [100.0, 200.0], "width_in": 40, "room": "tv room"}],
    }


def entry(case="example_01", run_id=1, rows=None, time=20.0, cost=0.02):
    return {"valid_file_name": case, "run_id": run_id, "rows": rows if rows is not None else [
        {"kind": "window", "mark": "A", "location": [101.0, 199.0], "width_in": 40, "room": "tv room"}],
        "time_to_takeoff_sec": time, "cost_usd": cost}


class DataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write_json(self.root / "refs" / "example_01.json", reference())
        self.cases = load_cases(self.root / "refs")

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, files):
        for name, obj in files.items():
            write_json(self.root / "preds" / name, obj)
        return load_models(self.root / "preds", self.cases, expected_runs=(1, 2))

    def test_reference_file_is_parsed(self):
        c = self.cases["example_01"]
        self.assertEqual((c.plan_size, len(c.rows), c.rows[0].mark, c.rows[0].width_in), ((3000, 4000), 1, "A", 40.0))
        self.assertAlmostEqual(c.diagonal, 5000.0)

    def test_new_model_files_are_discovered_without_code_changes(self):
        models, issues = self.load({
            "alpha.json": {"model_id": "alpha", "takeoff_preds": [entry(run_id=1), entry(run_id=2)]},
            "beta.json": {"model_id": "beta", "takeoff_preds": [entry(run_id=1), entry(run_id=2)]},
        })
        self.assertEqual(sorted(models), ["alpha", "beta"])
        self.assertEqual(issues, [])

    def test_missing_run_is_reported_and_kept_as_an_empty_missing_output(self):
        models, issues = self.load({"m.json": {"model_id": "m", "takeoff_preds": [entry(run_id=1)]}})
        missing = models["m"].runs[("example_01", 2)]
        self.assertEqual((missing.status, missing.rows), ("missing", []))
        self.assertTrue(any("missing" in i.message for i in issues))

    def test_invalid_row_is_counted_and_reported(self):
        bad = {"kind": "window", "mark": "A", "location": ["x", 1], "width_in": 40, "room": "tv room"}
        good = entry()["rows"][0]
        models, issues = self.load({"m.json": {"model_id": "m", "takeoff_preds": [
            entry(run_id=1, rows=[good, bad]), entry(run_id=2)]}})
        r = models["m"].runs[("example_01", 1)]
        self.assertEqual((len(r.rows), r.invalid_rows), (1, 1))
        self.assertTrue(any(i.severity == "error" and "location" in i.message for i in issues))

    def test_unknown_case_and_duplicate_run_are_reported(self):
        models, issues = self.load({"m.json": {"model_id": "m", "takeoff_preds": [
            entry(run_id=1), entry(run_id=2), entry(run_id=2, rows=[]), entry(case="example_77")]}})
        self.assertEqual(len(models["m"].runs[("example_01", 2)].rows), 1, "first entry for a run is kept")
        messages = " | ".join(i.message for i in issues)
        self.assertIn("duplicate", messages)
        self.assertIn("example_77", messages)

    def test_non_string_case_name_is_reported_and_the_rest_of_the_file_is_kept(self):
        models, issues = self.load({"m.json": {"model_id": "m", "takeoff_preds": [
            entry(run_id=1), dict(entry(run_id=1), valid_file_name=["example_01"]), entry(run_id=2)]}})
        self.assertEqual(sorted(models["m"].runs), [("example_01", 1), ("example_01", 2)])
        self.assertEqual([r.status for r in models["m"].runs.values()], ["ok", "ok"])
        self.assertEqual([i.severity for i in issues], ["error"])

    def test_run_outside_the_expected_runs_is_scored_and_reported(self):
        models, issues = self.load({"m.json": {"model_id": "m", "takeoff_preds": [
            entry(run_id=1), entry(run_id=2), entry(run_id=3)]}})
        self.assertEqual(len(models["m"].runs[("example_01", 3)].rows), 1)  # the output exists, so it is scored
        self.assertEqual([(i.severity, i.case, i.run_id) for i in issues], [("warning", "example_01", 3)])

    def test_unparseable_rows_field_makes_the_run_invalid(self):
        models, issues = self.load({"m.json": {"model_id": "m", "takeoff_preds": [
            entry(run_id=1, rows="not a list"), entry(run_id=2)]}})
        self.assertEqual(models["m"].runs[("example_01", 1)].status, "invalid")
        self.assertTrue(issues)

    def test_non_numeric_cost_is_reported_and_left_unknown(self):
        models, issues = self.load({"m.json": {"model_id": "m", "takeoff_preds": [
            entry(run_id=1, cost="cheap"), entry(run_id=2)]}})
        self.assertIsNone(models["m"].runs[("example_01", 1)].cost_usd)
        self.assertTrue(any("cost_usd" in i.message for i in issues))

    def test_unreadable_model_file_is_reported(self):
        (self.root / "preds").mkdir(parents=True, exist_ok=True)
        (self.root / "preds" / "broken.json").write_text("{not json", encoding="utf-8")
        models, issues = load_models(self.root / "preds", self.cases, expected_runs=(1, 2))
        self.assertEqual(models, {})
        self.assertTrue(any("broken.json" in i.source for i in issues))


class WidthParsingTest(unittest.TestCase):
    def test_numbers_and_numeric_strings(self):
        self.assertEqual(parse_width(36), (36.0, False))
        self.assertEqual(parse_width("38.5"), (38.5, False))
        self.assertEqual(parse_width(None), (None, False))

    def test_feet_inch_strings(self):
        self.assertEqual(parse_width("3'-4\""), (40.0, False))
        self.assertEqual(parse_width("2'"), (24.0, False))
        self.assertEqual(parse_width("40\""), (40.0, False))

    def test_garbage_width_is_invalid(self):
        self.assertEqual(parse_width("wide"), (None, True))
        self.assertEqual(parse_width(-5), (None, True))


if __name__ == "__main__":
    unittest.main()
