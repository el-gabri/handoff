"""Report figures: label merging and a render smoke test. Skipped when Pillow is not installed."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
