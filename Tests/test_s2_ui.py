"""Real Tk tests driven by the production KEATS2 Session and a memory port."""
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from plotter import EXPERIMENTS, PlotterApp
from test_s2_protocol import BOOT, UID, Port
import travel_profile as profiles


class UIHarness(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "profile.json"
        self.now = 10.0
        self.n = 40
        self.board_offset = 0
        self.e = 10
        self.root = tk.Tk()
        self.root.withdraw()
        self.enterContext(patch("plotter.list_ports.comports", return_value=[SimpleNamespace(device="MOCK")]))
        self.enterContext(patch("plotter.serial.Serial", side_effect=AssertionError("physical serial opened")))
        self.app = PlotterApp(self.root, profile_path=self.path, clock=lambda: self.now)
        self.addCleanup(self.app.close)
        self.app.select_experiment(next(iter(EXPERIMENTS)))

    def receive(self, *frames):
        self.now += .01
        self.port.rx.extend(("\n".join(frames) + "\n").encode())
        self.app.poll()

    def state(self, raw=(100, 200), *, mode="IDLE", gen=1, cfg="-",
              n=None, board_ms=None, job=0, op=0, seg="-", ta="-", tb="-", pa=0, pb=0, fault="-"):
        if n is None:
            self.n += 1
            n = self.n
        if board_ms is None:
            board_ms = (n * 50 + self.board_offset) % 2**32
        return (f"STATE,{self.boot},{gen},{n},{board_ms},{mode},{self.e},{raw[0]},{raw[1]},"
                f"{ta},{tb},-2000,1000,{pa},{pb},{job},{op},{seg},{cfg},0,{fault}")

    def connect(self, boot=BOOT, raw=(100, 200), uid=UID):
        self.boot = boot
        self.port = Port()
        self.port.close = lambda: None
        self.app.attach(self.port)
        self.app.poll()
        self.receive(f"HELLO,5,120,KEATS2,{uid},{boot}", self.state(raw, gen=0))
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.receive(f"OK,STOP,{boot},1,IDLE", self.state(raw))
        self.assertEqual(self.port.tx, [b"HELLO\n", b"STOP\n"])

    def load_slot(self, *, bounds=(-30, 30, -40, 40), zero=(0, 0)):
        doc = profiles.build_profile(UID, "plotter", "PEN", bounds, zero=zero)
        profiles.save(doc, self.path)
        self.connect()
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        self.commit(raw=(100, 200))
        return doc

    def begin_calibration(self):
        state = self.app.session.last_state
        self.app.recalibrate_button.invoke()
        req = self.request("CALBEGIN")
        self.assertTrue(self.app.jog_buttons["A",1].instate(["disabled"]))
        self.receive(f"OK,CALBEGIN,{self.boot},{state.g},{req[3]},{state.e},{state.rA},{state.rB},{state.n}")
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.assertTrue(self.app.jog_buttons["A",1].instate(["disabled"]))
        self.receive(self.state(raw=state.raw,gen=state.g))

    def press_jog(self, axis, direction):
        button = self.app.jog_buttons[axis, direction]
        button.invoke()
        self.assertIsNone(self.app.mark_dialog)

    def request(self, name):
        return next(line.decode().strip().split(",") for line in reversed(self.port.tx)
                    if line.startswith(name.encode() + b","))

    def commit(self, raw):
        cfg = self.request("CFG")
        ack = ",".join(("OK", *cfg[:4], *cfg[6:]))
        self.receive(ack)
        self.assertFalse(self.app.session.ready(self.now))
        self.receive(self.state(raw, mode="READY", cfg=cfg[6]))
        return cfg

    def mark(self, kind, raw, mask, cfg="-"):
        self.e += 1
        self.receive(self.state(raw, mode="READY" if cfg != "-" else "IDLE", cfg=cfg))
        self.confirm_mark(kind)
        request = self.request("MARK")
        self.assertEqual(request[4:], [str(self.e), kind])
        self.receive(f"OK,MARK,{self.boot},1,{request[3]},{kind},{self.e},{raw[0]},{raw[1]},{mask}")
        if self.app.wizard.teaching and self.app.wizard.next_mark is None:
            self.assertEqual(self.app.teach_button.cget("text"), "Save & apply")
            self.assertIsNone(self.app.wizard.candidate)
            self.app.teach_button.invoke()

    def confirm_mark(self, kind):
        if self.app.wizard.editing:
            self.app.wizard_action("mark", kind)
            return
        self.app.teach_button.invoke()
        if kind != "ZERO":
            next(w for w in self.app.mark_dialog.winfo_children() if w.cget("text") == "Confirm mark").invoke()

    def start_run(self):
        self.app.preview_path()
        self.assertTrue(self.app.preview_valid(self.now), self.app.status.get())
        self.app.run_button.invoke()
        clear = self.request("CLEAR")
        self.receive(f"OK,CLEAR,{self.boot},1,{clear[3]},{clear[3]},{clear[-1]}")
        for _ in range(int(clear[-1])):
            add = self.request("ADD")
            self.receive(f"OK,ADD,{self.boot},1,{add[3]},{add[4]},{add[5]}")
        run = self.request("RUN")
        self.receive(f"OK,RUN,{self.boot},1,{run[3]},{run[4]}")
        return int(run[4]), int(run[3])


class TeachingTests(UIHarness):
    def test_paper_change_preserves_measured_edges(self):
        doc = self.load_slot()
        self.app.wizard.editing = True  # Exercise the legacy R4 PAPER protocol without a GUI button.
        self.mark("ZERO", (102, 201), 16, doc["revision"])
        self.assertEqual(profiles.load(self.path), doc)
        cfg = self.commit((102, 201))
        self.assertEqual(cfg[5], "PAPER")
        self.assertEqual(profiles.load(self.path)["zero"], [2, 1])
        self.assertEqual(profiles.load(self.path)["bounds"], doc["bounds"])

    def test_cancel_revokes_draft_and_preserves_profile(self):
        doc = self.load_slot()
        self.begin_calibration()
        self.mark("AMIN", (70, 200), 1)
        self.assertEqual(self.app.wizard.next_mark, "AMAX")
        self.app.cancel_teach_button.invoke()
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.assertFalse(self.app.wizard.marks)
        self.assertFalse(self.app.preview_valid(self.now))
        self.assertEqual(profiles.load(self.path), doc)
        self.connect()
        self.assertFalse(self.app.wizard.marks)

    def test_stale_tip_and_unconfirmed_stop_after_disconnect(self):
        self.load_slot()
        self.app.poll()
        self.assertTrue(self.app.canvas.find_withtag("pen"))
        self.now += .351
        self.app.poll()
        self.assertFalse(self.app.canvas.find_withtag("pen"))
        self.app.disconnect()
        self.app.export_csv()
        self.app.preview_path()
        self.assertEqual(self.app.status.get(), "STOP unconfirmed · Unplug 12 V")
        self.connect()
        self.assertNotIn("Unplug", self.app.status.get())

    def test_bundled_profile_requires_matching_uid_and_ready(self):
        import os
        with TemporaryDirectory() as appdata, patch.dict(os.environ, {"LOCALAPPDATA": appdata}):
            doc = profiles.bundled_profile()
            self.app.profile_path = None
            self.app.offline_profile = profiles.preview_profile()
            self.app.canvas.winfo_width = lambda: 700
            self.app.canvas.winfo_height = lambda: 500
            self.app.draw()
            self.assertTrue(self.app.canvas.find_withtag("workspace"))
            self.assertGreater(self.app.mapping.oy, 370)
            self.connect(uid=UID)
            self.assertEqual(self.app.workspace_profile(), doc)
            self.assertTrue(not self.app.wizard.can_reuse(self.app.clock()))
            slot = profiles.select_profile_path()
            self.assertFalse(slot.exists())
            self.connect(uid=doc["uid"])
            self.assertFalse(slot.exists())
            self.app.wizard_action("reuse")  # R4 protocol fixture only
            self.assertFalse(slot.exists())
            self.assertEqual(self.request("CFG")[5], "REUSE")
            self.commit((100, 200))
            self.assertEqual(profiles.load(slot), doc)

    def jog_peak(self, axis, direction, peak, raw=(100, 200)):
        self.press_jog(axis, direction)
        req = self.request("JOG")
        self.assertEqual(req[5:10], [axis, str(direction), "80" if axis == "A" else "50", "55", "2"])
        self.e += 1
        self.receive(f"OK,JOG,{self.boot},1,{req[3]},{self.e},{raw[0]},{raw[1]},1,1,{peak},{peak},35000,TIMER",
                     self.state(raw))

    def activated_guard_case(self, direction, peak=3, raw=None, width=9):
        self.connect()
        a_min, a_max = (70, 100 + width) if direction > 0 else (100 - width, 130)
        self.begin_calibration()
        self.five_marks(minimum_a=a_min, maximum_a=a_max, reach_b=50)
        cfg = self.commit((100, 200))
        self.app.select_experiment(tuple(EXPERIMENTS)[1])
        if direction < 0:
            self.app.flip(1)
        if width == 9:
            self.assertTrue(self.app.preview_valid(self.now))
        original = self.path.read_bytes()
        self.receive(self.state((100 - direction * (19 - width), 200),mode="READY",cfg=cfg[6]))
        self.app.jog_buttons["A", direction].invoke()
        req = self.request("JOG")
        self.e += 1
        raw = raw if raw is not None else 100 + direction * peak
        self.receive(f"OK,JOG,{self.boot},1,{req[3]},{self.e},{raw},200,1,1,{peak},{peak},35000,TIMER",
                     self.state((raw, 200), mode="READY", cfg=cfg[6]))
        return original, a_min, a_max

    def test_ready_larger_guard_revokes_preview_and_rebuilds_in_both_directions(self):
        for direction in (1, -1):
            with self.subTest(direction=direction):
                if self.app.session:
                    self.app.disconnect()
                    self.path = self.path.with_name("other-profile.json")
                    self.app.profile_path = self.path
                original, a_min, a_max = self.activated_guard_case(direction)
                label = "A+" if direction > 0 else "A−"
                self.assertIn(label, self.app.status.get() + " " + self.app.diagnostic.get())
                self.assertIn("update margins", self.app.status.get() + " " + self.app.diagnostic.get())
                self.assertIsNone(self.app.preview)
                self.assertTrue(self.app.run_button.instate(["disabled"]))
                self.assertEqual(self.path.read_bytes(), original)
                self.assertFalse(self.app.session.ready(self.now))
                self.app.preview_path()
                self.app.run_path()
                self.assertFalse(any(line.startswith(b"CLEAR,") for line in self.port.tx))
                self.receive(self.state((100 + direction * 6, 200)))
                self.assertEqual([key for key, button in self.app.jog_buttons.items()
                                  if not button.instate(["disabled"])], [("A", -direction)])
                marks_sent = sum(line.startswith(b"MARK,") for line in self.port.tx)
                self.app.teach_button.invoke()
                self.assertEqual(self.path.read_bytes(), original)
                cfg = self.commit((100, 200))
                self.assertEqual(cfg[5], "EDIT")
                self.assertEqual(sum(line.startswith(b"MARK,") for line in self.port.tx), marks_sent)
                self.assertEqual(int(cfg[-3 if direction > 0 else -4]), 4)
                self.assertFalse(self.app.session.exceeded_guard_directions)
                self.app.preview_path()
                self.assertIsNone(self.app.preview)
                self.assertIn("inner bounds", self.app.status.get() + " " + self.app.diagnostic.get())
                self.app.run_path()
                self.assertFalse(any(line.startswith(b"CLEAR,") for line in self.port.tx))
                self.app.select_experiment(next(iter(EXPERIMENTS)))
                self.start_run()
                self.assertTrue(any(line.startswith(b"RUN,") for line in self.port.tx))

    def test_guard_update_survives_operator_stop_and_preserves_file_on_conflict(self):
        original, a_min, a_max = self.activated_guard_case(1)
        self.app.stop()
        self.receive(f"OK,STOP,{self.boot},2,IDLE", self.state(gen=2))
        self.assertIn("A+", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.app.session.observed_guards[1], 4)
        self.assertFalse(not self.app.wizard.can_reuse(self.app.clock()))
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        cfg = self.request("CFG")
        self.assertEqual(cfg[5], "REUSE")
        self.assertEqual(cfg[-3], "4")
        changed = original + b"\n"
        self.path.write_bytes(changed)
        self.receive(",".join(("OK", *cfg[:4], *cfg[6:])),
                     self.state(mode="READY", cfg=cfg[6], gen=2))
        self.assertEqual(self.path.read_bytes(), changed)
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.assertTrue(self.app.run_button.instate(["disabled"]))

    def test_impossible_guard_reply_keeps_old_file_and_disables_motion(self):
        original, _, _ = self.activated_guard_case(1, peak=35, raw=99, width=5)
        self.assertIn("excess A coast", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertTrue(all(b.instate(["disabled"]) for b in self.app.jog_buttons.values()))
        self.assertTrue(all(b.instate(["disabled"]) for b in (self.app.teach_button,)))

    def five_marks(self, minimum_a=70, maximum_a=130, cfg="-", reach_b=40):
        for kind, raw, mask in (("AMIN", (minimum_a, 200), 1), ("AMAX", (maximum_a, 200), 3),
                                ("BMIN", (100, 200 - reach_b), 7), ("BMAX", (100, 200 + reach_b), 15),
                                ("ZERO", (100, 200), 31)):
            self.mark(kind, raw, mask, cfg)

    def test_peak_three_increases_wire_and_disk_reserve(self):
        self.connect()
        self.jog_peak("A", 1, 3, (97, 200))
        self.begin_calibration()
        self.five_marks()
        cfg = self.commit((100, 200))
        self.assertEqual(list(map(int, cfg[-4:])), [3, 4, 12, 12])
        self.assertEqual(profiles.load(self.path)["guards"], [3, 4, 12, 12])
        self.assertTrue(self.app.session.ready(self.now))

    def test_measured_reserve_cannot_consume_new_inner_frame(self):
        doc = profiles.build_profile(UID, "plotter", "PEN", (-30, 30, -40, 40))
        profiles.save(doc, self.path)
        original = self.path.read_bytes()
        self.connect()
        self.begin_calibration()
        self.jog_peak("A", 1, 4, (96,200))
        self.five_marks(minimum_a=96, maximum_a=104)
        self.assertFalse(any(line.startswith(b"CFG,") for line in self.port.tx))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertIn("inner bounds", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertFalse(self.app.session.ready(self.now))

    def test_same_boot_reconnect_cfg_rejection_lists_and_recovers_missing_directions(self):
        self.connect()
        self.app.disconnect()
        self.connect()
        self.jog_peak("A", -1, 1)
        self.begin_calibration()
        self.five_marks()
        cfg = self.request("CFG")
        self.receive(f"ERR,{self.boot},1,{cfg[3]},CFG,CONFIG")
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.assertIn("A+, B−, B+", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertTrue(self.app.jog_buttons["A", 1].instate(["disabled"]))
        self.receive(f"OK,STOP,{self.boot},2,IDLE", self.state(gen=2))
        self.assertFalse(self.app.jog_buttons["A", 1].instate(["disabled"]))
        self.assertTrue(self.app.teach_button.instate(["disabled"]))
        self.assertFalse(self.path.exists())
        for axis, direction in (("A", 1), ("B", -1), ("B", 1)):
            self.press_jog(axis, direction)
            req = self.request("JOG")
            self.assertEqual(req[2:3] + req[5:7], ["2", axis, str(direction)])
            self.e += 1
            peak = 3 if axis == "A" else 1
            self.receive(f"OK,JOG,{self.boot},2,{req[3]},{self.e},100,200,1,1,{peak},{peak},35000,TIMER",
                         self.state(gen=2))
        self.assertIn("Margins verified", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertFalse(self.app.teach_button.instate(["disabled"]))
        for kind, raw, mask in (("AMIN", (70, 200), 1), ("AMAX", (130, 200), 3),
                                ("BMIN", (100, 160), 7), ("BMAX", (100, 240), 15),
                                ("ZERO", (100, 200), 31)):
            self.e += 1
            self.receive(self.state(raw, gen=2))
            self.confirm_mark(kind)
            req = self.request("MARK")
            self.receive(f"OK,MARK,{self.boot},2,{req[3]},{kind},{self.e},{raw[0]},{raw[1]},{mask}")
        self.app.teach_button.invoke()
        cfg = self.request("CFG")
        self.assertEqual(cfg[2], "2")
        self.receive(",".join(("OK", *cfg[:4], *cfg[6:])),
                     self.state(mode="READY", cfg=cfg[6], gen=2))
        self.assertEqual(profiles.load(self.path)["guards"][1], 4)

    def test_cold_new_assembly_preserves_disk_until_ready(self):
        doc = profiles.build_profile(UID, "old", "PEN", (-30, 30, -40, 40), guards=(3, 7, 12, 12))
        profiles.save(doc, self.path)
        original = self.path.read_bytes()
        self.connect()
        self.jog_peak("A", 1, 3)
        self.begin_calibration()
        self.assertTrue(all(not b.instate(["disabled"]) for b in self.app.jog_buttons.values()))
        self.assertTrue(all(not b.instate(["disabled"]) for b in (self.app.teach_button,)))
        self.app.assembly.set("new")
        self.five_marks()
        cfg = self.request("CFG")
        self.assertEqual(self.path.read_bytes(), original)
        self.receive(",".join(("OK", *cfg[:4], *cfg[6:])))
        self.assertEqual(self.path.read_bytes(), original)
        self.receive(self.state(mode="READY", cfg=cfg[6]))
        changed = profiles.load(self.path)
        self.assertEqual((changed["assembly"], changed["tool"], changed["guards"][1]), ("new", "PEN", 4))

    def test_same_assembly_recalibration_inherits_existing_reserve(self):
        doc = profiles.build_profile(UID, "plotter", "PEN", (-30, 30, -40, 40), guards=(3, 7, 12, 12))
        profiles.save(doc, self.path)
        self.connect()
        self.begin_calibration()
        self.five_marks()
        cfg = self.commit((100, 200))
        self.assertEqual(cfg[-3], "7")

    def test_ready_recalibration_opens_five_marks_and_blocks_previous_preview(self):
        doc = self.load_slot()
        self.app.preview_path()
        self.assertTrue(self.app.preview_valid(self.now))
        self.begin_calibration()
        self.assertTrue(all(not b.instate(["disabled"]) for b in (self.app.teach_button,)))
        self.app.preview_path()
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.five_marks(minimum_a=76, maximum_a=124, reach_b=26)
        self.assertEqual(profiles.load(self.path), doc)
        cfg = self.commit((100, 200))
        self.assertEqual(cfg[5], "NEW")
        self.assertNotEqual(profiles.load(self.path)["revision"], doc["revision"])

    def test_paper_outside_neutral_tolerance_preserves_disk_and_disables_run(self):
        original = self.load_slot(zero=(0, 2))
        prior = self.path.read_bytes()
        cfg_count = sum(line.startswith(b"CFG,") for line in self.port.tx)
        self.app.wizard.editing = True  # Exercise the legacy R4 PAPER protocol without a GUI button.
        for b in (25, -3, 4):
            with self.subTest(b=b):
                self.mark("ZERO", (100, 200 + b), 16, original["revision"])
                self.assertIn("B is off its neutral witness mark. Align B before setting paper zero", self.app.status.get() + " " + self.app.diagnostic.get())
                self.assertEqual(self.path.read_bytes(), prior)
                self.assertTrue(self.app.run_button.instate(["disabled"]))
                self.assertFalse(self.app.session.ready(self.now))
        self.assertEqual(sum(line.startswith(b"CFG,") for line in self.port.tx), cfg_count)
        self.mark("ZERO", (100, 202), 16, original["revision"])
        self.commit((100, 202))
        self.assertTrue(self.app.session.ready(self.now))

    def test_empty_slot_four_directions_and_five_marks(self):
        self.connect()
        self.assertIn("Unreferenced", self.app.position.get())
        self.assertIn("raw 100", self.app.position.get())
        for axis, direction in self.app.jog_buttons:
            self.press_jog(axis, direction)
            req = self.request("JOG")
            self.assertEqual(req[4:], [str(self.e), axis, str(direction),
                                      "80" if axis == "A" else "50", "55", "2"])
            self.e += 1
            self.receive(f"OK,JOG,{self.boot},1,{req[3]},{self.e},100,200,2,2,2,1,5000,STEP",
                         self.state())
        self.begin_calibration()
        before = len(self.port.tx)
        self.app.mark("BMAX")
        self.assertEqual(len(self.port.tx), before)
        self.five_marks()
        self.assertFalse(self.path.exists())
        cfg = self.commit((130, 200))
        self.assertEqual(cfg[5], "NEW")
        self.assertEqual(profiles.load(self.path)["bounds"], [-30, 30, -40, 40])
        self.assertIn("A− inward retreat (80 PWM, 55 ms, 2 counts)", self.app.position.get())
        self.assertEqual([key for key, btn in self.app.jog_buttons.items() if not btn.instate(["disabled"])],
                         [("A", -1)])
        self.receive(self.state((128, 200), mode="READY", cfg=cfg[6]))
        self.assertFalse(self.app.session.ready(self.now))
        self.receive(self.state((127, 200), mode="READY", cfg=cfg[6]))
        self.assertTrue(self.app.session.ready(self.now))

    def test_cold_reuse_new_raw_at_left_witness_and_paper(self):
        doc = profiles.build_profile(UID, "plotter", "PEN", (-4, 35, -30, 35))
        profiles.save(doc, self.path)
        self.connect("C" * 32, (700, 800))
        self.app.wizard_action("reuse")  # R4 protocol fixture only
        cfg = self.commit((700, 800))
        self.assertEqual(cfg[5:9], ["REUSE", doc["revision"], "700", "800"])
        self.assertTrue(self.app.session.ready(self.now))
        self.app.wizard.editing = True  # Exercise the legacy R4 PAPER protocol without a GUI button.
        self.mark("ZERO", (702, 802), 16, doc["revision"])
        cfg = self.commit((702, 802))
        self.assertEqual(cfg[5], "PAPER")
        changed = profiles.load(self.path)
        self.assertEqual(changed["zero"], [2, 2])
        for field in ("frame", "bounds", "guards", "uid", "tool", "assembly"):
            self.assertEqual(changed[field], doc[field])
        self.assertTrue(self.app.session.ready(self.now))

    def test_cfg_persistence_failure_revokes(self):
        self.load_slot()
        self.app.wizard.editing = True  # Exercise the legacy R4 PAPER protocol without a GUI button.
        self.mark("ZERO", (101, 200), 16, self.app.wizard.profile["revision"])
        with patch("travel_wizard.profiles.save", side_effect=OSError("full")):
            self.commit((101, 200))
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.assertIsNone(self.app.wizard.profile)
        self.assertTrue(self.app.run_button.instate(["disabled"]))
