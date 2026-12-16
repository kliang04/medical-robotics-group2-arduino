"""Pipe-based integration against the production KEATS2 controller and Tk application."""
from collections import deque
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import tkinter as tk
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from unittest.mock import patch

from kinematics import Segment, forward
from plotter import BLUE, CSV_COLUMNS, EXPERIMENTS, ORANGE, PlotterApp, read_record, trajectory
import travel_profile as profiles
import test_firmware


class SimulatorPort:
    def __init__(self, executable, log, env, *args):
        self.process = subprocess.Popen(
            [str(executable), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        self.inbox = bytearray()
        self.log = log
        self.requests = deque()
        self.filter = lambda row: row
        self.calls = [0, 0, 0]
        self.fail = None
        self.diagnostics = []

    def command(self, command):
        self.log.write(f"> {command}\n")
        self.process.stdin.write(command.encode("ascii") + b"\nSIM REPORT\n")
        self.process.stdin.flush()
        while True:
            row = self.process.stdout.readline()
            if not row:
                raise OSError("Simulator exited before REPORT")
            self.log.write(f"< {row.decode('ascii').rstrip()}\n")
            self.log.flush()
            if row.startswith(b"WRITES,"):
                self.writes = tuple(map(int, row.split(b",")[1:]))
            if row.startswith(b"PINS,"):
                self.pins = tuple(map(int, row.split(b",")[1:]))
                return
            if row.startswith(b"LINK,"):
                self.diagnostics.append(row.strip())
            elif not row.startswith((b"SIM,", b"PWM,", b"WRITES,")) and row.strip():
                self.inbox.extend(self.filter(row))

    def write(self, wire):
        self.calls[2] += 1
        self.requests.append(bytes(wire))
        self.log.write(f"> UART {wire!r}\n")
        if self.fail == "write":
            raise OSError("simulated write failure")
        for offset in range(0, len(wire), 11):
            chunk = wire[offset:offset + 11]
            self.command("SIM RXHEX " + chunk.hex(" "))
        return len(wire)

    @property
    def in_waiting(self):
        self.calls[0] += 1
        if self.fail == "waiting":
            raise OSError("simulated in_waiting failure")
        return 1 if self.fail in ("read", "empty") else len(self.inbox)

    def read(self, count):
        self.calls[1] += 1
        if self.fail == "read":
            raise OSError("simulated read failure")
        if self.fail == "empty":
            return b""
        count = min(17, count)
        data = bytes(self.inbox[:count])
        del self.inbox[:count]
        return data

    def close(self):
        if self.process.stdin.closed:
            return
        try:
            self.process.stdin.close()
        except OSError:
            if self.process.poll() is None:
                raise
        self.process.wait(timeout=5)
        self.process.stdout.close()



class EndToEnd(test_firmware.FirmwareHarness):
    def setUp(self):
        folder = TemporaryDirectory(prefix="keats-e2e-")
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "travel.json"
        directory = Path(os.environ.get("PLOTTER_E2E_EVIDENCE", folder.name))
        directory.mkdir(parents=True, exist_ok=True)
        self.evidence = Path(tempfile.mkdtemp(prefix="keats-e2e-", dir=directory))
        self.now = 0
        self.root = tk.Tk()
        self.root.withdraw()
        with patch("plotter.list_ports.comports", return_value=[]):
            self.app = PlotterApp(self.root, profile_path=self.path, clock=lambda: self.now)
        self.addCleanup(self.app.close)
        self.app.select_experiment(next(iter(EXPERIMENTS)))

    def connect(self, *args, raw=(0, 0)):
        self.log_path = self.evidence / f"serial-{len(list(self.evidence.glob('serial-*')))}.log"
        log = self.enterContext(self.log_path.open("w", encoding="ascii", newline="\n"))
        self.port = SimulatorPort(self.simulator, log, self.env, *args)
        self.port.log.write(f"Simulator arguments: {args!r}\n")
        self.addCleanup(self.port.close)
        self.addCleanup(self.app.close)
        self.place(*raw)
        self.app.attach(self.port)
        self.tick(200)
        self.assertTrue(self.app.wizard.connected, self.diagnostic())

    def diagnostic(self):
        return f"{self.app.status.get()} · {self.app.diagnostic.get()} [{self.log_path}]"

    def place(self, a, b):
        self.port.command(f"SIM RAW_COUNTS {a} {b}")

    def tick(self, milliseconds, mode="WAIT"):
        for offset in range(0, milliseconds, 25):
            interval = min(25, milliseconds - offset)
            self.port.command(f"SIM {mode} {interval}")
            self.now += interval / 1000
            self.drain()

    def drain(self):
        # Long uploads acknowledge up to 120 ADDs, split into 17-byte reads.
        for _ in range(1600):
            self.app.poll()
            if self.app.held_jog and self.app.held_jog.repeat_scheduled:
                self.root.update()  # Process input events before an idle repeat.
            if not self.port.in_waiting:
                return
        self.fail(self.diagnostic())

    def request_count(self, prefix):
        return sum(frame.startswith(prefix) for frame in self.port.requests)

    def request(self, name):
        return next(frame.decode().strip().split(",") for frame in reversed(self.port.requests)
                    if frame.startswith(name.encode() + b","))

    def press_jog(self, axis, direction):
        button = self.app.jog_buttons[axis, direction]
        button.invoke()
        self.assertIsNone(self.app.mark_dialog)

    def jog(self, axis, direction, *, coast=0):
        count = self.request_count(b"JOG,")
        self.press_jog(axis, direction)
        self.drain()
        self.assertEqual(self.request_count(b"JOG,"), count + 1, self.diagnostic())
        self.assertGreater(self.port.pins[2 if axis == "A" else 5], 0, self.diagnostic())
        edge = "+" if direction > 0 else "-"
        index = 0 if axis == "A" else 1
        self.port.command(f"SIM EDGE_AT 3000 {index} {edge * int(self.request('JOG')[9])}")
        if coast:
            self.assertEqual(self.port.pins, (0,) * 6, self.diagnostic())
            self.port.command(f"SIM EDGE_AT 1000 {index} {edge * coast}")
        self.tick(375)
        self.assertEqual(self.port.pins, (0,) * 6)
        self.assertTrue(any(row["event"] == "JOG" and row["op_q"] == int(self.request("JOG")[3])
                            for row in self.app.jog_rows), self.diagnostic())

    def mark_at(self, kind, raw):
        self.place(*raw)
        self.tick(75)
        if kind == "ZERO" and self.app.wizard.editing:
            self.app.wizard_action("mark", kind)
        elif self.app.wizard.teaching and kind == self.app.wizard.next_mark:
            self.app.teach_button.invoke()
        else:
            # Low-level fixtures seed a single hardware limit for jog regression tests.
            session = self.app.session
            session.mark(kind, self.now, epoch=session.last_state.e)
        if self.app.mark_dialog is not None:
            self.dialog_button("Confirm mark").invoke()
        self.drain()
        self.tick(75)

    def dialog_button(self, label):
        return next(w for w in self.app.mark_dialog.winfo_children() if str(w.cget("text")).startswith(label))

    def start_teaching(self):
        if not self.app.wizard.teaching:
            self.tick(325)
            self.app.recalibrate_button.invoke()
            self.drain()
            self.tick(75)
        self.assertTrue(self.app.wizard.teaching)

    def mark_fixture(self, *, a_min=-30, a_max=30, b_min=-50, b_max=50, zero=(0, 0)):
        self.start_teaching()
        for kind, raw in (("AMIN", (a_min, 0)), ("AMAX", (a_max, 0)),
                          ("BMIN", (0, b_min)), ("BMAX", (0, b_max)), ("ZERO", zero)):
            self.mark_at(kind, raw)
        self.assertEqual(self.app.teach_button.cget("text"), "Save & apply")
        self.assertIsNone(self.app.wizard.candidate)
        self.app.teach_button.invoke()
        self.drain()
        self.tick(75)

    def teach(self, *, a_plus_coast=0):
        self.assertFalse(self.path.exists())
        self.connect()
        for axis, direction in (("A", 1), ("A", -1), ("B", -1), ("B", 1)):
            self.jog(axis, direction, coast=a_plus_coast if (axis, direction) == ("A", 1) else 0)
        self.mark_fixture()
        self.assertEqual(self.request_count(b"MARK,"), 5, self.diagnostic())
        self.assertEqual(self.request_count(b"CFG,"), 1, self.diagnostic())
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())
        doc = profiles.load(self.path)
        self.assertEqual((doc["schema"], doc["protocol"], doc["bounds"], doc["zero"]),
                         (2, "KEATS2", [-30, 30, -50, 50], [0, 0]))
        shutil.copyfile(self.path, self.evidence / "travel-v2.json")
        return doc

    def press_experiment_button(self, label):
        if label == next(iter(EXPERIMENTS)):
            self.app.select_experiment(label)
            return
        button = next(widget for widget in self.app.run_button.master.winfo_children()
                      if widget.cget("text") == label)
        button.invoke()

    def configure_r2(self, a_min, a_max):
        self.connect()
        self.mark_fixture(a_min=a_min, a_max=a_max)
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())
        doc = profiles.load(self.path)
        self.assertEqual(doc["guards"], [3, 3, 12, 12])
        return doc

    def require_idle_after_larger_jog(self, direction, *, coast=2):
        before = self.path.read_bytes()
        self.place(-direction*10,0)
        self.tick(100)
        self.jog("A", direction, coast=coast)
        label = "A+" if direction > 0 else "A−"
        self.assertIn(label, self.app.status.get() + " " + self.app.diagnostic.get(), self.diagnostic())
        self.assertIsNone(self.app.preview)
        self.assertFalse(self.app.session.ready(self.now))
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        state = self.app.session.last_state
        self.assertEqual((state.mode, state.id, state.pa, state.pb), ("IDLE", None, 0, 0))
        self.assertIn(("A", direction), self.app.session.exceeded_guard_directions)
        self.assertEqual(self.path.read_bytes(), before)
        return before

    def expect_direct_replies(self, cases, *, wait=None):
        """Send raw board requests, keeping their replies out of Session's ACK matcher."""
        rows = []
        with patch.object(self.port, "filter", side_effect=lambda row: rows.append(row.strip()) or b""):
            for command, expected in cases:
                self.port.command(command)
                if expected:
                    self.assertIn(expected.encode(), rows, self.diagnostic())
            if wait:
                self.port.command(wait)
        return rows

    def check_r2_new_bounds(self, direction):
        a_min, a_max = (-30, 9) if direction > 0 else (-9, 30)
        original = self.configure_r2(a_min, a_max)
        self.published = set()
        single, square = EXPERIMENTS
        self.run_experiment(single, 1)
        old_job = self.request("CLEAR")[3]
        old_spot = direction * 6
        self.place(direction * 3, 0)
        self.tick(100)
        self.press_experiment_button(square)
        if direction < 0:
            self.press_experiment_button("Mirror Y")
        self.assertTrue(self.app.preview_valid(self.now), self.diagnostic())
        before = self.require_idle_after_larger_jog(direction)
        self.assertIn("STEP trip=2 off=2 peak=4 final=4 off_us=3000",
                      [row["reason"] for row in self.app.jog_rows])
        clear_count = self.request_count(b"CLEAR,")
        self.press_experiment_button(square)
        if direction < 0:
            self.press_experiment_button("Mirror Y")
        self.app.run_button.invoke()
        self.app.run_path()
        self.assertEqual(self.request_count(b"CLEAR,"), clear_count)
        self.assertEqual(self.path.read_bytes(), before)

        session = self.app.session
        boot, gen, epoch = session.boot, session.generation, session.last_state.e
        q = int(self.request("JOG")[3]) + 1
        revision = original["revision"]
        old_target = 2000 * old_spot
        writes = self.port.writes
        self.expect_direct_replies([
            (f"RUN,{boot},{gen},{q},{old_job},1,{epoch},{revision}",
             f"ERR,{boot},{gen},{q},RUN,CONFIG"),
            (f"CLEAR,{boot},{gen},{q+1},{epoch},{revision},1",
             f"ERR,{boot},{gen},{q+1},CLEAR,CONFIG"),
            (f"ADD,{boot},{gen},{q+2},{q+1},0,{old_target},0,100,1",
             f"ERR,{boot},{gen},{q+2},ADD,CONFIG"),
            (f"RUN,{boot},{gen},{q+3},{q+1},1,{epoch},{revision}",
             f"ERR,{boot},{gen},{q+3},RUN,CONFIG"),
            (f"JOG,{boot},{gen},{q+4},{epoch},A,{-direction},21,10,1",
             f"ERR,{boot},{gen},{q+4},JOG,LIMIT"),
        ])
        self.assertEqual(self.port.writes, writes)
        self.assertEqual(self.port.pins, (0,) * 6)

        # STOP gives the real Session a fresh sequence after the direct requests.
        self.app.stop()
        self.tick(100)
        self.assertEqual(session.boot, boot)
        self.assertGreater(session.generation, gen)
        self.assertIn(("A", direction), session.exceeded_guard_directions)
        self.assertFalse(self.app.jog_buttons["A",-direction].instate(["disabled"]))
        self.assertTrue(self.app.jog_buttons["A",direction].instate(["disabled"]))
        self.jog("A", -direction)
        self.assertEqual(self.request("JOG")[5:], ["A", str(-direction), "80", "55", "2"])
        self.place(0, 0)
        self.tick(100)
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.drain()
        self.tick(100)
        self.assertEqual(self.request("CFG")[5], "REUSE")
        installed = profiles.load(self.path)
        self.assertNotEqual(self.path.read_bytes(), before)
        self.assertEqual(installed["bounds"], original["bounds"])
        self.assertEqual(installed["guards"][1 if direction > 0 else 0], 4)
        self.assertEqual(session.last_state.id, installed["revision"])
        self.assertTrue(session.ready(self.now), self.diagnostic())
        self.assertFalse(session.exceeded_guard_directions)
        clear_count = self.request_count(b"CLEAR,")
        self.press_experiment_button(square)
        if direction < 0:
            self.press_experiment_button("Mirror Y")
        self.assertIn("inner bounds", self.app.status.get() + " " + self.app.diagnostic.get())
        self.app.run_button.invoke()
        self.app.run_path()
        self.assertEqual(self.request_count(b"CLEAR,"), clear_count)
        with self.assertRaisesRegex(ValueError, "inner bounds"):
            session.run([Segment((old_target / 1000, 0), 100)], self.now)
        self.assertEqual(self.request_count(b"CLEAR,"), clear_count)
        self.run_experiment(single, 2)
        self.tick(75)
        gen, epoch = session.generation, session.last_state.e
        q = int(self.request("RUN")[3]) + 1
        revision = installed["revision"]
        writes = self.port.writes
        self.expect_direct_replies([
            (f"CLEAR,{boot},{gen},{q},{epoch},{revision},1", f"OK,CLEAR,{boot},{gen},{q},{q},1"),
            (f"ADD,{boot},{gen},{q+1},{q},0,{old_target},0,100,1",
             f"ERR,{boot},{gen},{q+1},ADD,LIMIT"),
            (f"RUN,{boot},{gen},{q+2},{q},1,{epoch},{revision}",
             f"ERR,{boot},{gen},{q+2},RUN,QUEUE"),
        ])
        self.assertEqual(self.port.writes, writes)
        new_target = 2000 * direction * 5
        rows = self.expect_direct_replies([
            (f"CLEAR,{boot},{gen},{q+3},{epoch},{revision},1",
             f"OK,CLEAR,{boot},{gen},{q+3},{q+3},1"),
            (f"ADD,{boot},{gen},{q+4},{q+3},0,{new_target},0,100,1",
             f"OK,ADD,{boot},{gen},{q+4},{q+3},0"),
            (f"RUN,{boot},{gen},{q+5},{q+3},1,{epoch},{revision}",
             f"OK,RUN,{boot},{gen},{q+5},{q+3}"),
        ], wait="SIM FOLLOW 350")
        self.assertTrue(any(row.startswith(f"DONE,{boot},{gen},{q+5},{q+3},".encode())
                            for row in rows), self.diagnostic())
        self.assertEqual(self.port.pins, (0,) * 6)

    def test_r2_ready_a_plus_revokes_old_path_and_reteaches(self):
        self.check_r2_new_bounds(1)

    def test_r2_ready_a_minus_revokes_old_path_and_reteaches(self):
        self.check_r2_new_bounds(-1)

    def test_r2_same_boot_reconnect_rejects_old_profile(self):
        self.configure_r2(-30, 9)
        before = self.require_idle_after_larger_jog(1)
        boot, gen = self.app.session.boot, self.app.session.generation
        self.place(0, 0)
        with patch.object(self.port, "close"):
            self.app.disconnect()
        self.app.attach(self.port)
        self.tick(200)
        self.assertEqual(self.app.session.boot, boot)
        self.assertGreater(self.app.session.generation, gen)
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.drain()
        self.tick(100)
        cfg = self.request("CFG")
        self.assertEqual((cfg[5],cfg[-3]), ("REUSE","4"))
        self.assertNotEqual(self.path.read_bytes(), before)
        self.assertEqual(profiles.load(self.path)["guards"][1],4)
        self.assertTrue(self.app.session.ready(self.now))

    def test_r2_too_narrow_for_new_jog_budget_preserves_old_file(self):
        self.configure_r2(-4,3)
        original = self.path.read_bytes()
        for sign in (-1,1):
            self.app.jog_buttons["A",sign].invoke()
        self.assertEqual(self.request_count(b"JOG,"),0)
        self.assertEqual(self.port.writes,(0,0))
        self.assertEqual(self.path.read_bytes(),original)

    def test_guard_only_edit_without_new_marks(self):
        original = self.configure_r2(-30, 9)
        self.app.count_selectors["B"].current(0)
        before = self.require_idle_after_larger_jog(1)
        self.assertEqual(self.request("JOG")[7:], ["80", "55", "2"])
        marks = self.request_count(b"MARK,")
        self.app.teach_button.invoke()
        self.tick(100)
        self.assertEqual(self.request_count(b"MARK,"), marks)
        self.assertEqual(self.request("CFG")[5], "EDIT")
        saved = profiles.load(self.path)
        self.assertEqual(saved["guards"], [3, 4, 12, 12])
        self.assertEqual(saved["bounds"], original["bounds"])
        self.assertNotEqual(before, self.path.read_bytes())
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())

    def test_old_default_slot_requires_five_fresh_marks(self):
        old = profiles.build_profile("00112233445566778899AABBCCDDEEFF", "plotter", "PEN",
                                     (-138, 143, -115, 145), guards=(7, 9, 12, 15))
        old["frame"]["model"] = "x2/A-/B+"
        old["sha256"] = profiles.compute_sha256(old)
        raw = profiles.canonical_json_bytes(old)
        self.path.write_bytes(raw)
        self.app.profile_path = None
        with patch.object(profiles, "default_profile_path", return_value=self.path):
            self.connect()
            self.assertTrue(not self.app.wizard.can_reuse(self.app.clock()))
            self.app.wizard_action("reuse")  # R4 protocol fixture only
            self.assertEqual(self.request_count(b"CFG,"), 0)
            self.mark_fixture(a_min=-26, a_max=40)
            self.assertEqual(self.request_count(b"MARK,"), 5)
            self.assertEqual(self.request("CFG")[5], "NEW")
            new_slot = self.app.wizard.path
            new = profiles.load(new_slot)
            self.assertNotEqual(new_slot, self.path)
            self.assertEqual(new["frame"]["model"], "x2/A+/B+")
            self.assertEqual(new["frame"]["paper_sign"], [1, 1])
            self.assertEqual(new["tool"], "PEN")
            self.assertEqual(new["bounds"], [-26, 40, -50, 50])
            self.assertEqual(new["guards"], [3, 3, 12, 12])
            self.app.disconnect()
            self.connect("boot2", raw=(4, 6))
            self.app.wizard_action("reuse")  # R4 protocol fixture only
            self.tick(150)
            self.assertEqual(self.request("CFG")[5:7], ["REUSE", new["revision"]])
            self.assertTrue(self.app.session.ready(self.now))
            self.assertEqual(self.path.read_bytes(), raw)

    def test_four_arrow_keys_drive_paper_axes_with_matching_encoder_counts(self):
        self.connect()
        position = [0, 0]
        for axis, direction in (("A", 1), ("A", -1), ("B", 1), ("B", -1)):
            with self.subTest(axis=axis, direction=direction):
                self.hold_key_event(axis, "<KeyPress>", "2", sign=direction)
                self.drain()
                self.assertEqual(self.request("JOG")[5:7], [axis, str(direction)])
                i = "AB".index(axis)
                pins = self.port.pins
                bridge = pins[3*i:3*i+3]
                self.assertEqual(bridge, (int(direction < 0), int(direction > 0), 80 if i == 0 else 50))
                self.assertEqual(pins[3*(1-i):3*(1-i)+3], (0, 0, 0))
                self.hold_key_event(axis, "<KeyRelease>", "3", sign=direction)
                # Derive quadrature phase from the independently observed bridge pins.
                edge = "+" if bridge[1] else "-"
                self.port.command(f"SIM EDGE_AT 3500 {i} {edge*2}")
                self.tick(500)
                position[i] += 2*direction
                state = self.app.session.last_state
                self.assertEqual(state.raw, tuple(v % 2**32 for v in position))
                self.assertEqual((state.aa, state.ab), (position[0]*2000, round(position[1]*360000/1494)))
                self.assertEqual((state.pa, state.pb), (0, 0))
                self.assertIn(f"{axis} {position[i]} counts", self.app.position.get())

    def test_previous_axis_model_cannot_reuse_or_configure(self):
        original = self.teach()
        self.app.disconnect()
        original["frame"]["model"] = "x2/A-/B+"
        original["sha256"] = profiles.compute_sha256(original)
        expected = profiles.canonical_json_bytes(original)
        self.path.write_bytes(expected)
        self.connect("boot2", raw=(10, 12))
        self.assertTrue(not self.app.wizard.can_reuse(self.app.clock()))
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.tick(150)
        self.assertEqual(self.request_count(b"CFG,"), 0)
        self.assertFalse(self.app.session.ready(self.now))
        self.assertEqual(self.path.read_bytes(), expected)

    def test_r2_reteaching_disk_conflict_preserves_external_bytes(self):
        self.configure_r2(-30, 9)
        before = self.require_idle_after_larger_jog(1)
        replacement = before + b"\n"
        self.path.write_bytes(replacement)
        stops = self.request_count(b"STOP\n")
        self.mark_fixture(a_max=9)
        self.assertEqual(self.request("CFG")[-3], "4")
        self.assertEqual(self.path.read_bytes(), replacement)
        self.assertEqual(self.request_count(b"STOP\n"), stops + 1)
        self.assertFalse(self.app.session.ready(self.now))
        self.assertTrue(self.app.run_button.instate(["disabled"]))

    def test_r2_reteaching_replace_failure_preserves_old_file(self):
        self.configure_r2(-30, 9)
        before = self.require_idle_after_larger_jog(1)
        stops = self.request_count(b"STOP\n")
        with patch("travel_profile.os.replace", side_effect=OSError("simulated disk failure")) as replace:
            self.mark_fixture(a_max=9)
        replace.assert_called_once()
        self.assertEqual(self.request("CFG")[-3], "4")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.request_count(b"STOP\n"), stops + 1)
        self.assertFalse(self.app.session.ready(self.now))
        self.assertTrue(self.app.run_button.instate(["disabled"]))

    def test_a1_measured_coast_enters_new_cfg_and_run(self):
        doc = self.teach(a_plus_coast=2)
        self.assertEqual(doc["guards"][1], 4)
        cfg = self.request("CFG")
        self.assertEqual((cfg[5], cfg[-3]), ("NEW", "4"))
        self.assertTrue(any(b",A,1,80,55,2\n" in frame for frame in self.port.requests))
        self.assertIn("STEP trip=2 off=2 peak=4 final=4 off_us=3000",
                      [row["reason"] for row in self.app.jog_rows])
        self.published = set()
        self.run_experiment(next(iter(EXPERIMENTS)), 1)

    def test_a1_large_coast_leaves_no_inner_frame(self):
        self.connect()
        self.jog("A", 1, coast=3)
        self.assertEqual(self.app.session.observed_guards[1], 5)
        self.mark_fixture(a_max=4)
        self.assertIn("coast margin", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.request_count(b"CFG,"), 0)
        self.assertFalse(self.path.exists())
        self.assertTrue(self.app.run_button.instate(["disabled"]))

    def test_a1_same_boot_reconnect_recovers_missing_guard_direction(self):
        self.connect()
        boot = self.app.session.boot
        generation = self.app.session.generation
        self.jog("A", 1, coast=2)
        self.place(0, 0)
        # Simulate closing and reopening the host handle while the board keeps running.
        with patch.object(self.port, "close"):
            self.app.disconnect()
        self.app.attach(self.port)
        self.tick(200)
        self.assertEqual(self.app.session.boot, boot)
        self.assertGreater(self.app.session.generation, generation)
        for axis, direction in (("A", -1), ("B", -1), ("B", 1)):
            self.jog(axis, direction)
        self.mark_fixture()
        self.assertEqual(self.request("CFG")[-3], "4")
        self.assertEqual(self.request_count(b"CFG,"), 1)
        self.assertEqual(profiles.load(self.path)["guards"][1], 4)
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())

    def reconnect_running_board(self):
        identity, generation = self.app.session.boot, self.app.session.generation
        with patch.object(self.port, "close"):
            self.app.disconnect()
        self.app.attach(self.port)
        self.tick(400)
        self.assertEqual(self.app.session.boot, identity)
        self.assertGreater(self.app.session.generation, generation)

    def test_recalibrate_reopens_old_endpoint_on_same_board(self):
        self.connect()
        self.mark_fixture(a_min=-125, a_max=116, b_min=-130, b_max=130)
        self.assertTrue(self.app.session.ready(self.now))
        before = self.path.read_bytes()
        self.place(116, -87)
        self.tick(375)
        self.reconnect_running_board()
        self.assertTrue(self.app.jog_buttons["A",1].instate(["disabled"]))
        self.app.recalibrate_button.invoke()
        self.tick(100)
        self.assertTrue(all(not btn.instate(["disabled"]) for btn in self.app.jog_buttons.values()),self.diagnostic())
        self.assertEqual(self.port.pins,(0,)*6)
        self.jog("A",1)
        self.assertEqual(self.app.session.last_state.rA,118)
        self.assertEqual(self.app.session.last_state.rB,(-87) % 2**32)
        self.mark_at("AMAX",(118,-87))
        self.assertTrue(self.app.jog_buttons["A",1].instate(["disabled"]))
        self.jog("A",-1)
        self.assertIn("AMAX", self.app.wizard.marks)
        self.assertEqual(self.path.read_bytes(),before)

    def test_recalibrate_active_reference_clears_old_envelope_preserves_reserves(self):
        self.teach(a_plus_coast=2)
        original=self.path.read_bytes()
        self.app.preview_path()
        self.assertTrue(self.app.preview_valid(self.now))
        self.place(30,0)
        self.tick(375)
        self.assertTrue(self.app.jog_buttons["A",1].instate(["disabled"]))
        self.app.recalibrate_button.invoke()
        self.assertFalse(self.app.preview_valid(self.now))
        self.tick(125)
        self.assertIsNone(self.app.wizard.envelope)
        self.assertFalse(self.app.session.edge_raw)
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.assertEqual(self.app.session.observed_guards[1],4)
        self.jog("A",1)
        self.assertEqual(self.path.read_bytes(),original)
        self.mark_fixture(a_max=32)
        self.assertEqual(profiles.load(self.path)["bounds"],[-30,32,-50,50])
        self.assertTrue(self.app.session.ready(self.now),self.diagnostic())

    def test_same_board_reuse_at_shifted_witness_replaces_old_window(self):
        original=self.configure_r2(-50,50)
        before=self.path.read_bytes()
        self.place(-8,3)
        self.tick(375)
        self.reconnect_running_board()
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.tick(125)
        self.assertTrue(self.app.session.ready(self.now),self.diagnostic())
        self.assertEqual(self.app.wizard.anchor,((-8) % 2**32,3))
        self.assertEqual(self.app.wizard.profile,original)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(self.port.pins,(0,)*6)
        self.place(42,3)
        self.tick(375)
        self.assertTrue(self.app.jog_buttons["A",1].instate(["disabled"]))
        self.assertFalse(self.app.jog_buttons["A",-1].instate(["disabled"]))

    def test_a2_paper_uses_permanent_b_witness(self):
        original = self.teach()
        anchor = self.app.wizard.anchor
        before = self.path.read_bytes()
        self.app.wizard.editing = True  # Exercise the legacy R4 PAPER protocol without a GUI button.
        for offset in (25, -3):
            with self.subTest(offset=offset):
                self.mark_at("ZERO", (0, offset))
                self.assertIn("off its neutral witness mark", self.app.status.get() + " " + self.app.diagnostic.get())
                self.assertEqual(self.request_count(b"CFG,"), 1)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertFalse(self.app.session.ready(self.now))
                self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.mark_at("ZERO", (1, 2))
        accepted = profiles.load(self.path)
        self.assertEqual(accepted["zero"], [1, 2])
        self.assertEqual(accepted["bounds"], original["bounds"])
        self.assertEqual(self.app.wizard.anchor, anchor)
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())
        self.assertEqual(self.request("CFG")[5], "PAPER")
        before = self.path.read_bytes()
        self.app.wizard.editing = True  # Exercise the legacy R4 PAPER protocol without a GUI button.
        self.mark_at("ZERO", (1, 4))
        self.assertIn("off its neutral witness mark", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.request_count(b"CFG,"), 2)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.app.session.ready(self.now))

    def test_cold_explicit_recalibration_keeps_current_boot_coast_floor(self):
        original = self.teach()
        before = self.path.read_bytes()
        boot = self.app.session.boot
        self.app.disconnect()
        self.connect("boot2")
        self.assertNotEqual(self.app.session.boot, boot)
        self.tick(300)
        self.app.recalibrate_button.invoke()
        self.tick(100)
        self.assertTrue(all(not button.instate(["disabled"]) for button in
                            (*self.app.jog_buttons.values(), *(self.app.teach_button,))))
        self.app.assembly.set("plotter replacement")
        self.jog("A", 1, coast=2)
        self.mark_fixture(a_max=31, zero=(-28, 0))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn("coast margin", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.request_count(b"CFG,"), 0)
        self.app.cancel_teach_button.invoke()
        self.drain()
        self.tick(325)
        self.mark_fixture(a_max=31)
        self.assertEqual(self.request("CFG")[-3], "4")
        new = profiles.load(self.path)
        self.assertNotEqual(new["revision"], original["revision"])
        self.assertEqual(new["assembly"], "plotter replacement")
        self.assertEqual(new["bounds"], [-30, 31, -50, 50])
        self.assertEqual(new["guards"][1], 4)
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())

    def test_closing_cold_recalibration_preserves_original(self):
        self.teach()
        before = self.path.read_bytes()
        self.app.disconnect()
        self.connect("boot2")
        self.tick(300)
        self.app.recalibrate_button.invoke()
        self.tick(100)
        self.mark_at("AMIN", (30, 0))
        self.assertEqual(self.request_count(b"MARK,"), 1)
        self.assertEqual(self.request_count(b"CFG,"), 0)
        self.app.close()
        self.assertEqual(self.path.read_bytes(), before)

    def run_experiment(self, label, index):
        self.app.select_experiment(label)
        self.assertTrue(self.app.preview_valid(self.now), self.diagnostic())
        self.app.run_button.invoke()
        self.drain()
        for _ in range(600):
            self.tick(25, "FOLLOW")
            if self.app.active_run is None:
                break
        self.assertEqual(self.app.status.get(), "Run complete", self.diagnostic())
        self.assertEqual(self.port.pins, (0,) * 6)
        path = self.evidence / f"experiment-{index}.csv"
        published = set((self.path.parent / "runs").glob("*.csv"))
        new_files = published - self.published
        self.assertEqual(len(new_files), 1, self.diagnostic())
        self.published = published
        shutil.copyfile(new_files.pop(), path)
        rows = read_record(path)
        self.assertEqual(len(CSV_COLUMNS), 30)
        plan = [row for row in rows if row["row_kind"] == "PLAN"]
        self.assertAlmostEqual(float(plan[-1]["plan_x_mm"]), EXPERIMENTS[label][-1][0])
        self.assertAlmostEqual(float(plan[-1]["plan_y_mm"]), EXPERIMENTS[label][-1][1])
        events = [row for row in rows if row["row_kind"] == "EVENT"]
        self.assertEqual((events[-1]["event"], events[-1]["reason"]), ("DONE", ""))
        samples = [row for row in rows if row["row_kind"] == "SAMPLE"]
        self.assertTrue(samples)
        doc, anchor = self.app.wizard.profile, self.app.wizard.anchor
        for row in samples:
            raw = (int(row["raw_a"]), int(row["raw_b"]))
            angles = profiles.shaft_angles(profiles.machine_counts(raw, anchor), doc["zero"])
            x, y = forward(angles, profiles.calibration(doc))
            self.assertAlmostEqual(float(row["actual_x_mm"]), x)
            self.assertAlmostEqual(float(row["actual_y_mm"]), y)
        self.assertEqual(samples[-1]["sample_n"], events[-1]["sample_n"])
        self.assertTrue(trajectory(rows))
        for tag, color in (("plan", BLUE), ("actual", ORANGE)):
            items = self.app.canvas.find_withtag(tag)
            self.assertTrue(items)
            self.assertEqual(self.app.canvas.itemcget(items[0], "fill"), color)
        return path

    def test_teach_run_replay_cold_reuse_and_change_paper(self):
        original = self.teach()
        self.published = set()
        boot = self.app.session.boot
        for index, label in enumerate(EXPERIMENTS, 1):
            path = self.run_experiment(label, index)
            self.tick(75)
        self.app.disconnect()
        self.app.load_csv(path)
        self.assertIsNotNone(self.app.replay, self.app.status.get())
        self.now += 120
        self.app.poll()
        self.assertTrue(self.app.canvas.find_withtag("plan"))
        self.assertTrue(self.app.canvas.find_withtag("actual"))

        self.connect("boot2", raw=(10, 12))
        self.assertNotEqual(self.app.session.boot, boot)
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.drain()
        self.tick(100)
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())
        self.assertEqual(self.app.wizard.anchor, (10, 12))
        self.app.wizard.editing = True  # Exercise the legacy R4 PAPER protocol without a GUI button.
        self.place(11, 14)
        self.tick(100)
        self.app.wizard_action("mark", "ZERO")
        self.drain()
        self.tick(100)
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())
        changed = profiles.load(self.path)
        self.assertEqual(changed["zero"], [1, 2])
        self.assertNotEqual(changed["revision"], original["revision"])
        for field in ("uid", "bounds", "guards", "frame", "tool", "assembly"):
            self.assertEqual(changed[field], original[field])
        self.assertEqual(self.app.wizard.anchor, (10, 12))

    def test_delayed_done_from_previous_stop_generation_is_ignored(self):
        self.teach()
        self.published = set()
        done_frames = []

        def record_done(row):
            if row.startswith(b"DONE,"):
                done_frames.append(row)
            return row

        self.port.filter = record_done
        self.run_experiment(next(iter(EXPERIMENTS)), 1)
        self.assertEqual(len(done_frames), 1)
        self.app.stop()
        self.place(0, 0)
        self.tick(100)
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.drain()
        self.tick(100)
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())
        frame = done_frames[0]
        self.assertEqual(frame.split(b",")[1].decode(), self.app.session.boot)
        self.assertLess(int(frame.split(b",")[2]), self.app.session.generation)
        stop_count = self.request_count(b"STOP\n")
        self.port.log.write(f"> REPLAY {frame!r}\n")
        self.port.inbox.extend(frame)
        self.drain()
        self.assertEqual(self.request_count(b"STOP\n"), stop_count, self.diagnostic())
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())

    def test_bad_slot_keeps_mark_and_run_disabled(self):
        self.path.write_bytes(b'{"schema":2')
        self.connect()
        self.assertIsNone(self.app.wizard.path)
        self.assertTrue(self.app.teach_button.instate(["disabled"]))
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.assertEqual(self.path.read_bytes(), b'{"schema":2')

    def test_wrong_uid_refuses_reuse(self):
        profiles.save(profiles.build_profile("E" * 32, "plotter", "PEN", (-30, 30, -50, 50)),
                      self.path)
        before = self.path.read_bytes()
        self.connect()
        self.assertIn("UID", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertTrue(not self.app.wizard.can_reuse(self.app.clock()))
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.assertEqual(self.request_count(b"CFG,"), 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_paper_disk_conflict_preserves_external_bytes(self):
        self.teach()
        self.app.wizard.editing = True  # Exercise the legacy R4 PAPER protocol without a GUI button.
        self.place(1, 2)
        self.tick(100)
        replacement = self.path.read_bytes() + b"\n"
        self.path.write_bytes(replacement)
        stop_count = self.request_count(b"STOP\n")
        self.app.wizard_action("mark", "ZERO")
        self.drain()
        self.tick(150)
        self.assertEqual(self.request("CFG")[5], "PAPER")
        self.assertEqual(self.request_count(b"STOP\n"), stop_count + 1, self.diagnostic())
        self.assertEqual(self.path.read_bytes(), replacement)
        self.assertFalse(self.app.session.ready(self.now))
        self.assertEqual(self.port.pins, (0,) * 6)

    def test_failed_atomic_paper_replace_preserves_profile(self):
        self.teach()
        before = self.path.read_bytes()
        self.app.wizard.editing = True  # Exercise the legacy R4 PAPER protocol without a GUI button.
        self.place(1, 2)
        self.tick(100)
        self.app.wizard_action("mark", "ZERO")
        with patch("travel_profile.os.replace", side_effect=OSError("simulated disk failure")) as replace:
            self.drain()
            self.tick(150)
        replace.assert_called_once()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.request_count(b"STOP\n"), 2)
        self.assertFalse(self.app.session.ready(self.now))
        self.assertEqual(self.port.pins, (0,) * 6)

    def test_round_trip_epoch_invalidates_mark(self):
        self.connect()
        self.start_teaching()
        self.app.teach_button.invoke()
        before = self.app.session.last_state
        self.port.command("SIM EDGE 0 +-")
        self.dialog_button("Confirm mark").invoke()
        self.drain()
        self.assertEqual(self.request("MARK")[4], str(before.e))
        self.assertIn("STALE", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertFalse(self.app.wizard.marks)
        self.assertEqual(self.port.pins, (0,) * 6)
        self.tick(100)
        self.assertEqual(self.app.session.last_state.raw, before.raw)
        self.assertGreater(self.app.session.last_state.e, before.e)

    def hold_press(self, axis, *, mouse=True, sign=1, known_end=True):
        kind = axis + ("MAX" if sign > 0 else "MIN")
        if known_end and not self.app.wizard.envelope and kind not in self.app.wizard.edge_raw:
            start = self.app.session.last_state.raw
            self.mark_at(kind, (sign*100,0) if axis == "A" else (0,sign*50))
            self.place(*start)
            self.tick(75)
            self.assertIn(kind, self.app.wizard.edge_raw)
        button = self.app.jog_buttons[axis, sign]
        if mouse:
            self.root.tk.call(button.bind("<ButtonPress-1>").split("[", 1)[1].split()[0],
                              *self.mouse_substitutions(button))
        else:
            self.hold_key_event(axis, "<KeyPress>", "2", sign=sign)
        self.drain()

    @staticmethod
    def mouse_substitutions(button):
        # Invoke the registered Tcl callback with Tk's event substitutions while withdrawn.
        return (*(["0"] * 14), str(button), "4", "0", "0", "0")

    def complete_held_step(self, axis, *, edges=None, coast=0, sign=1):
        index = "AB".index(axis)
        edge = "+" if sign > 0 else "-"
        if edges is None:
            edges = int(self.request("JOG")[9])
        if edges:
            self.port.command(f"SIM EDGE_AT 3000 {index} {edge * edges}")
        if coast:
            self.port.command(f"SIM EDGE_AT 6000 {index} {edge * coast}")
        count = self.request_count(b"JOG,")
        for _ in range(15):
            self.tick(25)
            if self.request_count(b"JOG,") > count:
                break

    def hold_key_event(self, axis, binding, event_type, *, sign=1):
        # A withdrawn root cannot acquire keyboard focus for event_generate.
        command = self.root.bind(binding).split("[", 1)[1].split()[0]
        fields = list(self.mouse_substitutions(self.root))
        fields[12] = {("A",1): "Up", ("A",-1): "Down", ("B",1): "Right", ("B",-1): "Left"}[axis,sign]
        fields[15] = event_type
        self.root.tk.call(command, *fields)

    def release_hold(self, axis, *, mouse, sign=1):
        if mouse:
            button = self.app.jog_buttons[axis, sign]
            self.assertTrue(button.instate(["disabled"]))
            button.event_generate("<ButtonRelease-1>")
        else:
            self.hold_key_event(axis, "<KeyRelease>", "3", sign=sign)
        self.assertIsNone(self.app.held_jog)

    def check_continuous_hold(self, axis, pulse, *, mouse, sign=1):
        self.connect()
        self.app.count_selectors["A"].current(0)
        coast = 2 if axis == "A" else 0
        count = 0
        if coast:
            self.hold_press(axis, mouse=mouse, sign=sign)
            self.complete_held_step(axis, coast=coast, sign=sign)
            self.assertEqual(self.request_count(b"JOG,"), 1)
            self.assertIsNone(self.app.held_jog)
            self.assertEqual(self.app.session.observed_guards[int(sign > 0)], 4)
            self.assertIn("Release and press again", self.app.status.get() + " " + self.app.diagnostic.get())
            if not mouse:
                self.release_hold(axis, mouse=False, sign=sign)
            self.tick(500)
            self.assertEqual(self.request_count(b"JOG,"), 1)
            count = 1
        self.hold_press(axis, mouse=mouse, sign=sign)
        for step in range(1, 11):
            self.assertEqual(self.request_count(b"JOG,"), count + step, self.diagnostic())
            self.assertEqual(self.request("JOG")[5:], [axis, str(sign), *pulse])
            self.assertEqual(sum(row["event"] == "JOG" for row in self.app.jog_rows), count + step - 1)
            if step == 10:
                self.release_hold(axis, mouse=mouse, sign=sign)
            self.complete_held_step(axis, coast=coast, sign=sign)
        self.tick(500)
        self.assertEqual(self.request_count(b"JOG,"), count + 10)
        self.assertEqual(self.port.pins, (0,) * 6)
        self.assertEqual(self.app.session.last_state.raw,
                         ((sign*44) % 2**32, 0) if axis == "A" else (0, (sign*20) % 2**32))

    def test_hold_mouse_a_ten_steps(self):
        self.check_continuous_hold("A", ("80", "55", "2"), mouse=True)

    def test_hold_key_b_ten_steps(self):
        self.check_continuous_hold("B", ("50", "55", "2"), mouse=False)

    def test_hold_key_a_ten_steps(self):
        self.check_continuous_hold("A", ("80", "55", "2"), mouse=False)

    def test_hold_mouse_b_ten_steps(self):
        self.check_continuous_hold("B", ("50", "55", "2"), mouse=True)

    def test_hold_mouse_a_minus_ten_steps(self):
        self.check_continuous_hold("A", ("80", "55", "2"), mouse=True, sign=-1)

    def manual_step(self, axis, sign, edges):
        before = self.request_count(b"JOG,")
        self.press_jog(axis, sign)
        self.drain()
        self.assertEqual(self.request_count(b"JOG,"),before+1, self.diagnostic())
        self.complete_held_step(axis,edges=edges,sign=sign)
        self.tick(125)

    def test_first_endpoint_exit_then_hold_towards_unmarked_end(self):
        self.connect()
        self.app.count_selectors["A"].current(0)
        for _ in range(13):
            self.manual_step("A",1,2)
        self.mark_at("AMAX",(26,0))
        for _ in range(2):
            self.hold_press("A",sign=-1,known_end=False)
            self.assertIsNone(self.app.held_jog)
            self.assertEqual(self.request("JOG")[5:],["A","-1","80","55","2"])
            self.complete_held_step("A",sign=-1)
            self.tick(125)
        self.assertFalse(self.app.wizard.outside())
        self.assertNotIn("AMIN", self.app.wizard.edge_raw)
        start = self.request_count(b"JOG,")
        self.hold_press("A",sign=-1,known_end=False)
        self.assertIsNotNone(self.app.held_jog)
        self.complete_held_step("A",sign=-1)
        self.release_hold("A",mouse=True,sign=-1)
        self.complete_held_step("A",sign=-1)
        self.tick(200)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request_count(b"JOG,"),start+2)
        self.assertEqual(self.app.session.last_state.rA,18)
        self.assertEqual(self.port.pins,(0,)*6)

    def test_unknown_direction_assembly_change_interrupts_held_step(self):
        self.connect()
        self.hold_press("A",known_end=False)
        self.assertIsNotNone(self.app.held_jog)
        self.app.assembly.set("changed")
        self.tick(500)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request_count(b"JOG,"),1)
        self.assertEqual(self.port.pins,(0,)*6)

    def test_mark_confirmation_cancel_and_moved_snapshot(self):
        self.connect()
        self.place(1,0)
        self.tick(75)
        self.start_teaching()
        for action in ("cancel","move","confirm"):
            self.app.teach_button.invoke()
            self.assertEqual(self.request_count(b"MARK,"),0)
            self.assertIn("Current A 1 counts", self.app.mark_dialog.winfo_children()[0].cget("text"))
            if action == "cancel":
                self.dialog_button("Cancel").invoke()
            elif action == "move":
                self.port.command("SIM EDGE 0 +-")
                self.tick(75)
                self.dialog_button("Confirm mark").invoke()
                self.assertIn("Confirm the limit again", self.app.status.get() + " " + self.app.diagnostic.get())
            else:
                self.dialog_button("Confirm mark").invoke()
            self.drain()
        self.assertEqual(self.request_count(b"MARK,"),1)
        self.assertIn("AMIN",self.app.wizard.edge_raw)
        self.assertEqual(self.port.writes,(0,0))

    def test_first_mark_outward_rejected_inward_one_direct_step(self):
        self.connect()
        self.mark_at("AMAX",(1,0))
        self.app.jog_buttons["A",1].invoke()
        self.assertEqual(self.request_count(b"JOG,"),0)
        self.app.count_selectors["A"].current(2)
        self.hold_press("A",sign=-1,known_end=False)
        self.assertIsNone(self.app.mark_dialog)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request("JOG")[5:],["A","-1","80","55","2"])
        self.complete_held_step("A",sign=-1,coast=4)
        self.assertEqual(self.app.session.observed_guards,(6,3,12,12))
        self.assertIn("AMAX",self.app.wizard.marks)
        self.assertIn("Coast recorded", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.port.pins,(0,)*6)

    def test_wide_timer_preserves_mark_and_learns_from_trip(self):
        self.connect()
        self.mark_at("AMAX",(1,0))
        self.app.jog_buttons["A",-1].invoke()
        self.assertIsNone(self.app.mark_dialog)
        self.drain()
        self.port.command("SIM EDGE_AT 3000 0 -")
        self.port.command("SIM WAIT 35")
        self.port.command("SIM EDGE_AT 1000 0 ----")
        self.tick(350)
        self.assertIn("TIMER", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.app.session.observed_guards[:2],(6,3))
        self.assertIn("AMAX",self.app.wizard.marks)
        self.assertEqual(self.request_count(b"JOG,"),1)

    def test_a_minus_step_ten_learns_e9_and_cancels_hold(self):
        self.connect()
        self.mark_at("AMIN", (-100, 0))
        self.place(0, 0)
        self.tick(100)
        self.app.count_selectors["A"].current(1)
        for _ in range(2):
            self.manual_step("A", -1, 5)
        self.app.count_selectors["A"].current(2)
        for _ in range(2):
            self.press_jog("A", -1)
            self.assertEqual(self.request("JOG")[9:], ["10"])
            self.complete_held_step("A", sign=-1)
            self.tick(200)
        self.hold_press("A", sign=-1)
        self.assertIsNotNone(self.app.held_jog)
        self.complete_held_step("A", sign=-1, coast=9)
        self.tick(500)
        self.assertEqual(self.request_count(b"JOG,"), 5)
        self.assertEqual(self.app.session.observed_guards[:2], (11, 3))
        self.assertIsNone(self.app.held_jog)
        self.assertIsNone(self.app.session.last_state.fault)
        self.assertIn("peak -19 / settled -19", self.app.diagnostic.get())
        self.assertIn("Release and press again", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.port.pins, (0,) * 6)

    def test_wide_ready_growth_blocks_old_run_and_preserves_archive(self):
        original = self.configure_r2(-30,30)
        old = self.path.read_bytes()
        self.app.count_selectors["A"].current(0)
        self.hold_press("A",sign=-1)
        self.complete_held_step("A",sign=-1,coast=8)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request_count(b"JOG,"),1)
        self.assertEqual(self.app.session.observed_guards[:2],(10,3))
        self.assertIn(("A",-1),self.app.session.exceeded_guard_directions)
        self.assertFalse(self.app.session.ready(self.now))
        self.assertEqual(self.app.session.last_state.mode,"IDLE")
        self.assertEqual(self.path.read_bytes(),old)
        self.assertEqual(self.port.pins,(0,)*6)
        session = self.app.session
        q = int(self.request("JOG")[3])+1
        self.expect_direct_replies([(f"CLEAR,{session.boot},{session.generation},{q},{session.last_state.e},{original['revision']},1",
                                     f"ERR,{session.boot},{session.generation},{q},CLEAR,CONFIG")])

    def check_missing_hard_probe(self, reverse):
        self.connect()
        self.mark_at("AMAX",(30,0))
        self.place(0,0)
        self.tick(100)
        self.app.count_selectors["A"].current(0)
        self.app.jog_buttons["A",1].invoke()
        self.drain()
        self.port.filter = lambda row: b"" if row.startswith(b"DIAG,") else row
        self.port.command("SIM EDGE_AT 2000 0 -" if reverse else "SIM EDGE_AT 2000 0 ++")
        if not reverse:
            self.port.command("SIM EDGE_AT 1000 0 ++++++++++++++++")
        self.tick(3200)
        self.assertEqual(self.app.session.last_state.fault,"REVERSE" if reverse else "COAST")
        self.assertIn("Jog diagnostics missing",self.app.diagnostic.get())
        self.assertTrue(any(row["event"]=="DIAG_MISSING" for row in self.app.jog_rows))
        self.assertEqual((self.request_count(b"JOG,"),self.request_count(b"UNFAULT,")),(1,0))
        self.assertEqual(self.port.pins,(0,)*6)

    def test_dropped_coast_diagnostic_keeps_outputs_zero(self):
        self.check_missing_hard_probe(False)

    def test_dropped_reverse_diagnostic_keeps_outputs_zero(self):
        self.check_missing_hard_probe(True)

    def test_hard_coast_reports_original_operation_after_stop(self):
        self.connect()
        self.mark_at("AMAX",(0,0))
        self.app.jog_buttons["A",-1].invoke()
        self.assertIsNone(self.app.mark_dialog)
        self.drain()
        self.port.command("SIM EDGE_AT 2000 0 --")
        self.port.command("SIM EDGE_AT 1000 0 ----------------")
        self.tick(25)
        self.port.command("SIM EDGE_AT 2000 0 --")
        self.tick(350)
        self.assertIn("COAST/STEP",self.app.diagnostic.get())
        self.assertIn("trip -2 / off -2",self.app.diagnostic.get())
        self.assertIn("window end -20",self.app.diagnostic.get())
        sample = next(r for r in self.app.jog_rows if r["event"]=="DIAG")
        self.assertIn("sample=window_end", sample["reason"])
        csv_path = self.evidence / "coast.csv"
        self.app.export_csv(csv_path)
        self.assertIn("cut=STEP trip=-2 off=-2 sample=window_end", csv_path.read_text(encoding="utf-8"))
        self.assertLess(sample["gen"],self.app.session.generation)
        self.assertEqual(self.port.pins,(0,)*6)

    def test_axis_key_interrupts_return_without_queued_step(self):
        self.connect()
        self.app.count_selectors["A"].current(0)
        for _ in range(10):
            self.manual_step("A",1,2)
        self.hold_press("A",sign=-1,known_end=False)
        self.assertIsNotNone(self.app.held_jog)
        n = self.request_count(b"JOG,")
        self.hold_key_event("B","<KeyPress>","2")
        self.assertIsNone(self.app.held_jog)
        self.complete_held_step("A",sign=-1)
        self.tick(500)
        self.assertEqual(self.request_count(b"JOG,"),n)
        self.assertIsNone(self.app.held_jog)

    def test_first_unmarked_long_hold_has_one_step_in_flight_until_release(self):
        self.connect()
        for axis, count in (("A", 10), ("B", 20)):
            self.app.count_selectors[axis].current(2)
            self.tick(100)
            start = self.request_count(b"JOG,")
            self.hold_press(axis, known_end=False)
            for index in range(3):
                self.assertIsNone(self.app.mark_dialog)
                self.assertEqual(self.request_count(b"JOG,"),start+index+1)
                self.assertEqual(self.request("JOG")[9:], [str(count)])
                if index==2:
                    self.release_hold(axis,mouse=True)
                self.complete_held_step(axis)
            self.tick(500)
            self.assertIsNone(self.app.held_jog)
            self.assertEqual(self.request_count(b"JOG,"),start+3)
            self.assertEqual(self.port.pins,(0,)*6)

    def test_first_long_negative_step_stops_on_timer(self):
        self.connect()
        for axis, step in (("A",10),("B",20)):
            self.app.count_selectors[axis].current(2)
            self.tick(100)
            self.hold_press(axis,sign=-1,known_end=False)
            self.assertIsNotNone(self.app.held_jog)
            self.assertIsNone(self.app.mark_dialog)
            count=self.request_count(b"JOG,")
            index="AB".index(axis)
            edge="-"
            # Advance within each progress watchdog until the absolute deadline.
            for _ in range(4):
                self.port.command(f"SIM EDGE_AT 25000 {index} {edge}")
            self.tick(500)
            self.assertEqual(count,self.request_count(b"JOG,"))
            self.assertIsNone(self.app.held_jog)
            self.assertIn("TIMER", self.app.status.get() + " " + self.app.diagnostic.get())
            self.assertEqual(self.port.pins,(0,)*6)

    def test_b20_clearance_hint_follows_each_direction_after_two_stable_steps(self):
        self.connect()
        self.app.count_selectors["B"].current(2)
        self.tick(75)
        for _ in range(2):
            self.manual_step("B",1,20)
            self.tick(75)
        self.assertIn("B− at least 54 counts", self.app.jog_hint.cget("text"))
        self.assertIn("B+ at least 42 counts", self.app.jog_hint.cget("text"))
        self.assertEqual(self.request_count(b"JOG,"),2)

    def test_b20_field_coast_preserves_archive_and_revokes_ready(self):
        self.connect()
        self.mark_fixture(b_min=-100,b_max=100)
        original = self.path.read_bytes()
        self.assertTrue(self.app.session.ready(self.now))
        self.app.count_selectors["B"].current(2)
        self.tick(75)
        self.assertIn("B+ at least 54 counts", self.app.jog_hint.cget("text"))
        self.hold_press("B",known_end=False)
        self.port.command("SIM EDGE_AT 10881 1 +")
        self.port.command("SIM EDGE_AT 32595 1 " + "+"*18)
        self.port.command("SIM EDGE_AT 30000 1 +")
        self.assertEqual(self.port.pins,(0,)*6)
        self.port.command("SIM EDGE_AT 1000 1 " + "+"*11)
        self.tick(600)
        self.assertEqual(self.request_count(b"JOG,"),1)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.app.session.observed_guards,(3,3,12,13))
        self.assertEqual(self.app.session.exceeded_guard_directions,{("B",1)})
        self.assertEqual(self.app.session.last_state.mode,"IDLE")
        self.assertIsNone(self.app.session.last_state.fault)
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.assertEqual(self.app.session.last_state.raw,(0,31))
        self.assertIn("10881",self.app.diagnostic.get())
        self.assertIn("73476",self.app.diagnostic.get())
        self.assertEqual(self.path.read_bytes(),original)
        self.app.teach_button.invoke()
        self.drain()
        self.tick(100)
        self.assertTrue(self.app.session.ready(self.now),self.diagnostic())
        saved = profiles.load(self.path)
        self.assertEqual(saved["guards"],[3,3,12,13])
        self.assertEqual(profiles.inner_bounds(saved)[1],(-88,87))

    def test_b_counts_selector_and_protected_retreat(self):
        self.connect()
        self.assertEqual(tuple(map(int,self.app.count_selectors["B"]["values"])),(2,5,20))
        self.mark_at("BMAX",(0,40))
        self.place(0,23)
        self.tick(100)
        self.app.count_selectors["B"].current(1)
        self.manual_step("B",1,5)
        self.assertEqual(self.request("JOG")[5:],["B","1","50","65","5"])
        self.assertTrue(self.app.jog_buttons["B",1].instate(["disabled"]))
        self.place(0,40)
        self.tick(100)
        self.manual_step("B",-1,1)
        self.assertEqual(self.request("JOG")[5:],["B","-1","50","45","1"])
        self.assertEqual(self.app.counts("B"),2)

    def test_hold_key_b_minus_ten_steps(self):
        self.check_continuous_hold("B", ("50", "55", "2"), mouse=False, sign=-1)

    def check_hold_cancel(self, condition):
        self.connect()
        self.app.count_selectors["A"].current(0)
        self.hold_press("A")
        self.assertIsNotNone(self.app.held_jog)
        button = self.app.jog_buttons["A", 1]
        self.assertTrue(button.instate(["disabled"]))
        if condition == "release":
            button.event_generate("<ButtonRelease-1>")
            self.hold_press("A")  # Debounce overlapping short clicks.
        elif condition == "leave":
            button.event_generate("<Leave>")
        elif condition == "focus":
            button.event_generate("<FocusOut>")
        elif condition == "stop":
            self.app.stop()
        elif condition in ("margin", "endpoint"):
            self.app.wizard.edge_raw["AMAX"] = ((6 if condition == "margin" else 2), 0)
        self.complete_held_step("A", edges={"timer": 1, "fault": 0, "stop": 0}.get(condition),
                                coast={"reserve": 2, "overrun": 16}.get(condition, 0))
        self.tick(500)
        self.assertEqual(self.request_count(b"JOG,"), 1, self.diagnostic())
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.port.pins, (0,) * 6)
        if condition in ("timer", "reserve"):
            rows = [row["reason"] for row in self.app.jog_rows if row["event"] == "JOG"]
            self.assertTrue(rows[0].startswith("TIMER" if condition == "timer" else "STEP"))
        if condition == "reserve":
            self.assertGreater(self.app.session.observed_guards[1], profiles.DEFAULT_GUARDS[1])
        if condition == "fault":
            self.assertEqual(self.app.session.last_state.mode, "FAULT")

    def test_manual_hold_stops_on_inconsistent_settled_displacement(self):
        self.connect()
        def wrong_final(row):
            if row.startswith(b"OK,JOG,"):
                fields = row.split(b",")
                fields[11] = b"1"  # Raw counters actually advanced two.
                return b",".join(fields)
            return row
        self.hold_press("B",known_end=False)
        self.port.filter = wrong_final
        self.complete_held_step("B")
        self.tick(500)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request_count(b"JOG,"),1)
        self.assertIn("displacement differs from the jog reply", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.port.pins,(0,)*6)

    def test_hold_waits_for_fresh_zero_state(self):
        self.connect()
        self.hold_press("B", mouse=False)
        self.port.filter = lambda row: b"" if row.startswith(b"STATE,") else row
        self.complete_held_step("B")
        self.assertEqual(self.request_count(b"JOG,"), 1)
        self.assertTrue(self.app.held_jog.acknowledged)
        self.port.filter = lambda row: row
        self.tick(75)
        self.assertEqual(self.request_count(b"JOG,"), 2)
        self.app.stop()
        self.drain()

    def test_hold_release_and_fast_click(self):
        self.check_hold_cancel("release")

    def check_post_ack_position(self, change_epoch):
        self.connect()
        self.hold_press("B")
        self.port.filter = lambda row: b"" if row.startswith(b"STATE,") else row
        self.complete_held_step("B")
        self.assertTrue(self.app.held_jog.acknowledged)
        if change_epoch:
            self.place(0, 3)
            self.place(0, 2)  # Two edges, back at the same coordinate.
            self.port.filter = lambda row: row
        else:
            def wrong_raw(row):
                if row.startswith(b"STATE,"):
                    fields = row.split(b",")
                    fields[8] = b"3"
                    return b",".join(fields)
                return row
            self.port.filter = wrong_raw
        self.tick(100)
        self.port.filter = lambda row: row
        self.tick(300)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request_count(b"JOG,"), 1)

    def test_hold_cancels_on_new_epoch_even_after_round_trip(self):
        self.check_post_ack_position(True)

    def test_hold_cancels_on_wrong_raw_with_same_epoch(self):
        self.check_post_ack_position(False)

    def test_hold_queued_release_wins_over_fresh_state(self):
        self.connect()
        self.hold_press("B")
        self.port.filter = lambda row: b"" if row.startswith(b"STATE,") else row
        self.complete_held_step("B")
        self.assertTrue(self.app.held_jog.acknowledged)
        self.port.filter = lambda row: row
        self.port.command("SIM WAIT 50")
        self.now += .05
        self.app.jog_buttons["B",1].event_generate("<ButtonRelease-1>", when="tail")
        while self.port.in_waiting:
            self.app.poll()
        self.root.update()
        self.tick(150)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request_count(b"JOG,"), 1)

    def test_release_before_unmarked_step_finishes_blocks_next(self):
        self.connect()
        self.mark_at("BMIN", (0,-30))
        self.place(0,0)
        self.tick(75)
        self.hold_press("B", known_end=False)
        self.release_hold("B",mouse=True)
        self.complete_held_step("B")
        self.tick(250)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request_count(b"JOG,"), 1)

    def test_focus_loss_key_autorepeat_cannot_restart_motion(self):
        self.connect()
        self.hold_press("B", mouse=False)
        with patch.object(self.root, "focus_displayof", return_value=None):
            self.app.focus_out(None)
        self.complete_held_step("B")
        self.tick(500)
        self.hold_key_event("B", "<KeyPress>", "2")
        self.assertEqual(self.request_count(b"JOG,"), 1)
        self.release_hold("B", mouse=False)
        self.hold_key_event("B", "<KeyPress>", "2")
        self.assertEqual(self.request_count(b"JOG,"), 2)

    def test_hold_mouse_leave(self):
        self.check_hold_cancel("leave")

    def test_hold_focus_out(self):
        self.check_hold_cancel("focus")

    def test_hold_timer(self):
        self.check_hold_cancel("timer")

    def test_hold_reserve_increase(self):
        self.check_hold_cancel("reserve")

    def test_hold_overrun(self):
        self.check_hold_cancel("overrun")
        self.assertIn("COAST", self.app.status.get() + " " + self.app.diagnostic.get())

    def test_hold_guard_exceeded(self):
        self.configure_r2(-30, 30)
        self.app.count_selectors["A"].current(0)
        before = self.request_count(b"JOG,")
        self.hold_press("A")
        self.complete_held_step("A", coast=2)
        self.tick(500)
        self.assertIn(("A", 1), self.app.session.exceeded_guard_directions)
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request_count(b"JOG,"), before + 1)

    def test_hold_normalized_overrun_reply(self):
        self.connect()
        self.app.count_selectors["A"].current(0)
        self.hold_press("A")

        def excess_peak(row):
            if row.startswith(b"OK,JOG,"):
                fields = row.split(b",")
                fields[10] = b"6"  # Test the host threshold even if firmware normally faults first.
                return b",".join(fields)
            return row

        self.port.filter = excess_peak
        self.complete_held_step("A")
        self.tick(500)
        self.assertEqual(self.request_count(b"JOG,"), 1)
        self.assertIsNone(self.app.held_jog)
        self.assertIn("Coast recorded", self.app.status.get() + " " + self.app.diagnostic.get())

    def test_hold_duplicate_ack_does_not_advance(self):
        self.connect()
        self.hold_press("B", mouse=False)
        replies = []

        def duplicate_ack(row):
            if row.startswith(b"OK,JOG,"):
                replies.append(row)
                return row * 2
            return row

        self.port.filter = duplicate_ack
        self.complete_held_step("B")
        self.assertEqual(self.request_count(b"JOG,"), 2)
        self.assertFalse(self.app.held_jog.acknowledged)
        self.port.inbox.extend(replies[0])
        self.drain()
        self.assertEqual(self.request_count(b"JOG,"), 2)
        self.assertFalse(self.app.held_jog.acknowledged)
        self.release_hold("B", mouse=False)
        self.complete_held_step("B")
        self.tick(500)
        self.assertEqual(self.request_count(b"JOG,"), 2)

    def test_hold_link_loss(self):
        self.connect()
        self.hold_press("A")
        self.port.filter = lambda row: b""
        self.complete_held_step("A")
        self.tick(2500)
        self.assertIsNone(self.app.held_jog)
        self.port.filter = lambda row: row
        self.tick(500)
        self.assertEqual(self.request_count(b"JOG,"), 1)

    def test_hold_direction_margin(self):
        self.check_hold_cancel("margin")

    def test_hold_known_endpoint(self):
        self.check_hold_cancel("endpoint")

    def test_hold_stop(self):
        self.check_hold_cancel("stop")

    def test_hold_fault(self):
        self.check_hold_cancel("fault")

    def test_key_repeat_does_not_queue_pulses(self):
        self.connect()
        self.app.key_jog("Up", ("A", 1))
        for _ in range(8):
            self.app.key_jog("Up", ("A", 1))
        event = tk.Event()
        event.keysym, event.widget = "Up", self.root
        self.app.key_release(event)
        self.drain()
        self.port.command("SIM EDGE 0 +")
        self.tick(600)
        self.assertEqual(self.request_count(b"JOG,"), 1)
        self.assertEqual(self.port.writes, (1, 0))
        self.assertEqual(self.port.pins, (0,) * 6)

    def test_quiet_idle_and_late_feedback_clear_without_motor_restart(self):
        self.connect()
        requests = tuple(self.port.requests)
        self.tick(2200)
        self.assertEqual(tuple(self.port.requests), requests)
        self.app.count_selectors["B"].current(0)
        self.app.jog_buttons["B", 1].invoke()
        self.drain()
        jog = self.request("JOG")
        self.assertEqual(jog[5:], ["B", "1", "50", "55", "2"])
        self.port.command("SIM WAIT 45")
        self.port.command("SIM EDGE_AT 2000 1 +")
        self.tick(475)
        state = self.app.session.last_state
        self.assertEqual((state.mode, state.fault), ("FAULT", "NO_FEEDBACK"))
        diagnostics = [r for r in self.app.jog_rows if r["event"] == "DIAG"]
        self.assertEqual([(r["gen"], r["op_q"]) for r in diagnostics], [(int(jog[2]), int(jog[3]))])
        self.assertIn("first_us=47000 off_us=45000", diagnostics[0]["reason"])
        self.assertIn("B axis · 50 PWM / 55 ms", self.app.diagnostic.get())
        self.assertLess(int(jog[2]), self.app.session.generation)
        self.app.preview_path()
        self.assertEqual(self.app.status.get(), "Fault · Keep drives off")
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        before = self.port.writes
        self.assertFalse(self.app.clear_fault_button.instate(["disabled"]), self.diagnostic())
        self.app.clear_fault_button.invoke()
        self.tick(200)
        self.assertEqual(self.request_count(b"UNFAULT,"), 1)
        self.assertEqual(self.port.writes, before)
        self.assertEqual(self.port.pins, (0,) * 6)
        self.assertEqual(self.app.session.last_state.mode, "IDLE")
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.assertFalse(self.path.exists())
        self.assertEqual(self.app.count_selectors["A"].current(), 0)
        self.jog("B", -1)
        self.assertEqual(self.request("JOG")[5:], ["B", "-1", "50", "55", "2"])
        self.assertEqual(self.request_count(b"PING,"), 0)

    def test_manual_high_preset_from_gui_to_board_and_reconnect_default(self):
        self.connect()
        for axis,sign,ms in (("A",-1,70),("B",1,65)):
            self.app.count_selectors[axis].current(1)
            self.jog(axis,sign)
            self.assertEqual(self.request("JOG")[7:10],[str(80 if axis=="A" else 50),str(ms),"5"])
        self.app.disconnect()
        self.connect("boot2")
        self.assertEqual([self.app.counts(ax) for ax in "AB"],[2,2])
        self.jog("A",1)
        self.assertEqual(self.request("JOG")[7:],["80","55","2"])

    def test_raw_explicit_insufficient_clearance_is_rejected(self):
        self.connect()
        state = self.app.session.last_state
        boot, gen, epoch = state.b, state.g, state.e
        self.expect_direct_replies([
            (f"JOG,{boot},{gen},1,{epoch},A,-1,80,55,2,18",
             f"ERR,{boot},{gen},1,JOG,LIMIT"),
            (f"JOG,{boot},{gen},2,{epoch},A,1,80,55,2,18",
             f"ERR,{boot},{gen},2,JOG,LIMIT"),
        ])
        self.assertEqual(self.port.writes, (0, 0))
        self.assertEqual(self.port.pins, (0,) * 6)

    def test_default_a_two_both_a_directions_stop_at_second_edge_then_rebound(self):
        self.connect()
        self.app.count_selectors["A"].current(0)
        self.assertEqual(self.app.counts("A"), 2)
        self.tick(75)
        self.assertEqual(self.request_count(b"JOG,"), 0)
        for sign, edge, rebound, end_raw in ((-1,"-","+",2**32-1), (1,"+","-",0)):
            self.press_jog("A", sign)
            self.drain()
            self.assertEqual(self.request("JOG")[5:], ["A",str(sign),"80","55","2"])
            self.port.command(f"SIM EDGE_AT 17781 0 {edge}")
            self.assertEqual(self.port.pins[2], 80)
            self.port.command(f"SIM EDGE_AT 15000 0 {edge}")
            self.assertEqual(self.port.pins, (0,)*6)
            self.port.command(f"SIM EDGE_AT 1000 0 {rebound}")
            self.tick(350)
            self.assertEqual(self.app.session.last_state.raw, (end_raw,0))
            self.assertIn(f"peak {2*sign:+d} / settled {sign:+d}", self.app.diagnostic.get())
        for sign in (-1, 1):
            self.jog("B", sign)
            self.assertEqual(self.request("JOG")[5:], ["B",str(sign),"50","55","2"])

    def test_timer_irq_at_55_ms_keeps_gui_online_and_stops_hold(self):
        self.connect()
        self.hold_press("A",known_end=False)
        self.port.command("SIM EDGE_AT 26406 0 +")
        self.port.command("SIM EDGE_AT 28594 0 +")
        self.tick(350)
        self.assertIn("TIMER", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertIn("cutoff 55000",self.app.diagnostic.get())
        self.assertIsNone(self.app.held_jog)
        self.assertEqual(self.request_count(b"JOG,"),1)
        self.assertEqual(self.app.session.last_state.mode,"IDLE")
        self.assertEqual(self.port.pins,(0,)*6)

    def test_pen_single_point_and_square_with_encoder_handoff(self):
        self.connect()
        self.mark_fixture(b_min=-128, b_max=328, zero=(0,100))
        self.published = set()
        for index, label in enumerate(EXPERIMENTS, 1):
            # Rebound at A cut in the single-point run; independent D10 transition on the square.
            self.port.command("SIM INJECT COAST_OFF 0 0 " + ("-" if index == 1 else "~") + " 1")
            self.run_experiment(label, index)
            self.tick(75)
        self.assertEqual(self.request_count(b"RUN,"), 2)

    def test_operator_sizes_on_field_geometry_finish_with_english_csv(self):
        uid = "00112233445566778899AABBCCDDEEFF"
        doc = profiles.build_profile(uid, "plotter", "PEN", (-132,147,-171,175),
                                     guards=(12,12,12,13))
        profiles.save(doc, self.path)
        self.connect(raw=(0,100))
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.tick(150)
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())
        for side, slots in ((30,80), (40,109)):
            if side == 40:
                self.app.square_button.invoke()
            else:
                self.app.select_square(side)
            self.root.update_idletasks()
            self.assertTrue(self.app.preview_valid(self.now), self.diagnostic())
            self.assertEqual(self.request_count(b"RUN,"), int(side==40))
            self.assertEqual(len(self.app.preview[2]), slots)
            self.app.run_button.invoke()
            self.drain()
            for _ in range(800):
                self.port.command("SIM FOLLOW 150")
                self.now += .15
                self.drain()
                if self.app.active_run is None:
                    break
            self.assertEqual(self.app.status.get(), "Run complete", self.diagnostic())
            self.assertEqual(self.port.pins, (0,)*6)
            files = sorted((self.path.parent/"runs").glob("*.csv"))
            records = [read_record(p) for p in files]
            rows = next(r for r in records if r[0]["experiment"] == f"Square {side} mm")
            plan = [r for r in rows if r["row_kind"] == "PLAN"]
            self.assertEqual(len(plan), slots+1)
            self.assertAlmostEqual(min(float(r["plan_x_mm"]) for r in plan), -side/2)
            self.assertAlmostEqual(max(float(r["plan_x_mm"]) for r in plan), side/2)
            self.assertAlmostEqual(max(float(r["plan_y_mm"]) for r in plan), side)
            last = [r for r in rows if r["row_kind"]=="SAMPLE"][-1]
            self.assertEqual((rows[-1]["event"], last["pwm_a"], last["pwm_b"]), ("DONE","0","0"))
            self.assertEqual(rows[-1]["sample_n"], last["sample_n"])
            self.assertTrue(all(r["event"] not in ("FAULT","GAP","STOP") for r in rows))
            shutil.copyfile(next(p for p,r in zip(files,records) if r is rows),
                            self.evidence/f"measured-{side}mm.csv")
            self.tick(75)

    def test_field_38mm_square_returns_home_with_rack_inertia(self):
        self.run_inertial_square(38, (-132,147,-171,175), (12,12,12,13), (-2,0), "")

    def test_field_40mm_square_with_late_rack_and_holding_arm_slack(self):
        self.run_inertial_square(40, (-142,149,-184,186), (12,12,12,14), (0,-2), " DRIFT_AB")
        events = [line.split(",") for line in self.log_path.read_text().splitlines()
                  if line.startswith("< SIM,DRIFT,")]
        self.assertCountEqual([e[2] for e in events], ["0","1"])
        for _,_,axis,segment,age,before,after in events:
            self.assertEqual(int(segment), 30)
            self.assertGreaterEqual(int(age), 175000 if axis=="0" else 2000000)
            self.assertEqual(int(after), int(before)-1)

    def test_field_40mm_square_recovers_from_top_right_rack_springback(self):
        # Field anchor raw (-51,-99). Start two B counts below paper zero.
        anchor = (-51,-99)
        self.run_inertial_square(40, (-141,145,-172,192), (12,12,13,15),
                                 (-51,-101), " CORNER_LOAD", anchor)
        events = [line.split(",") for line in self.log_path.read_text().splitlines()
                  if line.startswith("< SIM,SPRING,41,")]
        recoils = [(int(e[4]), int(e[5])) for e in events]
        self.assertIn((46,45),recoils)
        self.assertIn((47,46),recoils[recoils.index((46,45))+1:])
        self.assertTrue(all(e[3]=="35000" and e[6]=="0" for e in events))
        rows = read_record(self.evidence/"inertia-40mm.csv")
        samples = [r for r in rows if r["row_kind"]=="SAMPLE" and r["seg_i"]]
        for x,y in ((20,0),(20,40),(-20,40),(-20,0)):
            self.assertTrue(any(abs(float(r["actual_x_mm"])-x)<1 and abs(float(r["actual_y_mm"])-y)<1
                                for r in samples), (x,y))

    def run_inertial_square(self, size, bounds, guards, start, disturbance, anchor=(0,0)):
        doc = profiles.build_profile("00112233445566778899AABBCCDDEEFF", "plotter", "PEN",
                                     bounds, guards=guards)
        profiles.save(doc,self.path)
        self.connect(raw=anchor)
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.tick(150)
        self.place(*start)
        self.tick(100)
        self.app.select_square(size)
        self.assertTrue(self.app.preview_valid(self.now),self.diagnostic())
        slots = len(self.app.preview[2])
        self.app.run_button.invoke()
        self.drain()
        for _ in range(750):
            self.port.command("SIM INERTIA 150"+disturbance)
            self.now += .15
            self.drain()
            if self.app.active_run is None:
                break
        self.assertEqual(self.app.status.get(),"Run complete",self.diagnostic())
        self.assertEqual(self.port.pins,(0,)*6)
        p = next((self.path.parent/"runs").glob("*.csv"))
        rows = read_record(p)
        self.assertTrue(all(r["event"] not in ("FAULT","STOP","GAP") for r in rows))
        self.assertEqual(rows[-1]["event"],"DONE")
        samples = [r for r in rows if r["row_kind"]=="SAMPLE"]
        self.assertEqual(max(int(r["seg_i"]) for r in samples if r["seg_i"]),slots-1)
        self.assertTrue(any(float(r["actual_y_mm"])>37 for r in samples))
        self.assertGreater(max(float(r["actual_x_mm"]) for r in samples),18)
        self.assertLess(min(float(r["actual_x_mm"]) for r in samples),-18)
        self.assertEqual([samples[-1][k] for k in ("pwm_a","pwm_b")],["0","0"])
        shutil.copyfile(p,self.evidence/f"inertia-{size}mm.csv")

    def test_point_returns_to_paper_zero_before_drawing_from_remote_start(self):
        self.configure_r2(-30, 30)
        self.place(5, 7)
        self.tick(100)
        self.app.select_origin()
        self.assertEqual(self.app.preview[3][-1], (0, 0))
        self.assertTrue(self.app.canvas.find_withtag("approach"))
        self.assertEqual(self.request_count(b"CLEAR,"), 0)
        self.published = set()
        self.run_experiment(next(iter(EXPERIMENTS)), 1)
        rows = read_record(self.evidence / "experiment-1.csv")
        legs = [r for r in rows if r["row_kind"] == "PLAN"]
        approach = [r for r in legs if r["reason"] == "RETURN_TO_ZERO"]
        self.assertGreater(len(approach), 1)
        self.assertEqual(tuple(float(approach[-1][key]) for key in ("plan_x_mm","plan_y_mm")), (0,0))
        self.assertEqual(tuple(float(legs[-1][key]) for key in ("plan_x_mm","plan_y_mm")), (1,1))
        self.assertEqual(self.request_count(b"RUN,"), 1)
        self.assertEqual(self.port.pins, (0,) * 6)

    def test_english_operator_controls_and_limit_dialog(self):
        self.connect()
        self.start_teaching()
        self.app.teach_button.invoke()
        self.assertEqual(self.app.mark_dialog.title(), "Mark A min")
        labels = []
        def collect(widget):
            if "text" in widget.keys():
                labels.append(str(widget.cget("text")))
            if "textvariable" in widget.keys() and widget.cget("textvariable"):
                labels.append(str(widget.getvar(widget.cget("textvariable"))))
            for child in widget.winfo_children():
                collect(child)
        collect(self.root)
        self.assertIn("Paper ↑ A (Y)   → B (X)", labels)
        for removed in ("A normal", "A reversed", "B normal", "B reversed", "Pen fitted", "Bare holder"):
            self.assertNotIn(removed, labels)
        texts = " ".join(labels)
        for label in ("Square test (40 mm)", "1/5 A−", "Confirm mark", "Cancel",
                      "Set Reference", "Return to Origin", "encoder estimate", "Preview", "Undo point", "Clear points"):
            self.assertIn(label, texts)
        self.assertNotIn("Set Origin & Start", texts)
        self.assertNotRegex(texts, r"[㐀-鿿＀-￯]")
        self.dialog_button("Cancel").invoke()
        self.assertEqual(self.request_count(b"MARK,"), 0)

    def test_size_reselection_cancels_an_invalid_preview_without_upload(self):
        self.configure_r2(-30, 30)
        self.app.select_square(2)
        self.assertTrue(self.app.preview_valid(self.now))
        self.app.square_button.invoke()
        self.assertIsNone(self.app.preview)
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.app.run_path()
        self.assertEqual(self.request_count(b"CLEAR,"), 0)
        self.app.select_experiment(next(iter(EXPERIMENTS)))
        self.assertFalse(hasattr(self.app, "square_size"))
        self.assertTrue(self.app.preview_valid(self.now))

    def test_wide_b_teaching_neutral_paper_runs_and_remote_start(self):
        self.connect()
        # Neutral witness at boot +100; the extrema are about +/-55 degrees relative to that mark.
        self.mark_fixture(b_min=-128,b_max=328,zero=(0,100))
        self.assertTrue(self.app.session.ready(self.now), self.diagnostic())
        doc = profiles.load(self.path)
        self.assertEqual(doc["bounds"],[-30,30,-228,228])
        self.assertEqual(doc["zero"],[0,0])
        self.assertEqual(profiles.inner_bounds(doc)[1],(-216,216))
        self.assertEqual(self.app.wizard.anchor,(0,100))
        self.place(0,317)
        self.tick(75)
        self.app.preview_path()
        self.assertIsNone(self.app.preview)
        self.assertIn("inner bounds", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.request_count(b"RUN,"),0)
        self.place(0,100)
        self.tick(75)
        self.published = set()
        for index, label in enumerate(EXPERIMENTS, 1):
            self.run_experiment(label,index)
            self.tick(75)
        self.assertEqual(self.request_count(b"RUN,"),2)

    def test_full_measured_a_travel_allows_an_inward_approach(self):
        self.connect()
        self.mark_fixture(a_min=-235,a_max=168)
        self.assertTrue(self.app.session.ready(self.now),self.diagnostic())
        doc = profiles.load(self.path)
        self.assertEqual(doc["bounds"],[-235,168,-50,50])
        self.assertEqual(profiles.inner_bounds(doc)[0],(-232,165))
        self.place(100,0)
        self.tick(75)
        self.app.preview_path()
        self.assertTrue(self.app.preview_valid(self.now), self.diagnostic())
        self.assertEqual(self.request_count(b"RUN,"),0)

    def test_default_a_two_both_a_directions_stop_at_55_ms_with_one_edge(self):
        self.connect()
        self.app.count_selectors["A"].current(0)
        for sign, edge in ((1,"+"), (-1,"-")):
            self.press_jog("A", sign)
            self.drain()
            self.port.command(f"SIM EDGE_AT 29000 0 {edge}")
            self.port.command("SIM WAIT 25")
            self.assertEqual(self.port.pins[2], 80)
            self.port.command("SIM WAIT 1")
            self.assertEqual(self.port.pins, (0,)*6)
            self.tick(350)
            self.assertIn("cutoff 55000", self.app.diagnostic.get())
            self.assertIn(f"peak {sign:+d} / settled {sign:+d}", self.app.diagnostic.get())

    def test_default_a_two_measured_clearance_and_inward_retreat(self):
        self.connect()
        self.jog("A", -1, coast=2)
        self.jog("A", 1, coast=3)
        self.assertEqual(self.app.session.observed_guards[:2], (4,5))
        self.mark_at("AMIN", (-30,0))
        self.mark_at("AMAX", (30,0))
        for sign, end_raw, reserve in ((-1,-30,4), (1,30,5)):
            button = self.app.jog_buttons["A",sign]
            self.app.count_selectors["B"].current(0)
            self.place(end_raw - sign*(reserve+1), 0)
            self.tick(75)
            self.assertTrue(button.instate(["disabled"]))
            self.app.count_selectors["A"].current(0)
            self.app.count_selectors["A"].event_generate("<<ComboboxSelected>>")
            self.assertTrue(button.instate(["disabled"]))
            count = self.request_count(b"JOG,")
            self.app.jog("A",sign)
            self.assertEqual(self.request_count(b"JOG,"), count)
            self.place(end_raw - sign*19, 0)
            self.tick(75)
            self.assertFalse(button.instate(["disabled"]))
            self.place(end_raw, 0)
            self.tick(75)
            self.assertTrue(button.instate(["disabled"]))
            self.jog("A",-sign)
            self.assertEqual(self.request("JOG")[5:], ["A",str(-sign),"80","55","2"])

    def test_cancelled_reteach_keeps_original_then_reconnect_clears_draft(self):
        original = self.teach()
        self.start_teaching()
        self.mark_at("AMIN", (-28, 0))
        self.assertEqual(self.app.wizard.next_mark, "AMAX")
        self.app.cancel_teach_button.invoke()
        self.drain()
        self.tick(150)
        self.assertFalse(self.app.wizard.marks)
        self.assertEqual(profiles.load(self.path), original)
        self.app.disconnect()
        self.connect("boot2")
        self.assertFalse(self.app.wizard.marks)
        self.assertFalse(self.app.preview_valid(self.now))

    def test_canvas_single_and_multiple_points_finish(self):
        self.teach()
        self.app.canvas.configure(width=720, height=540)
        self.app.canvas.winfo_width = lambda: 720
        self.app.canvas.winfo_height = lambda: 540
        self.app.edit_points(())
        for index, points in enumerate((((1, 1),), ((1, 1), (2, 1))), 1):
            self.app.edit_points(())
            mapping = self.app.mapping
            self.assertGreater(mapping.oy, 0)
            before = len(self.port.requests)
            for x, y in points:
                px, py = mapping.to_pixels(x, y)
                self.app.add_canvas_point(SimpleNamespace(x=px, y=py))
            self.assertEqual(len(self.app.points), len(points), self.diagnostic())
            for actual, expected in zip(self.app.points, points):
                for value, target in zip(actual, expected):
                    self.assertAlmostEqual(value, target)
            self.app.preview_path()
            self.assertTrue(self.app.preview_valid(self.now))
            px, py = mapping.to_pixels(500, 0)
            self.app.add_canvas_point(SimpleNamespace(x=px, y=py))
            self.assertEqual(len(self.app.points), len(points))
            self.assertEqual(self.app.status.get(), "Point rejected")
            self.assertTrue(self.app.run_button.instate(["disabled"]))
            self.app.run_button.invoke()
            self.assertEqual(len(self.port.requests), before)
            self.app.preview_path()
            self.assertTrue(self.app.preview_valid(self.now), self.diagnostic())
            self.app.run_path()
            self.drain()
            for _ in range(600):
                self.tick(25, "FOLLOW")
                if self.app.active_run is None:
                    break
            self.assertEqual(self.app.status.get(), "Run complete", self.diagnostic())
            self.assertEqual(self.request_count(b"RUN,"), index)
            record = self.app.record
            self.assertEqual(record.identity["experiment"], "Exp 1: Canvas point" if index == 1 else "Custom polyline")
            if index == 2:
                approach = [r for r in record.rows if r["row_kind"] == "PLAN" and r["reason"] == "RETURN_TO_ZERO"]
                self.assertGreater(len(approach), 1)
                self.assertEqual((approach[-1]["plan_x_mm"], approach[-1]["plan_y_mm"]), (0, 0))
            self.tick(150)

    def test_run_loses_return_path_and_cannot_extend_lease(self):
        self.teach()
        self.app.session.run([Segment((0, 0), 3000)], self.now)
        self.drain()
        self.tick(400)
        count = self.request_count(b"PING,")
        self.assertGreater(count, 0)
        self.port.filter = lambda row: b""
        self.tick(1150)
        self.assertLessEqual(self.request_count(b"PING,") - count, 1)
        self.assertIn(b",LINK_TIMEOUT", self.log_path.read_bytes())
        self.assertEqual(self.port.pins, (0,) * 6)

    def test_lost_add_ack_aborts_half_path(self):
        self.teach()
        self.port.filter = lambda row: b"" if row.startswith(b"OK,ADD,") else row
        self.app.select_experiment(list(EXPERIMENTS)[1])
        self.app.run_button.invoke()
        self.drain()
        self.assertGreater(int(self.request("CLEAR")[-1]), 1)
        self.assertEqual(self.request_count(b"ADD,"), 1)
        self.assertEqual(self.request_count(b"RUN,"), 0)
        self.tick(2150)
        self.assertEqual(self.request_count(b"STOP\n"), 2, self.diagnostic())
        self.assertEqual(self.request_count(b"ADD,"), 1)
        self.assertEqual(self.request_count(b"RUN,"), 0)
        self.assertEqual(self.port.pins, (0,) * 6)
        self.assertIsNone(self.app.active_run)
        self.assertFalse(self.app.session.ready(self.now))

    def test_combined_eri_shuts_down_active_pulse(self):
        self.connect()
        self.press_jog("A", 1)
        self.drain()
        self.assertGreater(self.port.pins[2], 0)
        self.port.command("SIM RXLOSS combined")
        self.assertEqual(self.port.pins, (0,) * 6)
        self.port.command("SIM PUMP 24")
        self.assertIn(b",RX_ERROR", self.port.inbox)
        self.drain()
        self.tick(100)
        # The frozen link parser can consume the first STOP at RX resynchronization.
        # Continued FAULT telemetry from the old generation cannot confirm that STOP.
        self.assertEqual(self.request_count(b"STOP\n"), 2)
        self.assertFalse(self.app.wizard.connected)
        self.assertEqual(self.port.pins, (0,) * 6)
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.now += 2.05
        self.app.poll()
        self.assertEqual(self.app.session.link_warning, "LINK_WARNING")

    def test_tx_zero_write_times_out_before_jog_enable(self):
        self.check_tx_timeout(0, 0)

    def test_tx_lost_completion_times_out_before_jog_enable(self):
        self.check_tx_timeout(256, 1)

    def test_tx_timeout_shuts_down_both_running_axes(self):
        self.teach()
        self.app.session.run([Segment((12, -8), 5)], self.now)
        self.drain()
        self.tick(25)
        self.assertGreater(self.port.pins[2], 0)
        self.assertGreater(self.port.pins[5], 0)
        self.port.command("SIM TX 0 0")
        self.port.command("HELLO")
        self.port.command("SIM WAIT 80")
        self.port.command("SIM LINK")
        self.assertTrue(self.port.diagnostics[-1].startswith(b"LINK,2,"))
        self.assertEqual(self.port.pins, (0,) * 6)

    def check_tx_timeout(self, quota, drop):
        self.connect()
        self.port.command(f"SIM TX {quota} {drop}")
        self.port.command("HELLO")
        self.app.jog_buttons["A", 1].invoke()
        self.port.command("SIM TICK 80000")
        self.port.command("SIM LINK")
        self.assertTrue(self.port.diagnostics[-1].startswith(f"LINK,{1 if drop else 2},".encode()))
        self.assertEqual(self.port.writes, (0, 0))
        self.assertEqual(self.port.pins, (0,) * 6)

    def check_terminal_stop(self, failure):
        self.connect()
        self.port.fail = failure
        stop_count = self.request_count(b"STOP\n")
        if failure in ("empty", "write"):
            for _ in range(21):
                self.now += .1
                self.app.poll()
        else:
            self.app.poll()
        self.assertEqual(self.request_count(b"STOP\n"), stop_count + 1, self.diagnostic())
        self.now += 2.05
        self.app.poll()
        self.assertTrue(self.app.session.link_terminated)
        self.assertEqual(self.app.session.link_warning, "LINK_WARNING")
        calls = tuple(self.port.calls)
        for _ in range(6):
            self.now += 2.05
            self.app.poll()
            self.assertEqual(tuple(self.port.calls), calls)
            self.assertIn("LINK_WARNING", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.request_count(b"STOP\n"), stop_count + 1)

    def test_g2_persistent_waiting_error(self):
        self.check_terminal_stop("waiting")

    def test_g2_persistent_read_error(self):
        self.check_terminal_stop("read")

    def test_g2_persistent_write_error(self):
        self.check_terminal_stop("write")

    def test_g2_empty_reads(self):
        self.check_terminal_stop("empty")

    def test_g2_late_stop_ack_does_not_extend_deadline(self):
        self.connect()
        self.port.fail = "waiting"
        self.app.poll()
        acknowledged = f"OK,STOP,{self.app.session.boot},2,IDLE".encode()
        self.assertIn(acknowledged, self.port.inbox)
        self.port.fail = None
        self.now += 1.99
        self.drain()
        self.assertFalse(self.app.session.link_terminated)
        self.now += .02
        self.app.poll()
        self.assertEqual(self.app.session.link_warning, "LINK_WARNING")
        calls = tuple(self.port.calls)
        for _ in range(6):
            self.now += 2.05
            self.app.poll()
        self.assertEqual(tuple(self.port.calls), calls)
        self.assertEqual(self.request_count(b"STOP\n"), 2)


if __name__ == "__main__":
    unittest.main()
