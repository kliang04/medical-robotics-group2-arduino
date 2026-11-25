import unittest
from math import isclose

from kinematics import A_MM_PER_DEG, Calibration, Segment, angles_from_counts, forward, inverse, plan_path
from protocol import Session


class KinematicsTests(unittest.TestCase):
    def test_b_boundary_accepts_outermost_encoder_count_in_settle_band(self):
        calibration = Calibration(1, 1)
        for sign in (-1, 1):
            with self.subTest(sign=sign):
                allowed = angles_from_counts((0, sign * 23))
                returned = plan_path(allowed, [(0, 0)], calibration)
                self.assertEqual(returned[-1].angles, (0, 0))
                rejected = angles_from_counts((0, sign * 24))
                with self.assertRaises(ValueError):
                    plan_path(rejected, [(0, 0)], calibration)

    def test_nominal_geometry_and_signs(self):
        for a in (-1, 1):
            for b in (-1, 1):
                with self.subTest(a=a, b=b):
                    calibration = Calibration(a, b)
                    angles = a / A_MM_PER_DEG, b * 5.0
                    x, y = forward(angles, calibration)
                    self.assertAlmostEqual(x, 4.357787137)
                    self.assertAlmostEqual(y, 1.190265095)
                    self.assertTrue(all(isclose(q, r) for q, r in zip(angles, inverse((x, y), calibration))))

    def test_trajectory_checks_between_endpoints(self):
        calibration = Calibration(1, 1)
        left = calibration.shafts(5, -5)
        right = forward(calibration.shafts(5, 5), calibration)
        inverse(right, calibration)
        with self.assertRaises(ValueError):
            plan_path(left, [right], calibration)

    def test_target_series_and_bounds(self):
        calibration = Calibration(1, -1)
        segments = plan_path((0.0, 0.0), [(2, 1), (2, 2)], calibration)
        paper = [forward(s.angles, calibration) for s in segments]
        self.assertTrue(any(isclose(x, 2) and isclose(y, 1) for x, y in paper))
        self.assertAlmostEqual(paper[-1][0], 2)
        self.assertAlmostEqual(paper[-1][1], 2)
        self.assertTrue(all(100 <= s.duration_ms <= 10_000 for s in segments))
        with self.assertRaises(ValueError):
            plan_path((0.0, 0.0), [(9, 1)], calibration)
        with self.assertRaises(ValueError):
            inverse((0, float("nan")), calibration)

    def test_trajectory_checks_sloped_interior_maximum(self):
        calibration = Calibration(1, 1)
        # Both endpoints are reachable but the true maximum lies between
        # samples, slightly on the positive-X side of zero.
        left = inverse((-1.1, 4.998), calibration)
        right = (1.1, 5.002)
        inverse(right, calibration)
        with self.assertRaises(ValueError):
            plan_path(left, [right], calibration)

    def test_encoder_scales_at_paper_zero_and_single_axis_poses(self):
        calibration = Calibration(1, 1)
        self.assertEqual(forward(angles_from_counts((0, 0)), calibration), (0.0, 0.0))
        self.assertEqual(angles_from_counts((180, 1494)), (360.0, 360.0))
        a_point = forward(angles_from_counts((1, 0)), calibration)
        self.assertAlmostEqual(a_point[0], 0.0)
        self.assertAlmostEqual(a_point[1], 0.366519143)
        b_point = forward(angles_from_counts((0, 1)), calibration)
        self.assertAlmostEqual(b_point[0], 0.210280013)
        self.assertAlmostEqual(b_point[1], 0.000442179)

    def test_measured_boundary_can_return_to_origin(self):
        for a_sign in (-1, 1):
            with self.subTest(a_sign=a_sign):
                calibration = Calibration(a_sign, 1)
                target = inverse((0, 5), calibration)
                self.assertAlmostEqual(a_sign * target[0], 27.283704530)
                start = angles_from_counts((14 * a_sign, 0))
                segments = plan_path(start, [(0, 0)], calibration)
                self.assertTrue(segments[-1].endpoint)
                self.assertEqual(segments[-1].angles, (0.0, 0.0))
                self.assertTrue(all(abs(segment.angles[0]) < abs(start[0]) for segment in segments))
                with self.assertRaises(ValueError):
                    plan_path(start, [(0, 5.2)], calibration)
                with self.assertRaises(ValueError):
                    plan_path(angles_from_counts((15 * a_sign, 0)), [(0, 0)], calibration)

    def test_measured_boundary_allows_inward_intermediate_segments(self):
        calibration = Calibration(1, 1)
        start = angles_from_counts((14, 0))
        segments = plan_path(start, [(4, 5)], calibration)
        self.assertGreater(segments[0].angles[0], 27.29)
        self.assertFalse(segments[0].endpoint)
        self.assertLess(segments[-1].angles[0], 27.29)
        self.assertTrue(segments[-1].endpoint)

    def test_measured_boundary_rejects_outward_excursion_between_points(self):
        calibration = Calibration(1, 1)
        start = angles_from_counts((14, 21))
        self.assertTrue(plan_path(start, [(0, 0)], calibration))
        with self.assertRaisesRegex(ValueError, "move inward"):
            plan_path(start, [(0, 5)], calibration)

    def test_square_preview_marks_corners_and_closes(self):
        calibration = Calibration(1, 1)
        corners = [(4, 0), (4, 4), (0, 4), (0, 0)]
        segments = plan_path((0, 0), corners, calibration)
        self.assertEqual(len(segments), 24)
        self.assertEqual(sum(segment.duration_ms for segment in segments), 9468)
        self.assertEqual([i for i, segment in enumerate(segments) if segment.endpoint], [5, 11, 17, 23])
        for segment, corner in zip((segment for segment in segments if segment.endpoint), corners):
            for actual, expected in zip(forward(segment.angles, calibration), corner):
                self.assertAlmostEqual(actual, expected)


class FakeSerial:
    def __init__(self):
        self.incoming = bytearray()
        self.outgoing = []

    @property
    def in_waiting(self):
        return len(self.incoming)

    def read(self, size):
        result = self.incoming[:size]
        del self.incoming[:size]
        return result

    def write(self, message):
        self.outgoing.append(message.decode().strip())
        return len(message)


class SerialTests(unittest.TestCase):
    def setUp(self):
        self.port = FakeSerial()
        self.session = Session(self.port, 0)
        self.session.poll(0)
        self.assertEqual(self.port.outgoing[-1], "HELLO")
        self.receive(b"HEL", 0.01)
        self.receive(b"LO,2,120\r\n", 0.02)
        self.assertIn("STOP", self.port.outgoing)
        self.receive(b"OK,STOP\nSTATE,UNHOMED,0,0,0,0\n", 0.03)
        self.assertFalse(self.session.ready(0.04))
        self.session.zero(0.04)
        self.receive(b"OK,ZERO\nSTATE,READY,0,0,0,0\n", 0.05)
        self.assertTrue(self.session.ready(0.06))

    def receive(self, data, now):
        self.port.incoming.extend(data)
        self.session.poll(now)

    def test_queue_waits_for_ack_and_reports_done(self):
        self.session.run([Segment((2, 3), 500), Segment((3, 4), 550)], 0.06)
        self.assertEqual(self.port.outgoing[-1], "CLEAR")
        self.receive(b"OK,CLEAR\n", 0.07)
        self.assertEqual(self.port.outgoing[-1], "ADD,2.000000,3.000000,500,1")
        self.receive(b"OK,ADD\n", 0.08)
        self.assertEqual(self.port.outgoing[-1], "ADD,3.000000,4.000000,550,1")
        self.receive(b"OK,ADD\n", 0.09)
        self.assertEqual(self.port.outgoing[-1], "RUN,0,0")
        self.receive(b"OK,RUN\nSTATE,RUNNING,1,1,1,4\n", 0.12)
        self.assertTrue(self.session.running)
        self.receive(b"DONE\nSTATE,READY,3,4,3,17\n", 1.35)
        self.assertTrue(self.session.ready(1.36))
        self.assertEqual(self.session.position.angles, (3, 4))
        self.assertEqual(self.session.message, "Trajectory complete.")

    def test_stop_interrupts_partial_upload_and_fault_invalidates_zero(self):
        self.session.run([Segment((1, 1), 500)], 0.06)
        self.receive(b"OK,CLEAR\n", 0.07)
        self.session.stop(0.08)
        self.receive(b"OK,ADD\nOK,STOP\nSTATE,UNHOMED,0,0,0,0\n", 0.09)
        self.assertNotIn("RUN", self.port.outgoing)
        self.receive(b"FAULT,ENCODER\n", 0.10)
        self.assertFalse(self.session.referenced)
        self.assertIn("ENCODER", self.session.message)

    def test_start_drift_blocks_run(self):
        self.session.run([Segment((1, 1), 500)], 0.06)
        self.receive(b"OK,CLEAR\n", 0.07)
        self.receive(b"STATE,READY,0,0.241,0,1\nOK,ADD\n", 0.08)
        self.assertEqual(self.port.outgoing[-1], "STOP")
        self.assertFalse(any(line.startswith("RUN,") for line in self.port.outgoing))

    def upload_one_segment(self):
        self.session.run([Segment((2, 3), 500)], 0.06)
        self.receive(b"OK,CLEAR\n", 0.07)
        self.receive(b"OK,ADD\n", 0.08)

    def test_run_sends_reference_relative_signed_counts(self):
        self.receive(b"STATE,READY,-2,0.241,-1,1\n", 0.055)
        self.upload_one_segment()
        self.assertEqual(self.port.outgoing[-1], "RUN,-1,1")

    def test_board_rejects_start_change_hidden_by_stale_telemetry(self):
        self.upload_one_segment()
        self.assertEqual(self.port.outgoing[-1], "RUN,0,0")
        self.receive(b"ERR,RUN,START_CHANGED\nSTATE,UNHOMED,0,0.241,0,1\n", 0.09)
        self.assertFalse(self.session.ready(0.10))
        self.assertFalse(self.session.referenced)
        self.assertFalse(self.session.running)
        self.assertEqual(self.session.pending, "")
        self.assertIn("Start position changed", self.session.message)

    def test_ready_recovers_missing_done_with_unconfirmed_result(self):
        self.upload_one_segment()
        self.receive(b"OK,RUN\nSTATE,RUNNING,0,0.241,0,1\n", 0.10)
        self.assertTrue(self.session.running)
        self.receive(b"STATE,READY,2,2.892,1,12\n", 0.70)
        self.receive(b"STATE,READY,2,2.892,1,12\n", 0.75)
        self.assertTrue(self.session.ready(0.76))
        self.assertFalse(self.session.running)
        self.assertIn("unconfirmed", self.session.message)
        self.assertIn("PING", self.port.outgoing)

    def test_fault_state_recovers_missing_reason_and_requires_new_zero(self):
        self.upload_one_segment()
        self.receive(b"OK,RUN\nSTATE,RUNNING,0,0.241,0,1\n", 0.10)
        self.receive(b"STATE,FAULT,0,0.241,0,1\n", 0.30)
        self.receive(b"STATE,FAULT,0,0.241,0,1\n", 0.35)
        self.assertFalse(self.session.running)
        self.assertFalse(self.session.referenced)
        self.assertFalse(self.session.ready(0.36))
        self.assertIn("reason unavailable", self.session.message)
        self.session.zero(0.36)
        self.receive(b"STATE,FAULT,0,0.241,0,1\nOK,ZERO\nSTATE,READY,0,0,0,0\n", 0.37)
        self.assertTrue(self.session.ready(0.38))

    def test_running_recovers_missing_run_ack_after_buffered_ready(self):
        self.upload_one_segment()
        self.assertEqual(self.session.pending, "RUN")
        self.receive(b"STATE,READY,0,0,0,0\nSTATE,RUNNING,0,0.241,0,1\n", 2.09)
        self.assertTrue(self.session.running)
        self.assertEqual(self.session.pending, "")
        self.receive(b"DONE\nSTATE,READY,2,2.892,1,12\n", 2.10)
        self.assertTrue(self.session.ready(2.11))
        self.assertEqual(self.session.message, "Trajectory complete.")

    def test_ready_without_any_run_response_remains_unconfirmed(self):
        self.upload_one_segment()
        self.receive(b"STATE,READY,0,0,0,0\n", 0.12)
        self.assertEqual(self.session.pending, "RUN")
        self.receive(b"STATE,READY,0,0,0,0\n", 2.09)
        self.assertTrue(self.session.ready(2.10))
        self.assertIn("unconfirmed", self.session.message)

    def test_telemetry_timeout(self):
        with self.assertRaisesRegex(OSError, "telemetry"):
            self.session.poll(2.06)


if __name__ == "__main__":
    unittest.main()
