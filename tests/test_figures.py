"""Report figures: label merging and a render smoke test. Skipped when Pillow is not installed."""
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from takeoff_eval.config import EvalConfig
from takeoff_eval.pipeline import evaluate
from takeoff_eval.scoring import score_run
from tests.helpers import CFG, case, row, run

HAS_PIL = importlib.util.find_spec("PIL") is not None


@unittest.skipUnless(HAS_PIL, "Pillow not installed (uv sync --extra figures)")
class MergeLabelsTest(unittest.TestCase):
    def test_identical_labels_in_a_chain_collapse_into_one_with_a_count(self):
        from takeoff_eval.figures import merge_labels
        items = [(100, 100, "missed TW1 w83.5", "o"), (130, 100, "missed TW1 w83.5", "o"),
                 (160, 100, "missed TW1 w83.5", "o"), (600, 100, "missed TW1 w83.5", "o"),
                 (110, 100, "missed W5 w83.5", "o")]
        self.assertEqual(merge_labels(items, radius=80), [
            (100, 100, "missed TW1 w83.5 ×3", "o"),
            (600, 100, "missed TW1 w83.5", "o"),
            (110, 100, "missed W5 w83.5", "o"),
        ])

    def test_same_text_in_another_colour_is_not_merged(self):
        from takeoff_eval.figures import merge_labels
        items = [(100, 100, "A", "red"), (105, 100, "A", "blue")]
        self.assertEqual(merge_labels(items, radius=80), items)


@unittest.skipUnless(HAS_PIL, "Pillow not installed (uv sync --extra figures)")
class RenderTest(unittest.TestCase):
    def test_render_writes_a_png_of_the_requested_width(self):
        from PIL import Image
        from takeoff_eval.figures import render
        refs = [row(500, 500, "A"), row(1500, 500, "B"), row(2500, 500, "C", width=48.0)]
        preds = [row(505, 500, "A"), row(2500, 505, "C", width=96.0), row(1500, 2500, "Z")]
        score = score_run(run(preds), case(refs), CFG)
        self.assertEqual((score.strict_tp, score.fp, score.fn), (1, 1, 1))
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plan.png"
            Image.new("RGB", (3000, 4000), "white").save(plan)
            out = render(score, plan, (0, 0, 3000, 3000), Path(tmp) / "fig.png", "title", width=600)
            with Image.open(out) as img:
                self.assertEqual(img.size, (600, 600 + 34 + 30))


@unittest.skipUnless(HAS_PIL, "Pillow not installed (uv sync --extra figures)")
class CuratedFiguresTest(unittest.TestCase):
    """The curated figure list names the four supplied systems; other prediction folders must still run."""

    def setUp(self):
        from PIL import Image
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.refs, self.preds, self.out = root / "refs", root / "preds", root / "out"
        self.refs.mkdir()
        self.preds.mkdir()
        rows = [{"kind": "window", "mark": "A", "location": [500.0, 500.0], "width_in": 36, "room": "den"}]
        (self.refs / "example_01.json").write_text(json.dumps({
            "test_n": 1, "input": "", "floor_plan": "inputs/example_01/floor_plan.png",
            "floor_plan_size_px": [3000, 4000], "supporting_rois": [], "project_group": "p", "rows": rows}))
        plan = root / "inputs" / "example_01" / "floor_plan.png"
        plan.parent.mkdir(parents=True)
        Image.new("RGB", (3000, 4000), "white").save(plan)
        preds = [{"valid_file_name": "example_01", "run_id": r, "rows": rows, "time_to_takeoff_sec": 5.0,
                  "cost_usd": 0.01} for r in (1, 2)]
        (self.preds / "solo.json").write_text(json.dumps({"model_id": "solo", "takeoff_preds": preds}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_figure_of_a_system_that_was_not_evaluated_is_skipped_and_reported(self):
        from takeoff_eval.figures import FigureSpec, render_figures
        ev = evaluate(self.refs, self.preds, EvalConfig(bootstrap_samples=10))
        box = (0, 0, 3000, 3000)
        paths = render_figures(ev, self.out, specs=(FigureSpec("present", "solo", "example_01", 1, box, "t"),
                                                    FigureSpec("absent", "4", "example_01", 1, box, "t")))
        self.assertEqual([p.name for p in paths], ["present.png"])
        self.assertTrue(paths[0].exists())
        self.assertEqual([(i.severity, i.model, i.case, i.run_id) for i in ev.issues],
                         [("warning", "4", "example_01", 1)])

    def test_writing_the_outputs_twice_reports_each_skipped_figure_once(self):
        from takeoff_eval.figures import FIGURE_SPECS
        from takeoff_eval.report import write_outputs
        ev = evaluate(self.refs, self.preds, EvalConfig(bootstrap_samples=10))
        for _ in range(2):
            write_outputs(ev, self.out, figures=True)
        self.assertEqual(len(ev.issues), len(FIGURE_SPECS))

    def test_cli_with_figures_finishes_and_lists_the_skipped_figures_in_issues_csv(self):
        from takeoff_eval.__main__ import main
        from takeoff_eval.figures import FIGURE_SPECS
        with redirect_stdout(io.StringIO()):
            rc = main(["--refs", str(self.refs), "--preds", str(self.preds), "--out", str(self.out),
                       "--bootstrap", "10", "--figures"])
        self.assertEqual(rc, 0)
        issues = (self.out / "issues.csv").read_text(encoding="utf-8")
        for spec in FIGURE_SPECS:  # every curated figure names a system this folder does not have
            self.assertIn(spec.name, issues)
        self.assertIn(f"{len(FIGURE_SPECS)} warnings", (self.out / "summary.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
