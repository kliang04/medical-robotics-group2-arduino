"""Discover the demo's bundled simulator and GUI tests from the Python directory."""
from pathlib import Path
import sys
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import patch

from math import dist, floor
import canvas_v5
from protocol import Session
import travel_profile as profiles
from kinematics import Calibration, forward, inverse, plan_path
from plotter import PlotterApp, live_units, square_points
from run_log import unwrap


class FrameNoiseTests(unittest.TestCase):
    noise = (b"\xff\n", b"STATE,12\n", b"OK,JOG,\n", b"x"*257 + b"\n")

    def connect(self, version="KEATS2V5MIN"):
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "Tests"), *sys.path]):
            from test_s2_protocol import BOOT, UID, Port, state
        self.port = Port()
        self.session = Session(self.port, 0)
        self.session.poll(0)
        self.port.rx.extend((f"HELLO,5,120,{version},{UID},{BOOT}\n{state(0, 40)}\n"
                             f"OK,STOP,{BOOT},1,IDLE\n{state()}\n").encode())
        self.session.poll(.01)
        self.assertEqual(self.port.tx, [b"HELLO\n", b"STOP\n"])
        self.port.tx.clear()

    def test_v5_noise_recovery(self):
        self.connect()
        from test_s2_protocol import ID, state
        for count in range(1, 5):
            self.port.rx.extend(b"".join(self.noise[:count]))
            self.session.poll(.1)
            self.assertEqual(self.session._bad_frames, count)
            line = state(n=41+count, mode="READY", revision=ID)
            self.port.rx.extend((line + "\n").encode())
            self.session.poll(.1)
            self.assertEqual(self.session._bad_frames, 0)
            self.assertEqual(self.session.last_state.n, 41+count)
            self.assertEqual(self.session.last_state.mode, "READY")
            self.assertFalse(self.session.link_terminated)
            self.assertEqual(self.port.tx, [])

    def test_v5_fifth_bad_line_stops(self):
        self.connect()
        self.port.rx.extend(b"".join(self.noise))
        self.session.poll(.1)
        self.assertEqual(self.port.tx, [])
        self.port.rx.extend(b"?\n")
        self.session.poll(.2)
        self.assertEqual(self.session._bad_frames, 5)
        self.assertEqual(self.port.tx, [b"STOP\n"])
        self.assertEqual(self.session._stop_reason, "invalid KEATS2 frame")

    def test_r4_first_bad_line_stops(self):
        self.connect("KEATS2")
        self.port.rx.extend(b"\xff\n")
        self.session.poll(.1)
        self.assertEqual(self.port.tx, [b"STOP\n"])
        self.assertEqual(self.session._stop_reason, "invalid KEATS2 frame")


class DisplayTests(unittest.TestCase):
    def test_live_units(self):
        for span in (581, 426, 700):
            doc = profiles.build_profile("B"*32, "V5", "PEN", (0,273,0,span), minimum_origin=True)
            model = profiles.calibration(doc)
            for b in (0, span//2, span):
                result = live_units((0, 0), model, {}, None, (273, b))
                self.assertIn("100.06 mm", result)
                self.assertIn(f"{(b-span/2)*360/1494:+.2f}°", result)
        marks = {"AMIN": (2**32-1, 0), "BMIN": (0, 2**32-290), "BMAX": (0, 291)}
        self.assertIn("0.73 mm", live_units((1, 0), model, marks, None))
        self.assertIn("-0.12°", live_units((1, 0), model, marks, None))
        self.assertIn("+0.24°", live_units((1, 0), model, marks, 2**32-1))
        self.assertEqual(live_units((1, 0), model, {}, None).count("—"), 2)
        with self.assertRaises(ValueError):
            live_units((0, 2**31), model, {}, 0)

    @patch("plotter.list_ports.comports", return_value=[])
    def test_manual_centre_is_local_and_expires(self, ports):
        root = tk.Tk()
        root.withdraw()
        app = PlotterApp(root, clock=lambda: 1)
        self.addCleanup(app.close)
        self.addCleanup(setattr, app, "session", None)
        self.addCleanup(setattr, app, "wizard", None)
        state = SimpleNamespace(id=0, raw=(0, 2**32-1), rA=0, rB=2**32-1, now=1)
        app.session = SimpleNamespace(last_state=state, v5=True, link_terminated=False)
        app.wizard = SimpleNamespace(profile=None, original=profiles.v5_default(), marks={},
                                     connected=True, outside=lambda: (), teaching=True,
                                     fresh=lambda now: now-state.now < .350)
        app.centre_button.invoke()
        self.assertIn("+0.00°", app.units.get())
        state.raw = (0, 1)
        state.rB = 1
        app.show_position()
        self.assertIn("+0.48°", app.units.get())
        self.assertEqual(app.wizard.marks, {})
        state.now = .6
        app.show_position()
        app.centre_button.invoke()
        self.assertIsNone(app.b_centre)
        self.assertEqual(app.units.get(), "")

    @patch("plotter.list_ports.comports", return_value=[])
    def test_v5_position_and_layout(self, ports):
        root = tk.Tk()
        root.withdraw()
        root.attributes("-alpha", 0)
        app = PlotterApp(root)
        self.addCleanup(app.close)
        root.deiconify()
        root.update()
        buttons = (*app.jog_buttons.values(), app.reference_button, app.home_button,
                   app.square_button, app.run_button, app.undo_button, app.clear_points_button)
        before = [b.winfo_rooty() for b in buttons]
        self.assertTrue(all(b.winfo_ismapped() for b in buttons))
        for widget in app.undo_button.master.winfo_children():
            if widget.winfo_ismapped():
                self.assertNotIn("Blue: planned", widget.cget("text"))

        raw = (4294966938, 1)
        state = SimpleNamespace(id=1, raw=raw, rA=raw[0], rB=raw[1], now=app.clock())
        app.session = SimpleNamespace(last_state=state, v5=True, link_terminated=False)
        app.wizard = SimpleNamespace(profile=dict(profiles.v5_default(), revision=1),
                                     anchor=(4294966936, 4294967295), connected=True,
                                     outside=lambda: (), teaching=False)
        app.show_position()
        app.session = app.wizard = None
        root.update()
        self.assertIn("A 2 counts / raw -358", app.position.get())
        self.assertIn("B 2 counts / raw 1", app.position.get())
        self.assertIn("-50.84°", app.units.get())
        self.assertEqual((state.rA, state.rB), raw)
        self.assertEqual(state.raw, raw)
        self.assertEqual([b.winfo_rooty() for b in buttons], before)

    def test_v5_crescent_and_inverse(self):
        self.assertEqual(Calibration(1, 1).arm_sign, -1)
        model = profiles.calibration(profiles.v5_default())
        self.assertEqual(model.arm_sign, 1)
        (a0, a1), (b0, b1) = model.shaft_bounds
        for i in range(214):
            for j in range(427):
                angles = a0 + (a1-a0)*i/213, b0 + (b1-b0)*j/426
                p = forward(angles, model)
                self.assertLess(dist(p, forward(inverse(p, model), model)), 1e-9)
                self.assertLess(canvas_v5.pivot(p, model)[1], p[1])
        _, (width, lo, hi) = canvas_v5.workspace(model)
        self.assertAlmostEqual(lo, forward((a0, b1/2), model)[1])
        self.assertAlmostEqual(hi, forward((a1, b0), model)[1])
        self.assertGreater(lo, 0)
        self.assertEqual(floor(min(width, hi-lo)), 59)
        with self.assertRaises(ValueError):
            plan_path((0,0), [(78,0)], model)
        self.assertEqual(square_points(40, model)[0], (0, lo))
        for side in (40, 59):
            corners = square_points(side, model)
            segments = plan_path((0,0), corners, model, approach=True)
            self.assertLessEqual(len(segments), 120)
            edge = -1
            for segment in segments:
                profiles.encoded_target(segment.angles, profiles.v5_default())
                p = forward(segment.angles, model)
                if edge >= 0:
                    self.assertTrue(-1e-9 <= p[0] <= width+1e-9 and lo-1e-9 <= p[1] <= hi+1e-9)
                    self.assertAlmostEqual(dist(corners[edge], p)+dist(p, corners[edge+1]), side)
                if segment.endpoint:
                    edge += 1
                    self.assertLess(dist(p, corners[edge]), 1e-9)
            self.assertEqual(edge, 4)

    @patch("plotter.list_ports.comports", return_value=[])
    @patch("plotter.profiles.preview_profile", return_value=None)
    def test_v5_view_and_clicks(self, profile, ports):
        root = tk.Tk()
        root.withdraw()
        root.attributes("-alpha", 0)
        root.geometry("960x890")
        app = PlotterApp(root)
        self.addCleanup(app.close)
        root.deiconify()
        root.update()
        self.assertEqual(app.view_label.cget("text"), "View 90°")
        buttons = (*app.jog_buttons.values(), app.square_button, app.rotate_button, app.run_button)
        before = [b.winfo_rooty() for b in buttons]
        for turns in (1, 2, 3, 0):
            app.square_button.invoke()
            root.update()
            m = app.mapping
            self.assertEqual(m.turns, turns)
            arm = app.canvas.coords("arm")
            self.assertAlmostEqual(dist(arm[:2], arm[2:])/m.scale, 50)
            if turns == 1:
                self.assertLess(arm[0], arm[2])
                self.assertLess(app.canvas.coords("beam")[0], arm[2])
            self.assertEqual(app.canvas.coords("approach")[-2:], app.canvas.coords("drawing")[:2])
            x, y = m.to_pixels(25, 32)
            app.add_canvas_point(SimpleNamespace(x=x, y=y))
            self.assertLess(dist(app.points[-1], (25, 32)), 1e-9)
            app.rotate_button.invoke()
            root.update()
            self.assertEqual([b.winfo_rooty() for b in buttons], before)
        self.assertEqual(app.mapping.turns, 1)

    def test_timestamp_wrap(self):
        self.assertEqual(unwrap(1, 4294967295), 4294967297)
        self.assertEqual(unwrap(4294966938, None), 4294966938)


def load_tests(loader, tests, pattern):
    suite_dir = Path(__file__).resolve().parents[1] / "Tests"
    tests.addTests(loader.discover(str(suite_dir), pattern=pattern or "test_*.py", top_level_dir=str(suite_dir)))
    return tests
