"""Offline regression of the report comparison, including a non-default paper frame."""
import csv
import sys
import tempfile
import unittest
from math import cos, degrees, radians, sin
from pathlib import Path
from unittest.mock import patch

from compare_ik import analytical, dls, joint_bounds, main, TOL_MM
from kinematics import ARM_MM, Calibration, forward
import travel_profile as profiles


class ReportAnalysisTests(unittest.TestCase):
    def test_prismatic_rotary_jacobian_matches_fk_central_differences(self):
        cal = Calibration(-1, -1)
        h = 0.0001
        s, phi = 2.0, -6.0
        def xy(ds, dc):
            return forward(cal.shafts(s + ds, phi + degrees(dc / ARM_MM)), cal)
        for offsets, expected in (((h, 0), (0, 1)), ((0, h), (cos(radians(phi)), sin(radians(phi))))):
            upper = xy(*offsets)
            lower = xy(*(-x for x in offsets))
            for hi, lo, want in zip(upper, lower, expected):
                self.assertAlmostEqual((hi - lo) / (2 * h), want, places=7)

    def test_positive_negative_scales_and_outside_limits(self):
        for cal in (Calibration(1, 1), Calibration(-1, -1, .3, 1.75)):
            bounds = joint_bounds(cal)
            for angles in ((0, 0), (5, -1), (bounds[0][1], bounds[1][0])):
                target = forward(angles, cal)
                for solve in (analytical, dls):
                    result = solve(target, cal, bounds)
                    self.assertEqual(result.status, "ok")
                    self.assertLessEqual(result.error_mm, TOL_MM)
            self.assertNotEqual(dls((60, 0), cal, bounds).status, "ok")
            self.assertEqual(analytical((60, 0), cal, bounds).status, "unreachable")

    def test_validated_profile_changes_workspace_and_offline_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            slot = folder / "travel.json"
            profile = profiles.build_profile("A" * 32, "offline", "BARE", (-10, 12, -20, 18),
                                             zero=(2, 0), paper_sign=(-1, 1))
            profiles.save(profile, slot)
            cal = profiles.calibration(profile)
            bounds = joint_bounds(cal, profile)
            self.assertEqual(bounds[0], (-14, 18))
            self.assertNotEqual(analytical(forward((19, 0), cal), cal, bounds).status, "ok")
            with patch.object(sys, "argv", ["compare_ik", "--travel-profile", str(slot),
                                           "--output", str(folder), "--csv-only"]):
                main()
            with (folder / "comparison.csv").open(encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            grid = [r for r in rows if r["case"].startswith("grid")]
            self.assertEqual(len(grid), 242)
            self.assertTrue(all(r["status"] == "ok" for r in grid))
            self.assertTrue(all(float(r["fk_residual_mm"]) <= TOL_MM for r in grid))
