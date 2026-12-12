"""Compile the production sketch against the desktop Arduino shim."""
import math
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class FirmwareHarness(unittest.TestCase):
    B = "0123456789ABCDEF0123456789ABCDEF"
    ID = "00000000000000AB"

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parent
        sketch = root / "PlotterController" / "PlotterController.ino"
        if not sketch.exists():
            sketch = root.parent / "Arduino" / "PlotterController" / "PlotterController.ino"
        source = Path(os.environ.get("PLOTTER_FIRMWARE_SOURCE", sketch))
        build = tempfile.TemporaryDirectory(prefix="keats-firmware-")
        cls.addClassCleanup(build.cleanup)
        cls.simulator = Path(build.name) / "simulator.exe"
        fixture = root / "firmware_test"
        compiler = Path(os.environ.get("CXX", "g++"))
        cls.env = os.environ.copy()
        if compiler.is_absolute():
            cls.env["PATH"] = str(compiler.parent) + os.pathsep + cls.env["PATH"]
        subprocess.run([
            str(compiler), "-std=c++17", "-Wall", "-Wextra", "-Werror",
            "-I", str(fixture), "-I", str(source.resolve().parent),
            f'-DPLOTTER_SKETCH="{source.resolve().as_posix()}"',
            str(fixture / "simulator.cpp"), "-o", str(cls.simulator),
        ], check=True, env=cls.env)

    def boot(self, commands, args=(), report="SIM REPORT"):
        result = subprocess.run([str(self.simulator), *args],
                                input="\n".join([*commands, report, ""]),
                                text=True, capture_output=True, check=True, env=self.env)
        return result.stdout.splitlines()

    def op(self, q, op, *fields, gen=1):
        return ",".join(map(str, (op, self.B, gen, q, *fields)))

    def ping(self, heartbeat, sample, gen=1):
        return f"PING,{self.B},{gen},{heartbeat},{sample}"

    def cfg(self, q=1, epoch=0, anchor=(0, 0), how="REUSE", identifier=None,
            bounds=(-20, 20, -24, 24), zero=(0, 0), guards=(3, 3, 12, 12),
            hard=("-", "-"), signs=(1, 1), tool="PEN", gen=1):
        return self.op(q, "CFG", epoch, how, identifier or self.ID, *anchor,
                       tool, *signs, 183260, 1000000, *hard, *bounds, *zero, *guards, gen=gen)

    def ready(self, *args, **kwargs):
        return ["STOP", self.cfg(*args, **kwargs)]

    def path(self, segments, e=0, q=2):
        job = q
        return [self.op(q, "CLEAR", e, self.ID, len(segments)),
                *(self.op(q+i+1, "ADD", job, i, *waypoint)
                  for i, waypoint in enumerate(segments)),
                self.op(q+len(segments)+1, "RUN", job, len(segments), e, self.ID)]


class PIDTests(FirmwareHarness):
    def pid(self, rows, p_only=0):
        commands = [f"SIM PID {axis} {r} {y} {dt} {p_only} {integral}"
                    for axis, r, y, dt, integral in rows]
        return [(int(pwm), float(i), float(v))
                for _, _, pwm, i, v in (line.split(",") for line in self.boot(commands)
                                         if line.startswith("PID,"))]

    def test_measurement_derivative_and_no_setpoint_kick(self):
        p = self.pid([(0, 3, 0, .005, 100), (0, 6, 0, .007, 100),
                      (0, 6, 2, .004, 100)])
        self.assertEqual(p[0], (70, 0, 0))
        self.assertEqual(p[1], (70, .0084, 0))
        self.assertAlmostEqual(p[2][2], 2/.044, places=3)
        self.assertAlmostEqual(p[2][1], .0084 + .20*4*.004, places=6)

    def test_saturation_freeze_and_reverse_integration(self):
        p = self.pid([(0, 30, 0, .005, 8), (0, 30, 0, .007, 100),
                      (0, -2, 0, .005, 100), (0, -30, 0, .007, 100)])
        self.assertEqual(p[0], (80, 8, 0))
        self.assertEqual(p[1], (80, 8, 0))
        self.assertAlmostEqual(p[2][1], 7.998, places=5)
        self.assertEqual(p[3], (-80, p[2][1], 0))

    def test_weak_correction_and_deadband(self):
        p = self.pid([(1, 2, 0, .005, -10), (1, .4, .24, .007, 100),
                      (0, 2, 0, .005, -16), (0, -12, 0, .005, 100)])
        self.assertEqual(p[0][0], 40)
        self.assertEqual(p[1][:2], (0, 0))
        self.assertGreater(p[1][2], 0)
        self.assertEqual(p[2][0], 0)
        self.assertEqual(p[3][0], -80)

    def test_integrator_limit(self):
        p = self.pid([(1, 1, 0, .005, 9.999), (1, 1, 0, .007, 100)])
        self.assertEqual(p[1], (40, 10, 0))

    def test_closed_loop_quantized_load_both_polarities(self):
        runs = []
        for p_only in (0, 1):
            rows = [r.split(",")[1:] for r in self.boot([f"SIM PID_MODEL {p_only}"])
                    if r.startswith("MODEL,")]
            self.assertEqual(len(rows), 900)
            commands = [[], []]
            for ax, tick, r, y, pwm, integral, velocity in rows:
                axis = int(ax)
                low, high, band, limit = ((70, 80, 1.0, 16), (40, 50, .6, 10))[axis]
                drive = int(pwm)
                error = float(r)-float(y)
                self.assertTrue(not drive or low <= abs(drive) <= high)
                self.assertTrue(not drive or drive*error > 0)
                if abs(error) <= band-.0001:
                    self.assertEqual(drive, 0)
                    self.assertEqual(float(integral), 0)
                self.assertLessEqual(abs(float(integral)), 0 if p_only else limit)
                self.assertTrue(math.isfinite(float(velocity)))
                commands[axis].append(drive)
            for command in commands:
                self.assertLess(min(command), 0)
                self.assertGreater(max(command), 0)
            runs.append(commands)
        self.assertNotEqual(runs[0], runs[1])

    def test_quantized_jitter_and_p_only_against_reference(self):
        rows = []
        params = [(6.5, .20, .010, 16, 70, 80, 1, 180),
                  (7, .25, .020, 10, 40, 50, .6, 1494)]
        for axis in (0, 1):
            cpr = params[axis][-1]
            # Replay samples from two distinct, quantized feedback loads.
            position = 0.0
            velocity = 0.0
            for tick in range(420):
                dt = (.004, .005, .007)[tick % 3]
                target = (4 if tick < 120 else -3 if tick < 320 else 0) * (1 if axis else 2)
                force = max(-80, min(80, (target-position)*60))
                acceleration = (force-math.copysign(min(abs(force), 20), force)
                                - velocity*10) / (1+axis)
                velocity += acceleration*dt
                position += velocity*dt
                rows.append((axis, target, round(position*cpr/360)*360/cpr, dt, 100))
        traces = []
        for p_only in (0, 1):
            actual = self.pid(rows, p_only)
            self.assertEqual(len(actual), len(rows))
            states = [(None, 0, 0), (None, 0, 0)]
            for (axis, r, y, dt, _), (pwm, actual_i, actual_v) in zip(rows, actual):
                kp, ki, kd, limit, minimum, maximum, band, _ = params[axis]
                if p_only:
                    ki = kd = 0
                old_y, speed, integral = states[axis]
                error = r-y
                if old_y is not None:
                    speed = (.040*speed+y-old_y)/(.040+dt)
                if abs(error) <= band:
                    integral, expected = 0, 0
                else:
                    base = kp*error - kd*speed
                    trial = min(limit, max(-limit, integral+ki*error*dt))
                    if (base+trial)*math.copysign(1, error) <= maximum and old_y is not None:
                        integral = trial
                    value = base+integral
                    expected = (int(math.copysign(min(maximum, max(minimum, abs(value))), error))
                                if value*error > 0 else 0)
                states[axis] = (y, speed, integral)
                self.assertAlmostEqual(actual_i, integral, delta=.0001)
                self.assertAlmostEqual(actual_v, speed, delta=.0006)
                self.assertEqual(pwm, expected)
            traces.append(actual)
        self.assertTrue(any(a[1] != b[1] for a, b in zip(*traces)))


class FirmwareTests(FirmwareHarness):
    def test_synchronous_signed_pwm_and_six_outputs_stop(self):
        rows = self.boot([*self.ready(), *self.path([(10000, -2400, 10, 1)]),
                          "SIM WAIT 50", "SIM REPORT", "STOP", "SIM WAIT 50"])
        running = next(row.split(",") for row in rows if ",RUN," in row and row.startswith("STATE,"))
        self.assertEqual(running[9:11], ["10000", "-2400"])
        self.assertEqual(running[13:15], ["70", "-40"])
        self.assertIn("PINS,0,1,70,1,0,40", rows)
        self.assertIn(f"OK,STOP,{self.B},2,IDLE,4294967276,3,20,3,4294967272,12,24,12", rows)
        self.assertIn("PINS,0,0,0,0,0,0", rows)

    def test_stop_clears_both_pid_histories(self):
        rows = self.boot([*self.ready(), *self.path([(8000,-1200,10,1)]),
                          "SIM WAIT 50","SIM HISTORY","STOP","SIM HISTORY"])
        before, after = [r.split(",") for r in rows if r.startswith("HISTORY,")]
        self.assertEqual((before[1],before[4]), ("1","1"))
        self.assertGreater(float(before[2]), 0)
        self.assertLess(float(before[5]), 0)
        self.assertEqual(after[1:], ["0"]*6)

    def test_terminal_sample_matches_done(self):
        rows = self.boot([*self.ready(), *self.path([(4000, 1200, 80, 1)]), "SIM FOLLOW 350"])
        done = next(row.split(",") for row in rows if row.startswith("DONE,"))
        sample = next(row.split(",") for row in rows if row.startswith("STATE,")
                      and row.split(",")[3:5] == done[5:7])
        self.assertEqual(sample[9:11], ["4000", "1200"])
        self.assertEqual(sample[13:18], ["0", "0", "2", "4", "0"])
        self.assertEqual(len(sample), 21)

    def test_no_feedback_releases_both_axes(self):
        rows = self.boot([*self.ready(), *self.path([(10000, 2400, 10, 1)]), "SIM WAIT 350"])
        self.assertIn(f"FAULT,{self.B},1,4,NO_FEEDBACK", rows)
        self.assertIn("PINS,0,0,0,0,0,0", rows)

    def test_control_time_and_micros_wrap(self):
        rows = self.boot(["SIM CLOCK 4294964000", *self.ready(),
                          *self.path([(10000, 2400, 10, 1)]), "SIM TICK 5000",
                          "SIM TICK 25000", "SIM TICK 25001"])
        self.assertIn(f"FAULT,{self.B},1,4,CONTROL_TIME", rows)
        self.assertIn("PINS,0,0,0,0,0,0", rows)

    def test_invalid_upload_drops_queue(self):
        rows = self.boot([*self.ready(), *self.path([(4000, 0, 100, 1)])[:1],
                          self.op(3, "ADD", 2, 0, 4000, 0, 100, 0),
                          self.op(4, "RUN", 2, 1, 0, self.ID)])
        self.assertIn(f"ERR,{self.B},1,3,ADD,ARG", rows)
        self.assertIn(f"ERR,{self.B},1,4,RUN,QUEUE", rows)
        self.assertIn("WRITES,0,0", rows)

    def test_rounded_target_must_fit_guard(self):
        rows = self.boot([*self.ready(), *self.path([(34001, 0, 100, 1)])[:2]])
        self.assertIn(f"ERR,{self.B},1,3,ADD,LIMIT", rows)

    def test_moving_and_returning_invalidates_upload(self):
        rows = self.boot([*self.ready(), *self.path([(4000, 0, 100, 1)])[:2],
                          "SIM EDGE 0 +-", self.op(4, "RUN", 2, 1, 2, self.ID)])
        self.assertIn(f"ERR,{self.B},1,4,RUN,QUEUE", rows)
        self.assertIn("WRITES,0,0", rows)
