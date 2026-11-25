import unittest
from math import isclose

from kinematics import A_MM_PER_DEG, Calibration, Segment, forward, inverse, plan_path
from protocol import Session


class KinematicsTests(unittest.TestCase):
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
        self.receive(b"LO,1,120\r\n", 0.02)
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
        self.assertEqual(self.port.outgoing[-1], "ADD,2.000000,3.000000,500")
        self.receive(b"OK,ADD\n", 0.08)
        self.assertEqual(self.port.outgoing[-1], "ADD,3.000000,4.000000,550")
        self.receive(b"OK,ADD\n", 0.09)
        self.assertEqual(self.port.outgoing[-1], "RUN")
        self.receive(b"OK,RUN\nSTATE,RUNNING,1,1,1,4\n", 0.12)
        self.assertTrue(self.session.running)
        self.receive(b"DONE\nSTATE,READY,3,4,3,17\n", 1.35)
        self.assertTrue(self.session.ready(1.36))
        self.assertEqual(self.session.position.angles, (3, 4))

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
        self.receive(b"STATE,READY,1,0,1,0\nOK,ADD\n", 0.08)
        self.assertEqual(self.port.outgoing[-1], "STOP")
        self.assertNotIn("RUN", self.port.outgoing)

    def test_telemetry_timeout(self):
        with self.assertRaisesRegex(OSError, "telemetry"):
            self.session.poll(2.06)


if __name__ == "__main__":
    unittest.main()
