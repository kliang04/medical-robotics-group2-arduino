"""Offline acceptance tests for the Tk target editor and preview."""
import tkinter as tk
import unittest
from unittest.mock import patch

from kinematics import A_MM_PER_DEG
from plotter import PlotterApp


class PlotterInputTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk requires a display: {error}")
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        with patch.object(PlotterApp, "refresh_ports"), patch.object(self.root, "after"):
            self.app = PlotterApp(self.root)
        self.root.update_idletasks()

    def edit(self, text):
        self.app.points.delete("1.0", "end")
        self.app.points.insert("1.0", text)
        self.root.update()

    def test_reports_axis_value_and_original_line(self):
        for text, axis_value, why in (
            ("0,0\n\n9,0", "X=9", "workspace"),
            ("0,0\n\n4.35780000123,0", "X=4.35780000123", "workspace"),
            ("0,0\n\n0,6", "Y=6", "outside"),
            ("0,0\n\n0,nan", "Y=nan", "finite"),
            ("0,0\n\ninf,0", "X=inf", "finite"),
            ("0,0\n\nno,0", "X='no'", "number"),
        ):
            with self.subTest(text=text):
                self.edit(text)
                self.app.preview_path()
                message = self.app.preview_status.get()
                self.assertIn("Line 3", message)
                self.assertIn(axis_value, message)
                self.assertIn(why, message)

    def test_reports_line_at_end_of_an_invalid_interior_leg(self):
        self.edit("-1.1,4.998\n\n1.1,5.002")
        self.app.preview_path()
        message = self.app.preview_status.get()
        self.assertIn("Line 3", message)
        self.assertIn("X=1.1, Y=5.002", message)
        self.assertIn("travel envelope", message)

    def test_edits_mark_preview_stale_and_invalid_preview_keeps_path(self):
        self.edit("4,0")
        self.app.preview_path()
        first = list(self.app.preview)
        self.assertGreater(len(first), 1)
        self.assertNotIn("out of date", self.app.preview_status.get())
        self.assertIn("B +4.59°", self.app.preview_angles.get())

        self.edit("0,nan")
        self.assertIn("out of date", self.app.preview_status.get())
        self.app.preview_path()
        self.assertIn("out of date", self.app.preview_status.get())
        self.assertIn("Line 1", self.app.preview_status.get())
        self.assertEqual(self.app.preview, first)

        self.edit("0,1")
        self.app.preview_path()
        self.assertNotIn("out of date", self.app.preview_status.get())
        self.app.a_sign.set("-1")
        self.assertIn("out of date", self.app.preview_status.get())
        self.app.preview_path()
        self.app.b_scale.set("1.1")
        self.assertIn("out of date", self.app.preview_status.get())

    def test_square_estimates_interpolation_and_corner_settling(self):
        self.edit("4,0\n4,4\n0,4\n0,0")
        self.app.preview_path()
        message = self.app.preview_status.get()
        self.assertIn("Offline", message)
        self.assertIn("24 segments", message)
        self.assertIn("9.468 s interpolation", message)
        self.assertIn("10.07 s incl. settling", message)
        self.assertEqual(self.app.graph_mode.get(), "plan")
        self.assertEqual(len(self.app.preview), 25)
        self.assertEqual(len(self.app.target_angles), 4)
        for index, target in zip((0, 6, 12, 18, 24), [(0, 0), (4, 0), (4, 4), (0, 4), (0, 0)]):
            for actual, expected in zip(self.app.preview[index], target):
                self.assertAlmostEqual(actual, expected)

    def test_calibration_units_and_large_reciprocal_warning(self):
        self.assertIn("A 0.367 mm/count", self.app.calibration_hint.get())
        self.assertIn("B 0.21 mm/count", self.app.calibration_hint.get())
        self.app.a_scale.set(str(1 / A_MM_PER_DEG))
        self.assertIn("Check A units", self.app.calibration_hint.get())
        self.assertIn("mm/shaft°", self.app.calibration_hint.get())
        self.assertAlmostEqual(self.app.read_calibration(offline=True).mm_per_a_degree,
                               1 / A_MM_PER_DEG)
        self.app.b_scale.set("nan")
        self.assertIn("B scale", self.app.calibration_hint.get())
        with self.assertRaisesRegex(ValueError, "B scale"):
            self.app.read_calibration(offline=True)


if __name__ == "__main__":
    unittest.main()
