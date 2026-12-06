"""Viewer deep links: a link names a run and, optionally, the plan point to zoom on."""
import unittest
from pathlib import Path
from unittest import mock

from takeoff_eval.viz import _TEMPLATE, _plan_href, viewer_link


class ViewerLinkTest(unittest.TestCase):
    def test_link_names_the_run(self):
        self.assertEqual(viewer_link("4", "example_01", 1), "viewer.html#model=4&case=example_01&run=1")

    def test_link_can_carry_a_point_to_zoom_on(self):
        self.assertEqual(viewer_link("5", "example_04", 2, x=2116.4, y=1820),
                         "viewer.html#model=5&case=example_04&run=2&x=2116&y=1820")

    def test_viewer_reads_the_zoom_point_from_the_link(self):
        self.assertIn('params.get("x")', _TEMPLATE)
        self.assertIn('params.get("y")', _TEMPLATE)


class PlanImageLinkTest(unittest.TestCase):
    def test_plan_is_linked_relative_to_the_viewer(self):
        root = Path("repo").resolve()
        self.assertEqual(_plan_href(root / "inputs" / "example_01" / "floor_plan.png", root / "results"),
                         "../inputs/example_01/floor_plan.png")

    def test_plan_falls_back_to_a_file_uri_when_no_relative_path_exists(self):
        # On Windows, os.path.relpath raises ValueError when the plan and the output folder are on different drives.
        plan = Path("repo", "inputs", "example_01", "floor_plan.png").resolve()
        with mock.patch("takeoff_eval.viz.os.path.relpath", side_effect=ValueError("path is on mount 'D:'")):
            self.assertEqual(_plan_href(plan, Path("results").resolve()), plan.as_uri())


if __name__ == "__main__":
    unittest.main()
