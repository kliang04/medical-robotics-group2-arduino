"""V4 lecture coordinates, GUI compatibility and offline solver checks."""
from math import cos, degrees, dist, radians, sin
import unittest

from compare_ik import dls, TOL_MM
from kinematics import forward, inverse, paper_position, plan_path
from plotter import square_points
from travel_profile import build_profile, calibration, v5_default


class LectureFrameTests(unittest.TestCase):
    def setUp(self):
        self.cal = calibration(v5_default())

    def test_paper_and_relative_tip(self):
        c = self.cal
        self.assertEqual(paper_position(7, 0, 50), (90, 7))
        origin = paper_position(0, radians(90 - c.b_start_deg), c.arm_mm)
        for b in (0, 20, -c.b_start_deg, 80, c.shaft_bounds[1][1]):
            angles = (100, b)
            d, phi = c.joints(angles)
            theta = radians(90 - (c.b_start_deg + phi))
            self.assertAlmostEqual(c.theta(phi), theta)
            paper = paper_position(d, theta, c.arm_mm)
            relative = tuple(x - x0 for x, x0 in zip(paper, origin))
            self.assertLess(dist(forward(angles, c), relative), 1e-10)
            self.assertLess(dist(inverse(relative, c), angles), 1e-9)
            result = dls(relative, c, c.shaft_bounds)
            self.assertEqual(result.status, "ok")
            self.assertLessEqual(result.error_mm, TOL_MM)

    def test_physical_jacobian(self):
        c = self.cal
        theta, h = radians(115), 1e-6
        def position(t):
            return forward(c.shafts(10, degrees(c.theta0 - t)), c)
        for hi, lo, derivative in zip(position(theta+h), position(theta-h),
                                      (-c.arm_mm*sin(theta), c.arm_mm*cos(theta))):
            self.assertAlmostEqual((hi-lo)/(2*h), derivative, places=7)

    def test_endpoints_and_command(self):
        c = self.cal
        width = -2 * c.x_offset
        self.assertEqual(inverse((0, 0), c), (0, 0))
        self.assertEqual(inverse((width, 0), c), (0, c.shaft_bounds[1][1]))
        with self.assertRaises(ValueError):
            inverse((width + 1e-6, 0), c)
        plan = plan_path((0, 0), square_points(40, c), c, approach=True)
        self.assertEqual(len(plan), 117)
        self.assertEqual(plan[0].command(), "ADD,7.872422,0.000000,985,0")

    def test_wide_sweep_preserves_segment_count(self):
        c = calibration(build_profile("B"*32, "V5", "PEN", (0, 273, 0, 700),
                                      minimum_origin=True))
        plan = plan_path((0, 0), square_points(30, c), c, approach=True)
        self.assertEqual(len(plan), 113)
