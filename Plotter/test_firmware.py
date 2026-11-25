"""Run the real PlotterController sketch using a desktop C++ compiler."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from kinematics import Calibration, plan_path


class FirmwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        plotter = Path(__file__).resolve().parent
        source = Path(os.environ.get(
            "PLOTTER_FIRMWARE_SOURCE", plotter / "PlotterController" / "PlotterController.ino"
        )).resolve()
        fixture = plotter / "firmware_test"
        build = tempfile.TemporaryDirectory(prefix="redone-firmware-")
        cls.addClassCleanup(build.cleanup)
        cls.simulator = Path(build.name) / ("simulator.exe" if os.name == "nt" else "simulator")
        subprocess.run([
            os.environ.get("CXX", "g++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
            "-I", str(fixture), f'-DPLOTTER_SKETCH="{source.as_posix()}"',
            str(fixture / "simulator.cpp"), "-o", str(cls.simulator),
        ], check=True)

    def simulate(self, commands):
        script = "\n".join(["SIM WAIT 300", "ZERO", *commands, "SIM REPORT", ""])
        result = subprocess.run(
            [str(self.simulator)], input=script, text=True, capture_output=True, check=True,
        )
        lines = result.stdout.splitlines()
        events = [line for line in lines if not line.startswith("STATE,")]
        self.assertIn("OK,ZERO", events)
        return events

    def path_commands(self, waypoints):
        segments = plan_path((0, 0), waypoints, Calibration(1, 1))
        if os.environ.get("PLOTTER_LEGACY_PROTOCOL") == "1":
            return [
                f"ADD,{s.angles[0]:.6f},{s.angles[1]:.6f},{s.duration_ms}" for s in segments
            ] + ["RUN"]
        return [s.command() for s in segments] + ["RUN,0,0"]

    def test_stationary_encoders_never_complete_out_and_back(self):
        commands = self.path_commands([(4, 0), (0, 0)])
        events = self.simulate([*commands, "SIM WAIT 4500"])
        self.assertIn("OK,RUN", events)
        self.assertNotIn("DONE", events)
        self.assertIn("FAULT,TRACKING", events)
        self.assertEqual(events[-1].split(",")[2::2], ["0", "0"])

    def test_frozen_one_mm_line_cannot_complete_inside_old_deadband(self):
        events = self.simulate([*self.path_commands([(1, 0)]), "SIM WAIT 2500"])
        self.assertIn("OK,RUN", events)
        self.assertIn("FAULT,TRACKING", events)
        self.assertNotIn("DONE", events)

    def test_square_completes_with_quantized_feedback(self):
        commands = self.path_commands([(4, 0), (4, 4), (0, 4), (0, 0)])
        events = self.simulate([*commands, "SIM FOLLOW 11000"])
        self.assertEqual(events.count("OK,ADD"), 24)
        self.assertEqual(events.count("DONE"), 1)
        self.assertFalse(any(line.startswith(("ERR,", "FAULT,")) for line in events))

    def test_turnaround_waits_at_the_user_corner(self):
        events = self.simulate([
            "ADD,0,2,100,0", "ADD,0,2,100,1", "ADD,0,0,100,1", "RUN,0,0",
            "SIM WAIT 500", "SIM REPORT", "SIM COUNTS 0 8", "SIM FOLLOW 415",
        ])
        report = next(event for event in events if event.startswith("SIM,800,"))
        self.assertGreater(int(report.split(",")[4]), 0)
        self.assertEqual(events.count("DONE"), 1)
        self.assertGreater(events.index("DONE"), events.index(report))

    def test_a_encoder_timeout_starts_after_pwm_is_applied(self):
        events = self.simulate([
            "ADD,8,0,1000,1", "RUN,0,0", "SIM WAIT 575", "SIM REPORT",
            "SIM WAIT 5", "SIM REPORT", "SIM WAIT 295", "SIM REPORT",
            "SIM WAIT 5",
        ])
        timing = [line for line in events if line.startswith(("SIM,", "FAULT,"))]
        self.assertEqual(timing, [
            "SIM,875,29,29,0,0", "SIM,880,30,30,0,0", "SIM,1175,45,45,0,0",
            "FAULT,ENCODER", "SIM,1180,0,45,0,0",
        ])

    def test_quantized_paper_endpoint_can_plan_and_run_back_to_origin(self):
        calibration = Calibration(1, 1)
        outward = plan_path((0, 0), [(0, 5)], calibration)
        inward = plan_path((28, 0), [(0, 0)], calibration)
        events = self.simulate([
            *(s.command() for s in outward), "RUN,0,0", "SIM FOLLOW 4000",
            *(s.command() for s in inward), "RUN,14,0", "SIM FOLLOW 4000",
        ])
        self.assertEqual(events.count("OK,RUN"), 2)
        self.assertEqual(events.count("DONE"), 2)
        self.assertFalse(any(line.startswith(("ERR,", "FAULT,")) for line in events))

    def test_last_segment_requires_a_checkpoint(self):
        events = self.simulate(["ADD,0,3,100,0", "RUN,0,0"])
        self.assertIn("ERR,RUN,ARGUMENT_OR_LIMIT", events)
        self.assertNotIn("OK,RUN", events)

    def test_boundary_count_can_return_along_inward_samples(self):
        events = self.simulate([
            "SIM COUNTS 14 0", "ADD,27.8,0,100,0", "ADD,0,0,3500,1",
            "RUN,14,0", "SIM FOLLOW 4000",
        ])
        self.assertIn("OK,RUN", events)
        self.assertIn("DONE", events)

    def test_b_count_within_boundary_settle_band_can_return(self):
        events = self.simulate([
            "ADD,0,5,1000,1", "RUN,0,0", "SIM FOLLOW 1000",
            "SIM COUNTS 0 23", "SIM WAIT 150",
            "ADD,0,5.4,100,0", "ADD,0,0,1500,1", "RUN,0,23", "SIM FOLLOW 1900",
        ])
        self.assertEqual(events.count("OK,RUN"), 2)
        self.assertEqual(events.count("DONE"), 2)

        rejected = self.simulate(["SIM COUNTS 0 24", "ADD,0,0,1500,1", "RUN,0,24"])
        self.assertIn("ERR,RUN,ARGUMENT_OR_LIMIT", rejected)
        self.assertNotIn("OK,RUN", rejected)

    def test_outward_recovery_and_out_of_bounds_corner_are_rejected(self):
        events = self.simulate([
            "SIM COUNTS 13 0", "ADD,28,0,100,1", "ADD,27.8,0,100,0",
            "ADD,0,0,3500,1", "RUN,13,0", "SIM WAIT 100",
        ])
        self.assertIn("ERR,ADD,ARGUMENT_OR_LIMIT", events)
        self.assertIn("ERR,RUN,ARGUMENT_OR_LIMIT", events)
        self.assertNotIn("OK,RUN", events)

    def test_board_rechecks_planned_start_counts(self):
        events = self.simulate([
            "ADD,0,3,1000,1", "SIM COUNTS 0 1", "RUN,0,0", "RUN,0,1",
            "SIM WAIT 1500",
        ])
        self.assertIn("ERR,RUN,START_CHANGED", events)
        self.assertIn("ERR,RUN,NOT_READY", events)
        self.assertNotIn("OK,RUN", events)
        self.assertEqual(events[-1], "SIM,1800,0,0,0,0")

    def test_stop_and_independent_protections_switch_drive_off(self):
        for steps, event in [
            (["SIM WAIT 900", "STOP"], "OK,STOP"),
            (["SIM SILENCE 1000"], "FAULT,LINK_TIMEOUT"),
            (["SIM WAIT 900", "SIM COUNTS 15 0", "SIM WAIT 5"], "FAULT,TRAVEL_LIMIT"),
        ]:
            with self.subTest(event=event):
                events = self.simulate(["ADD,0,3,4000,1", "RUN,0,0", *steps])
                self.assertIn(event, events)
                self.assertNotIn("DONE", events)
                report = events[-1].split(",")
                self.assertGreater(int(report[5]), 0)
                self.assertEqual(report[2::2], ["0", "0"])

    def test_wrong_way_encoder_still_trips(self):
        events = self.simulate([
            "ADD,8,0,1000,1", "RUN,0,0", "SIM WAIT 500",
            "SIM COUNTS -1 0", "SIM WAIT 5",
        ])
        self.assertIn("FAULT,ENCODER", events)
        self.assertEqual(events[-1].split(",")[2::2], ["0", "0"])


if __name__ == "__main__":
    unittest.main()
