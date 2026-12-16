"""Tk -> serial -> production UNO R3 sketch with simulated encoder counts."""
from math import dist
import os
from pathlib import Path
import subprocess
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

import travel_profile as profiles
from plotter import PlotterApp, square_points
from kinematics import plan_path, forward, inverse
from types import SimpleNamespace


class Port:
    dtr = True

    def __init__(self, exe, env):
        self.proc = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     env=env, text=True)
        self.rx = b""
        self.tx = []

    def command(self, line):
        print(line, file=self.proc.stdin, flush=True)
        for row in self.proc.stdout:
            if row.startswith("END "):
                self.pwm = tuple(map(int, row.split()[1:]))
                return
            self.rx += row.encode()
        raise OSError("simulator closed")

    def write(self, data):
        self.tx.append(data)
        if len(self.tx) != 1:  # First HELLO lost to bootloader
            self.command(data.decode().strip())
        return len(data)

    @property
    def in_waiting(self):
        return len(self.rx)

    def read(self, n):
        data, self.rx = self.rx[:n], self.rx[n:]
        return data

    def close(self):
        if self.proc.stdout.closed:
            return
        self.proc.stdin.close()
        self.proc.wait(timeout=3)
        self.proc.stdout.close()


class V5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.exe = str(Path(folder.name) / "v5.exe")
        src = Path(__file__).parent / "v5_sim"
        cxx = Path(os.environ.get("CXX", "g++"))
        cls.env = dict(os.environ, PATH=str(cxx.parent)+os.pathsep+os.environ["PATH"])
        subprocess.run([str(cxx), "-std=c++17", "-Wall", "-Werror", "-I", str(src),
                        "-I", str(src.parents[1] / "Arduino" / "PlotterV5"),
                        str(src / "simulator.cpp"), "-o", cls.exe], check=True, env=cls.env)

    def setUp(self):
        self.now = 0
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": folder}))
        self.enterContext(patch("plotter.list_ports.comports", return_value=[]))
        root = tk.Tk()
        root.withdraw()
        self.app = PlotterApp(root, clock=lambda: self.now)
        self.port = Port(self.exe, self.env)
        self.addCleanup(self.port.close)
        self.addCleanup(self.app.close)

    def tick(self, ms=0, a=0, b=0, follow=0):
        self.port.command(f"SIM {ms} {a} {b} {follow}")
        self.now += ms/1000
        for _ in range(200):
            self.app.poll()
            if not self.port.in_waiting:
                return
        self.fail("pending input")

    def connect(self, measured=True):
        if measured and not profiles.v5_path().exists():
            profiles.save(profiles.build_profile("B"*32, "sim", "PEN", (0,213,0,426),
                          minimum_origin=True, witness=profiles.TAUGHT_WITNESS), profiles.v5_path())
        self.app.attach(self.port)
        self.tick(1700)
        self.assertFalse(self.port.tx)
        self.tick(150)
        self.tick(550)
        self.assertEqual(self.port.tx, [b"HELLO\n", b"HELLO\n", b"STOP\n"])
        self.assertTrue(self.app.wizard.connected)
        self.assertTrue(all(b.instate(["!disabled"]) for b in self.app.jog_buttons.values()))

    def origin(self):
        # Simulate alignment at B centre, then restore the fixture at B min.
        half = self.app.wizard.original["bounds"][3] // 2
        self.tick(60, 0, half)
        self.app.reference_button.invoke()
        self.app.confirm_reference.invoke()
        self.tick()
        self.tick(60, 0, -half)
        self.assertTrue(self.app.session.ready(self.now), self.app.diagnostic.get())

    def test_reference_requires_measured_travel(self):
        self.connect(measured=False)
        self.assertTrue(self.app.reference_button.instate(["disabled"]))
        self.assertFalse(hasattr(self.app, "reuse_button"))
        self.assertTrue(self.app.recalibrate_button.instate(["!disabled"]))
        self.assertFalse(profiles.v5_path().exists())
        self.assertFalse(profiles.measured_travel(profiles.v5_default()))

    def test_reference_rejects_persisted_default(self):
        profiles.save(profiles.v5_default(), profiles.v5_path())
        self.connect()
        self.assertFalse(self.app.wizard.can_reuse(self.now))
        self.assertIn("four limits", self.app.diagnostic.get())

    def test_reference_cancel_and_stale(self):
        self.connect()
        self.app.reference_button.invoke()
        self.app.cancel_mark()
        self.app.reference_button.invoke()
        self.tick(60, 0, 1)
        self.app.confirm_reference.invoke()
        self.assertFalse(any(x.startswith(b"CFG,") for x in self.port.tx))
        self.assertFalse(self.app.session.ready(self.now))
        self.assertEqual(self.port.pwm, (0,0))

    def test_reference_odd_wrap_and_stop(self):
        doc = profiles.build_profile("B"*32, "sim", "PEN", (0,190,0,425), minimum_origin=True)
        profiles.save(doc, profiles.v5_path())
        self.connect()
        self.tick(60,-1,2)
        before = len(self.port.tx)
        self.app.reference_button.invoke()
        self.app.confirm_reference.invoke()
        self.tick()
        self.assertTrue(self.app.session.ready(self.now), self.app.diagnostic.get())
        self.assertEqual(self.app.wizard.anchor,(2**32-1,2**32-210))
        self.assertIn("0.00 mm",self.app.units.get())
        self.assertIn("-0.12°",self.app.units.get())
        self.assertEqual(len(self.port.tx),before+1)
        self.assertIn(b",CENTER,",self.port.tx[-1])
        self.assertEqual(self.port.pwm,(0,0))
        self.app.stop()
        self.tick()
        self.assertIsNone(self.app.wizard.anchor)
        self.assertFalse(self.app.session.ready(self.now))
        self.assertTrue(self.app.home_button.instate(["disabled"]))

    def test_reference_even_and_return(self):
        self.connect()
        self.app.reference_button.invoke()
        self.app.confirm_reference.invoke()
        self.tick()
        self.assertEqual(self.app.wizard.anchor,(0,2**32-213))
        self.assertIn("0.00°",self.app.units.get())
        self.run_and_finish(home=True)
        a,b = profiles.machine_counts(self.app.session.last_state.raw,self.app.wizard.anchor)
        self.assertLessEqual(abs(a),1)
        self.assertLessEqual(abs(b),2)

    def test_reference_old_board(self):
        read = self.port.read
        self.port.read = lambda n: read(n).replace(b"KEATS2V5CENTER",b"KEATS2V5MIN")
        self.connect()
        self.assertIn("Old firmware",self.app.diagnostic.get())
        self.assertTrue(self.app.reference_button.instate(["disabled"]))
        self.app.reference()
        self.assertIsNone(self.app.mark_dialog)
        self.assertIn("Upgrade", self.app.diagnostic.get())
        self.assertFalse(hasattr(self.app, "reuse_button"))
        self.app.wizard_action("reuse")
        self.app.wizard_action("reuse", centre=True)
        self.tick()
        self.assertFalse(any(x.startswith(b"CFG,") for x in self.port.tx))
        self.assertIsNone(self.app.wizard.anchor)
        self.assertEqual(self.port.pwm, (0, 0))

    def test_reference_mismatch_rejected_on_both_sides(self):
        self.connect()
        s = self.app.session
        doc = self.app.wizard.original
        for q,anchor in enumerate(((1,2**32-213),(0,0),(0,2**32-212)),1):
            with self.assertRaises(ValueError):
                s.configure("CENTER",doc,anchor,self.now,epoch=s.last_state.e)
            fields = ("CFG",s.boot,s.last_state.g,q,s.last_state.e,"CENTER",*profiles.wire_payload(doc,anchor))
            self.port.command(",".join(map(str,fields)))
            self.assertIn(b",CFG,STALE",self.port.rx)
            self.port.rx = b""
            self.assertEqual(self.port.pwm,(0,0))

    def test_jog_origin_coast_limit_and_return(self):
        profiles.save(profiles.build_profile("B"*32, "old", "PEN", (-5,5,-20,20)),
                      profiles.default_profile_path())
        self.connect()
        self.app.jog("A", 1)
        self.tick(10, 2)
        self.tick(50, 2)
        self.origin()
        anchor = self.app.wizard.anchor
        self.assertEqual(anchor, (4,0))
        self.app.jog("B", 1)
        self.assertEqual(self.port.pwm, (0,75))
        self.tick(5, 0, 2)
        self.tick(50, 0, 23)
        self.assertTrue(self.app.session.ready(self.now))
        self.app.edit_points([(80,100)])
        self.app.preview_path()
        self.assertFalse(self.app.preview_valid(self.now))
        self.assertEqual(self.app.wizard.anchor, anchor)
        self.app.home_button.invoke()
        self.tick()
        self.assertTrue(self.app.active_run, self.app.diagnostic.get())
        for _ in range(120):
            self.tick(150, follow=1)
            if not self.app.active_run:
                break
        self.assertEqual(self.app.status.get(), "Run complete")
        self.assertLessEqual(abs(self.app.session.last_state.rB), 2)
        self.assertEqual(self.port.pwm, (0,0))

    def test_fixed_control_positions(self):
        app = self.app
        root = app.root
        root.attributes("-alpha", 0)
        root.deiconify()
        root.update()
        buttons = (*app.jog_buttons.values(), app.reference_button, app.home_button,
                   app.square_button, app.run_button)
        def positions():
            root.update()
            self.assertTrue(all(b.winfo_ismapped() for b in buttons))
            return [(b.winfo_y(), b.winfo_rooty()) for b in buttons]
        app.diagnostic.set("")
        before = positions()
        for message in ("Jog complete", "Check remaining travel and encoder feedback.\n"
                        "Repeat stopped. Confirm the limit before saving.", "Warning " * 16, ""):
            app.status.set("Connected" if message else "Disconnected")
            app.position.set("A 213 counts   B 286 counts" if message else "")
            app.diagnostic.set(message)
            self.assertEqual(positions(), before)

    def test_v5_span_limit(self):
        def profile(span):
            return profiles.build_profile("B"*32, "V5", "PEN", (0,213,0,span), minimum_origin=True)
        self.assertEqual(profile(700)["bounds"][3], 700)
        with self.assertRaises(ValueError):
            profile(701)
        with self.assertRaises(ValueError):
            profiles.build_profile("B"*32, "R4", "PEN", (-5,5,-286,286))
        model = profiles.calibration(profile(572))
        for b in (0,286,572):
            angles = profiles.shaft_angles((23,b))
            for actual, expected in zip(inverse(forward(angles,model),model), angles):
                self.assertAlmostEqual(actual, expected)

    def test_recalibrate_and_save(self):
        self.check_recalibration(200)

    def test_save_symmetric_572(self):
        self.check_recalibration(286)

    def test_save_full_700(self):
        self.check_recalibration(350)

    def check_recalibration(self, half):
        self.connect()
        self.origin()
        self.app.recalibrate_button.invoke()
        self.tick()
        for kind, delta in zip(profiles.MARKS[:4], [(-30,0),(190,0),(-160,-half),(0,2*half)]):
            self.tick(60, *delta)
            self.assertTrue(self.app.wizard.can_mark(kind,self.now), kind)
            self.app.limit_buttons[kind].invoke()
            self.tick()
        self.app.teach_button.invoke()
        self.tick()
        doc = profiles.load(profiles.v5_path())
        self.assertEqual(doc["bounds"], [0,190,0,2*half])
        self.assertEqual(doc["zero"], [0,0])
        self.assertEqual(self.app.wizard.anchor, (2**32-30,2**32-half))
        self.assertEqual(sum(t.startswith(b"MARK,") for t in self.port.tx),4)
        self.assertTrue(self.app.session.ready(self.now))

    def test_free_marks_overwrite_and_stable_controls(self):
        self.connect()
        self.origin()
        app = self.app
        root = app.root
        root.attributes("-alpha", 0)
        root.geometry("740x690")
        root.deiconify()
        def positions():
            root.update()
            return [(b.winfo_y(),b.winfo_rooty()) for b in app.jog_buttons.values()]
        before = positions()
        app.recalibrate_button.invoke()
        self.tick()
        self.assertEqual(positions(),before)
        self.assertEqual([b.cget("text") for b in app.limit_buttons.values()],
                         ["Set A−","Set A+","Set B−","Set B+"])
        self.assertTrue(all(b.winfo_ismapped() for b in
                            (*app.limit_buttons.values(),app.teach_button,app.cancel_teach_button)))
        self.assertTrue(app.teach_button.instate(["disabled"]))
        for kind, a, b, reading in [("AMAX",165,0,165),("AMAX",-5,0,160),
                                     ("BMAX",0,200,200),("AMIN",-190,0,-30),
                                     ("BMIN",0,-400,-200)]:
            self.tick(60,a,b)
            self.assertTrue(app.limit_buttons[kind].instate(["!disabled"]))
            app.limit_buttons[kind].invoke()
            self.tick()
            self.assertEqual(positions(),before)
            self.assertEqual(int(app.limit_counts[kind].cget("text")),reading)
        self.assertTrue(app.teach_button.instate(["!disabled"]))
        app.teach_button.invoke()
        self.tick()
        self.assertEqual(app.wizard.anchor,(2**32-30,2**32-200))
        self.assertEqual(profiles.load(profiles.v5_path())["bounds"],[0,190,0,400])
        self.assertEqual(positions(),before)
        self.assertTrue(app.session.ready(self.now))

    def test_rotation_and_visible_controls(self):
        self.connect()
        self.origin()
        app,c = self.app,self.app.canvas
        c.winfo_width=lambda: 880
        c.winfo_height=lambda: 510
        self.assertFalse(any(b.winfo_manager() for b in app.legacy_buttons))
        self.assertEqual(app.rotate_button.cget("text"),"Rotate 90°")
        self.assertTrue(all(b.winfo_manager() for b in (app.rotate_button, app.square_button,
            app.preview_button,app.run_button,app.undo_button,app.clear_points_button)))
        prior=list(self.port.tx)
        for i,(dx,dy) in zip((1,2,3,0), ((28,12),(-12,28),(-28,-12),(12,-28))):
            app.select_square()
            m=app.mapping
            self.assertEqual(m.turns,i)
            x,y=m.ox+dx*m.scale,m.oy+dy*m.scale
            self.assertEqual(m.to_pixels(12,28),(x,y))
            self.assertEqual(c.coords("arm")[-2:],list(m.to_pixels(0,0)))
            self.assertEqual(c.coords("drawing")[-2:],list(m.to_pixels(*square_points(40)[0])))
            for tag in ("workspace","paper","beam","grid","arm","axis_x","axis_y"):
                vals=c.coords(tag)
                self.assertTrue(vals,tag)
                self.assertTrue(all(0<=v<=880 for v in vals[::2]),tag)
                self.assertTrue(all(0<=v<=510 for v in vals[1::2]),tag)
            for tag,point in (("axis_x",(1,0)),("axis_y",(0,1))):
                ax,ay,bx,by=c.coords(tag)
                u,v=m.to_pixels(*point)
                self.assertGreater((bx-ax)*(u-ax)+(by-ay)*(v-ay),0)
            app.add_canvas_point(SimpleNamespace(x=x,y=y))
            for got,want in zip(app.points[-1],(12,28)):
                self.assertAlmostEqual(got,want)
            app.rotate_button.invoke()
        self.assertEqual(app.mapping.turns,1)
        self.assertEqual(self.port.tx,prior)

    def test_unreferenced_swing_keeps_view_and_top_bar_fixed(self):
        self.connect()
        app, c = self.app, self.app.canvas
        root = app.root
        root.attributes("-alpha", 0)
        root.geometry("960x890")
        root.deiconify()
        root.update()
        buttons = (*app.jog_buttons.values(), app.reference_button, app.home_button,
                   app.square_button, app.rotate_button, app.run_button)
        def positions():
            root.update()
            return [(b.winfo_y(), b.winfo_rooty()) for b in buttons]
        initial = positions()
        self.assertIsNone(app.wizard.anchor)
        for turns in (1,2,3,0):
            self.tick(60)
            app.draw()
            root.update_idletasks()
            m = app.mapping
            self.assertEqual(m.turns, turns)
            fixed = ("beam","pivot","paper","workspace","direction_A","direction_B","top_bar_label")
            before = [c.coords(tag) for tag in fixed]
            self.assertTrue(all(before))
            self.assertEqual(c.itemcget("top_bar_label","text"),"Top bar (A)")
            paper = c.bbox("paper")
            for axis, point in (("A",(0,1)),("B",(1,0))):
                tag = "direction_"+axis
                self.assertEqual(c.itemcget(tag,"arrow"),"both")
                x,y,u,v = c.coords(tag)
                dx,dy = m.to_pixels(*point)
                self.assertGreater((u-x)*(dx-m.ox)+(v-y)*(dy-m.oy),0)
                labels = c.find_withtag("direction_label_"+axis)
                self.assertEqual([c.itemcget(k,"text") for k in labels],[axis+"−",axis+"+"])
                self.assertLess(dist(c.coords(labels[0]),(x,y)),dist(c.coords(labels[0]),(u,v)))
                for item in (tag,*labels,"top_bar_label"):
                    l,t,r,b = c.bbox(item)
                    self.assertTrue(r<paper[0] or l>paper[2] or b<paper[1] or t>paper[3])
                    self.assertTrue(0<=l<r<=c.winfo_width() and 0<=t<b<=c.winfo_height(), (turns,item,l,t,r,b,c.winfo_width(),c.winfo_height()))
            pen = c.coords("pen")
            for delta in (1191, 303, -747, -747):
                self.tick(60,0,delta)
                self.assertEqual(positions(),initial)
                self.assertEqual(app.mapping,m)
                self.assertEqual([c.coords(tag) for tag in fixed], before)
                arm = c.coords("arm")
                self.assertAlmostEqual(dist(arm[:2],arm[2:])/m.scale,50)
                if delta == 1191:
                    self.assertEqual(app.session.last_state.raw,(0,1191))
                    self.assertNotEqual(c.coords("pen"),pen)
            app.rotate_button.invoke()
        before = [c.coords("beam")]
        self.tick(60,12,0)
        self.assertNotEqual(c.coords("beam"),before[0])  # A motion still drives the bar.

    def test_checkpoint_flags_on_wire(self):
        self.connect()
        self.origin()
        app=self.app
        app.edit_points([(5,25),(10,25),(15,25),(15,30),(15,25)])
        app.preview_path()
        segments=app.preview[2]
        model=profiles.calibration(app.workspace_profile())
        stops=[tuple(round(v,5) for v in forward(s.angles,model)) for s in segments if s.endpoint]
        self.assertEqual(stops,[(5,25),(15,25),(15,30),(15,25)])
        app.run_path()
        self.tick()
        flags=[int(row.strip().split(b",")[-1]) for row in self.port.tx if row.startswith(b"ADD,")]
        self.assertEqual(flags,[int(s.endpoint) for s in segments])
        self.assertIn(0,flags)
        self.assertEqual(flags[-1],1)
        app.stop()
        self.tick()

    def test_v5_max_jog_a(self):
        self.check_max_jog("A", 105, (105,0))

    def test_v5_max_jog_b(self):
        self.check_max_jog("B", 85, (0,85))

    def check_max_jog(self, axis, pwm, expected):
        self.connect()
        self.origin()
        s = self.app.session
        s.jog(axis, 1, pwm, 55, 2, self.now, epoch=s.last_state.e)
        self.assertEqual(self.port.pwm, expected)
        self.app.stop()
        self.tick()
        self.assertEqual(self.port.pwm, (0,0))

    def test_stop_and_different_uid(self):
        doc = profiles.build_profile("B"*32, "V5", "PEN", (0,213,0,426), minimum_origin=True, witness=profiles.TAUGHT_WITNESS)
        profiles.save(doc, profiles.v5_path())
        self.connect()
        self.origin()
        self.app.jog("A", 1)
        self.assertEqual(self.port.pwm,(95,0))
        self.app.stop()
        self.tick()
        self.assertEqual(self.port.pwm, (0,0))
        self.assertTrue(self.app.wizard.connected)

    def test_hold_repeat_release_and_inward_recovery(self):
        self.connect()
        self.origin()
        self.app.press_jog("hold", ("A",1))
        self.tick(10,2)
        self.tick(50,3)
        self.app.root.update_idletasks()
        self.assertEqual(self.port.pwm,(95,0))
        self.app.release_jog("hold")
        self.assertEqual(self.port.pwm,(0,0))
        self.tick(50)
        self.assertTrue(self.app.session.ready(self.now))
        self.tick(60,215)
        self.assertFalse(self.app.wizard.can_jog("A",1,self.now))
        self.assertTrue(self.app.wizard.can_jog("A",-1,self.now))
        self.assertIsNotNone(self.app.wizard.anchor)

    def test_firmware_rejects_limit_without_losing_origin(self):
        self.connect()
        self.origin()
        s = self.app.session
        self.tick(60,212)
        s._request_send(self.now,"JOG",s.last_state.e,"A",1,95,55,2)
        self.tick()
        self.assertIn("outside limits", self.app.diagnostic.get())
        self.assertTrue(s.ready(self.now))
        self.assertEqual(self.port.pwm,(0,0))

    def test_large_upload_and_heartbeat_stop(self):
        self.connect()
        self.origin()
        self.app.select_square(57)
        self.assertTrue(self.app.preview_valid(self.now),self.app.diagnostic.get())
        self.app.run_button.invoke()
        self.tick()
        self.assertTrue(self.app.session.running)
        self.assertGreater(sum(t.startswith(b"ADD,") for t in self.port.tx),100)
        self.tick(950)
        self.assertEqual(self.port.pwm,(0,0))
        self.assertIsNone(self.app.active_run)
        self.assertIsNone(self.app.wizard.anchor)
        self.assertFalse(self.app.session.ready(self.now))
        self.assertIn(b"STOP\n", self.port.tx[3:])

    def test_78_mm_axis_paths(self):
        model = profiles.calibration(profiles.v5_default())
        for leg in [((0,0),(0,78)), ((0,30),(78,30))]:
            path = plan_path(inverse(leg[0],model), leg, model)
            ends = [leg[0]] + [forward(s.angles,model) for s in path if s.endpoint]
            self.assertEqual(len(ends),2)
            self.assertAlmostEqual(sum(b-a for a,b in zip(*ends)),78)
            for s in path:
                profiles.encoded_target(s.angles,profiles.v5_default())

    def run_and_finish(self, home=False):
        if home:
            self.app.home_button.invoke()
        else:
            self.app.preview_path()
            self.assertTrue(self.app.preview_valid(self.now), self.app.diagnostic.get())
            self.app.run_button.invoke()
        self.tick()
        self.assertTrue(self.app.session.running, self.app.diagnostic.get())
        for _ in range(1600):
            self.tick(150, follow=1)
            if not self.app.active_run:
                break
        self.assertEqual(self.app.status.get(), "Run complete", self.app.diagnostic.get())
        self.assertTrue(self.app.session.ready(self.now))
        self.assertEqual(self.port.pwm, (0,0))

    def test_minima_square_canvas_return(self):
        self.connect()
        self.origin()
        self.assertFalse(hasattr(self.app, "paper_button"))
        self.assertFalse(self.app.wizard.outside())
        for axis in "AB":
            self.assertTrue(self.app.wizard.can_jog(axis,1,self.now))
            self.assertFalse(self.app.wizard.can_jog(axis,-1,self.now))
        self.app.select_square(2)
        self.assertEqual(self.app.points, square_points(2))
        self.run_and_finish()
        self.app.canvas.winfo_width=lambda: 640
        self.app.canvas.winfo_height=lambda: 480
        self.app.draw()
        self.assertEqual(self.app.mapping.turns,1)
        x,y = self.app.mapping.to_pixels(4,23)
        self.app.add_canvas_point(SimpleNamespace(x=x,y=y))
        self.assertEqual(self.app.experiment,"Canvas points")
        self.run_and_finish()
        self.assertGreater(self.app.session.last_state.rA,0)
        self.assertGreater(self.app.session.last_state.rB,0)
        self.run_and_finish(home=True)
        for count,j in zip(profiles.machine_counts(self.app.session.last_state.raw,(0,0)),profiles.JITTER):
            self.assertLessEqual(abs(count),j)

    def test_square_button_previews_40_before_run(self):
        self.connect()
        self.origin()
        app = self.app
        before = self.port.tx.copy()
        self.assertFalse(hasattr(app, "square_size"))
        self.assertEqual(app.square_button.cget("text"), "Square test (40 mm)")
        app.square_button.invoke()
        self.assertEqual(app.points, square_points(40))
        self.assertTrue(app.preview_valid(self.now), app.diagnostic.get())
        self.assertEqual(self.port.tx,before)
        self.assertEqual(self.port.pwm,(0,0))
        app.run_button.invoke()
        self.tick()
        self.assertTrue(app.session.running)
        self.assertTrue(app.square_button.instate(["disabled"]))
        for _ in range(900):
            self.tick(150,follow=1)
            if not app.active_run:
                break
        self.assertEqual(app.status.get(),"Run complete",app.diagnostic.get())
        self.assertEqual(self.port.pwm,(0,0))

    def test_positive_canvas_axes_click_preview_and_replay(self):
        self.connect()
        self.origin()
        app, c = self.app, self.app.canvas
        for w,h in [(1000,330), (340,700)]:
            c.winfo_width=lambda: w
            c.winfo_height=lambda: h
            app.draw()
            m=app.mapping
            cw,ch=(int(c.place_info()[k]) for k in ("width","height"))
            self.assertEqual((cw,ch),(w,h))
            self.assertEqual(c.coords("axis_x")[:2],[m.ox,m.oy])
            self.assertEqual(c.coords("axis_y")[:2],[m.ox,m.oy])
            coords=c.coords("workspace")
            self.assertGreater(max(coords[1::2]),m.oy)
            self.assertGreaterEqual(min(coords[::2]),m.ox)
            self.assertLess(max(coords[::2]),w)
            self.assertLess(max(coords[1::2]),h)
            self.assertGreater(min(coords[1::2]),0)
        x,y=m.to_pixels(12,28)
        app.add_canvas_point(SimpleNamespace(x=x,y=y))
        self.assertAlmostEqual(app.points[-1][0],12)
        self.assertAlmostEqual(app.points[-1][1],28)
        app.preview_path()
        self.assertTrue(app.preview_valid(self.now))
        for got,want in zip(c.coords("plan")[-2:],(x,y)):
            self.assertAlmostEqual(got,want)
        app.preview=None
        rows=[dict(row_kind="SAMPLE",sample_n=i,mode="RUN",actual_x_mm=u,actual_y_mm=v)
              for i,(u,v) in enumerate([(0,0),(12,28),(20,-3)])]
        self.now = float(int(self.now) + 1)  # Use exact second boundaries for the replay clock.
        app.replay=(self.now,rows,[0,1,2])
        app.draw()
        before=app.mapping
        self.now+=2
        app.draw()
        self.assertEqual(app.mapping,before)
        self.assertEqual(c.coords("arm")[-2:],list(before.to_pixels(20,-3)))
        self.assertEqual(c.coords("actual")[-2:],list(before.to_pixels(20,-3)))
        self.assertEqual(c.coords("axis_y")[1],before.oy)
        self.assertAlmostEqual(before.to_mm(*before.to_pixels(20,-3))[1],-3)

    def test_negative_jitter_and_strict_targets(self):
        self.connect()
        self.origin()
        self.app.select_experiment("Exp 2: Square 2 mm")
        self.tick(60,-1,-2)
        self.assertTrue(self.app.preview_valid(self.now))
        self.assertFalse(self.app.wizard.outside())
        self.assertTrue(self.app.wizard.can_jog("B",1,self.now))
        self.assertTrue(self.app.session.ready(self.now))
        self.app.select_experiment("Exp 2: Square 2 mm")
        self.run_and_finish()
        self.app.edit_points([(-.01,0)])
        self.app.preview_path()
        self.assertFalse(self.app.preview_valid(self.now))
        self.assertTrue(self.app.session.ready(self.now))
        self.tick(60,-self.app.session.last_state.rA-5,-7)
        self.assertFalse(self.app.session.ready(self.now))

    def test_return_from_both_maxima(self):
        self.connect()
        self.origin()
        self.tick(60,213,426)
        self.run_and_finish(home=True)
        a,b = profiles.machine_counts(self.app.session.last_state.raw,(0,0))
        self.assertLessEqual(abs(a),1)
        self.assertLessEqual(abs(b),2)

    def test_arm_sweep_round_trip(self):
        model=profiles.calibration(profiles.v5_default())
        for b in (0,100,213,325,426):
            angles=profiles.shaft_angles((23,b))
            xy=forward(angles,model)
            self.assertAlmostEqual(inverse(xy,model)[0],angles[0])
            self.assertAlmostEqual(inverse(xy,model)[1],angles[1])
        self.assertAlmostEqual(forward((0,0),model)[0],0)
        self.assertGreater(forward(profiles.shaft_angles((0,213)),model)[1],0)
        self.assertAlmostEqual(forward(profiles.shaft_angles((0,426)),model)[0],78.07,places=2)

    def test_workspace_and_live_arm(self):
        self.connect()
        app, c = self.app, self.app.canvas
        c.winfo_width=lambda: 960
        c.winfo_height=lambda: 550
        app.draw()
        self.assertTrue(c.find_withtag("pen"))
        self.origin()
        self.tick(60, 21, 49)
        m = app.mapping
        model = profiles.calibration(app.workspace_profile())
        arm = c.coords("arm")
        self.assertAlmostEqual(dist(arm[:2],arm[2:])/m.scale,50)
        self.assertEqual(c.itemcget("pen","fill"),"#dc2626")
        self.assertTrue(c.find_withtag("beam") and c.find_withtag("pivot"))
        self.assertEqual(arm[2:],list(m.to_pixels(*forward(profiles.shaft_angles((21,49)),model))))
        poly=c.coords("workspace")
        (amin,amax),(bmin,bmax)=model.shaft_bounds
        for a in (amin,amax):
            for b in (bmin,(bmin+bmax)/2,bmax):
                self.assertIn(m.to_pixels(*forward((a,b),model)),list(zip(poly[::2],poly[1::2])))
        self.assertTrue(c.itemcget("paper","dash"))
        self.assertAlmostEqual(c.coords("paper")[0],m.to_pixels(*forward((amin,bmax/2),model))[0])
        self.assertAlmostEqual(c.coords("paper")[2],m.to_pixels(*forward((amax,bmax),model))[0])
        app.select_square()
        self.assertTrue(c.itemcget("approach","dash"))
        self.assertEqual(c.itemcget("drawing","dash"),"")
        self.assertEqual(c.coords("approach")[-2:],c.coords("drawing")[:2])
        app.select_origin()
        self.assertTrue(c.find_withtag("approach"))
        self.assertFalse(c.find_withtag("drawing"))

    def test_canvas_first_leg_is_travel(self):
        self.connect()
        self.origin()
        app, c = self.app, self.app.canvas
        c.winfo_width=lambda: 920
        c.winfo_height=lambda: 480
        app.draw()
        for point in [(12,28),(35,25)]:
            x,y=app.mapping.to_pixels(*point)
            app.add_canvas_point(SimpleNamespace(x=x,y=y))
            for v,want in zip(app.points[-1],point):
                self.assertAlmostEqual(v,want)
        app.preview_path()
        self.assertTrue(c.itemcget("approach","dash"))
        self.assertEqual(c.itemcget("drawing","dash"),"")
        for got,want in zip(c.coords("drawing")[:2],app.mapping.to_pixels(12,28)):
            self.assertAlmostEqual(got,want)

    def check_direct_run(self, counts, square):
        self.connect()
        self.origin()
        self.tick(60, *counts)
        app, c = self.app, self.app.canvas
        c.winfo_width = lambda: 920
        c.winfo_height = lambda: 480
        app.draw()
        doc = app.workspace_profile()
        model = profiles.calibration(doc)
        start = forward(profiles.shaft_angles(counts), model)
        if square:
            app.square_button.invoke()
        else:
            for point in ((32, 34), (42, 34), (42, 44)):
                x, y = app.mapping.to_pixels(*point)
                app.add_canvas_point(SimpleNamespace(x=x, y=y))
        app.preview_button.invoke()
        self.assertTrue(app.preview_valid(self.now), app.diagnostic.get())
        _, _, segments, plan = app.preview
        split = sum(s.approach for s in segments)
        self.assertGreater(split, 0)
        self.assertLess(split, len(segments))
        self.assertLess(dist(start, plan[0]), 1e-8)
        self.assertLess(dist(plan[split], app.points[0]), 1e-8)
        self.assertTrue(all(dist(p, (0,0)) > 1 for p in plan))
        for point in plan[:split+1]:
            self.assertAlmostEqual(dist(start, point)+dist(point, app.points[0]), dist(start, app.points[0]))
        self.assertTrue(c.itemcget("approach", "dash"))
        self.assertEqual(c.itemcget("drawing", "dash"), "")
        self.assertEqual(c.coords("approach")[-2:], c.coords("drawing")[:2])
        self.run_and_finish()
        rows = [r for r in app.record.rows if r["row_kind"] == "PLAN"]
        self.assertEqual([r["reason"] for r in rows],
                         ["APPROACH"]*(split+1) + [""]*(len(segments)-split))
        for r, point in zip(rows, plan):
            self.assertLess(dist((float(r["plan_x_mm"]), float(r["plan_y_mm"])), point), 1e-6)
        self.assertLess(dist(forward(profiles.shaft_angles(app.session.last_state.raw), model), app.points[-1]), 1)

    def test_canvas_from_nonzero(self):
        self.check_direct_run((90, 0), False)

    def test_square_from_nonzero(self):
        self.check_direct_run((96, 111), True)

    def test_crescent_detour_only_for_travel(self):
        doc = profiles.v5_default()
        model = profiles.calibration(doc)
        start = profiles.shaft_angles((0, 40))
        goal = profiles.shaft_angles((0, 380))
        points = (forward(goal, model), forward((30,goal[1]), model))
        with self.assertRaises(ValueError):
            plan_path(start, points, model)
        path = plan_path(start, points, model, approach=True)
        travel = [s for s in path if s.approach]
        self.assertTrue(travel[-1].endpoint)
        self.assertFalse(path[-1].approach)
        self.assertLess(dist(travel[-1].angles, goal), 1e-8)
        for s in path:
            profiles.encoded_target(s.angles, doc)
            self.assertGreaterEqual(s.angles[1], start[1])
        for s in travel:
            self.assertAlmostEqual(s.angles[0], 0)

    def test_first_point_within_tolerance(self):
        self.connect()
        self.origin()
        self.tick(60, 90, 0)
        app = self.app
        app.edit_points([(0,33), (0,40)])
        app.preview_path()
        self.assertTrue(app.preview_valid(self.now))
        self.assertFalse(app.canvas.find_withtag("approach"))
        self.assertTrue(app.canvas.find_withtag("drawing"))
        self.run_and_finish()
        self.assertFalse(any(r["reason"] for r in app.record.rows if r["row_kind"] == "PLAN"))

    def test_long_square(self):
        model = profiles.calibration(profiles.v5_default())
        self.assertEqual(model.arm_mm, 50.0)
        with self.assertRaises(ValueError):
            plan_path((0,0), square_points(60), model)
        legs = square_points(59)
        result = plan_path((0,0),legs,model,approach=True)
        self.assertLessEqual(len(result),120)
        self.assertEqual(len([s for s in result if s.endpoint]),5)
        for (x,y),s in zip(legs, [s for s in result if s.endpoint]):
            u,v = forward(s.angles,model)
            self.assertAlmostEqual(u,x)
            self.assertAlmostEqual(v,y)
