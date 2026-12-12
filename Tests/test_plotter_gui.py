"""Integrated Tk, CSV, and bounded-link regression for Plotter."""
import csv
from unittest.mock import patch

from plotter import BLUE, ORANGE, SaveCsvDialog, trajectory
from travel_wizard import error_text
from test_s2_ui import UIHarness

V1_HEADER = ("row_kind,host_utc,host_mono_s,board_ms,sample_n,boot,gen,job,op_q,seg_i,"
             "experiment,mode,cfg_id,epoch,raw_a,raw_b,m_a_count,m_b_count,target_a_deg,"
             "target_b_deg,actual_a_deg,actual_b_deg,pwm_a,pwm_b,plan_x_mm,plan_y_mm,"
             "actual_x_mm,actual_y_mm,event,reason")


class PlotterGuiTests(UIHarness):
    def test_csv_dialog_controls_and_localized_io_errors_are_english(self):
        dialog = SaveCsvDialog(self.root, "Export run CSV")
        try:
            self.assertEqual(dialog.top.title(), "Export run CSV")
            self.assertEqual([button.cget("text") for button in
                              (dialog.ok_button, dialog.filter_button, dialog.cancel_button)],
                             ["OK", "Filter", "Cancel"])
            dialog.directory = str(self.path.parent)
            dialog.set_selection("recording")
            self.assertTrue(dialog.get_selection().endswith("recording.csv"))
        finally:
            dialog.top.destroy()
        self.assertIn("code 13", error_text(PermissionError(13, "\u62d2\u7edd")))

    def test_diagnostic_is_displayed_saved_and_never_drives(self):
        self.connect()
        for axis, direction, first, peak, final, label in (
                ("A", -1, 0, -2, -1, "First edge 0 µs during pulse"),
                ("B", 1, -1, 0, 0, "No encoder edge")):
            self.press_jog(axis, direction)
            q = self.request("JOG")[3]
            self.e += 1
            diag = f"DIAG,{self.boot},1,{q},{axis},{first},5000,{peak},{final}"
            if first == -1:
                self.receive(f"FAULT,{self.boot},1,{q},NO_FEEDBACK", diag)
            else:
                self.receive(diag, f"OK,JOG,{self.boot},1,{q},{self.e},100,200,2,2,2,1,5000,STEP",
                             self.state())
            self.assertIn(label, self.app.diagnostic.get())
            label = "window end" if first == -1 else "settled"
            self.assertIn(f"{peak:+d} / {label} {final:+d}", self.app.diagnostic.get())
        dest = self.path.with_name("jogs.csv")
        self.app.export_csv(dest)
        with dest.open(encoding="utf-8", newline="") as stream:
            self.assertEqual(stream.readline().rstrip(), V1_HEADER)
            stream.seek(0)
            rows = [r for r in csv.DictReader(stream) if r["event"] == "DIAG"]
        self.assertEqual([r["op_q"] for r in rows], ["1", "2"])
        self.assertIn("axis=A first_us=0 off_us=5000 peak_delta=-2 final_delta=-1", rows[0]["reason"])
        self.assertEqual([line.split(b",")[0].strip() for line in self.port.tx],
                         [b"HELLO", b"STOP", b"JOG", b"JOG", b"STOP"])

    def test_clear_fault_only_after_stop_and_stability_then_separate_jog(self):
        self.load_slot()
        self.app.count_selectors["B"].current(2)
        self.press_jog("A", -1)
        self.assertEqual(self.request("JOG")[5:], ["A","-1","80","55","2"])
        q = self.request("JOG")[3]
        self.receive(f"FAULT,{self.boot},1,{q},NO_FEEDBACK")
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.assertTrue(self.app.clear_fault_button.instate(["disabled"]))
        self.receive(f"OK,STOP,{self.boot},2,FAULT",
                     self.state(mode="FAULT", gen=2, fault="NO_FEEDBACK", board_ms=3000))
        self.receive(f"DIAG,{self.boot},1,{q},A,37000,35000,-1,-1",
                     self.state(mode="FAULT", gen=2, fault="NO_FEEDBACK", board_ms=3150))
        self.assertIn("First edge 37000 µs after cutoff", self.app.diagnostic.get())
        self.assertTrue(self.app.clear_fault_button.instate(["disabled"]))
        self.receive(self.state(mode="FAULT", gen=2, fault="NO_FEEDBACK", board_ms=3300))
        self.assertFalse(self.app.clear_fault_button.instate(["disabled"]))
        before = len(self.port.tx)
        self.app.clear_fault_button.invoke()
        self.app.clear_fault_button.invoke()
        self.assertEqual(self.request("UNFAULT"), ["UNFAULT", self.boot, "2", "1", str(self.e)])
        self.receive(f"OK,UNFAULT,{self.boot},2,1")
        self.assertTrue(self.app.jog_buttons["A", -1].instate(["disabled"]))
        self.now += .45  # A second click on the same key must pass the debounce interval.
        self.receive(self.state(gen=2, board_ms=3800))
        self.assertFalse(self.app.jog_buttons["A", -1].instate(["disabled"]))
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.assertIsNone(self.app.wizard.anchor)
        self.assertEqual([self.app.counts(ax) for ax in "AB"],[2,2])
        self.assertEqual(len(self.port.tx), before + 1)
        self.press_jog("A", -1)
        self.assertEqual(self.request("JOG")[2:], ["2", "2", str(self.e), "A", "-1", "80", "55", "2"])

    def test_reverse_fault_remains_locked_on_new_stop(self):
        self.connect()
        self.press_jog("A", -1)
        q = self.request("JOG")[3]
        self.receive(f"FAULT,{self.boot},1,{q},REVERSE", f"OK,STOP,{self.boot},2,FAULT",
                     self.state(mode="FAULT", gen=2, fault="REVERSE", board_ms=1000))
        self.receive(self.state(mode="FAULT", gen=2, fault="REVERSE", board_ms=1350))
        self.assertTrue(self.app.clear_fault_button.instate(["disabled"]))
        self.app.clear_fault_button.invoke()
        self.assertEqual(self.port.tx[-1], b"STOP\n")

    def test_export_late_samples_wrap_gaps_same_scale_and_offline_replay(self):
        self.n = 2**32 - 5
        self.board_offset = 60
        doc = self.load_slot()
        job, op = self.start_run()

        def sample(n, board_ms, raw, mode="RUN"):
            return self.state(raw, mode=mode, cfg=doc["revision"], n=n, board_ms=board_ms,
                              job=job, op=op, seg=0, ta=-1000, tb=2000,
                              pa=-30 if mode == "RUN" else 0, pb=40 if mode == "RUN" else 0)

        self.receive(sample(2**32 - 1, 2**32 - 30, (100, 200)))
        self.receive(sample(1, 70, (99, 202)))
        self.receive(sample(0, 20, (99, 201)))
        self.receive(sample(3, 170, (98, 205), "READY"),
                     f"DONE,{self.boot},1,{op},{job},3,170")
        record = self.app.record
        self.assertIsNone(self.app.active_run)
        self.assertEqual(len(trajectory(record.rows)), 2)
        self.assertEqual([len(run) for run in trajectory(record.rows)], [3, 1])
        self.assertEqual([row["sample_n"] for row in record.rows if row["row_kind"] == "SAMPLE"],
                         [2**32 - 1, 1, 0, 3])
        files = list((self.path.parent / "runs").glob("*.csv"))
        self.assertEqual(len(files), 1)
        with files[0].open(encoding="utf-8", newline="") as source:
            self.assertEqual(source.readline().rstrip("\r\n"), V1_HEADER)
            source.seek(0)
            reader = csv.DictReader(source)
            self.assertEqual(len(reader.fieldnames), 30)
            rows = list(reader)
        self.assertTrue(all(len(row) == 30 for row in rows))
        self.assertEqual([r["event"] for r in rows if r["row_kind"] == "EVENT"], ["START", "DONE", "GAP"])
        late = next(r for r in rows if r["sample_n"] == "0")
        self.assertTrue(all(row["job"] == str(job) for row in rows))
        self.assertEqual((late["board_ms"], late["target_a_deg"], late["actual_b_deg"],
                          late["pwm_a"], late["pwm_b"], late["m_a_count"], late["m_b_count"]),
                         (str(2**32 + 20), "-1.0", "1.0", "-30", "40", "-1", "1"))

        self.root.deiconify()
        self.root.update_idletasks()
        self.app.draw()
        canvas = self.app.canvas
        plan, = canvas.find_withtag("plan")
        line, dot = canvas.find_withtag("actual")
        self.assertEqual(canvas.itemcget(plan, "fill"), BLUE)
        self.assertEqual(canvas.itemcget(line, "fill"), ORANGE)
        coords = canvas.coords(plan)
        self.assertAlmostEqual(coords[-2] - coords[0], coords[1] - coords[-1], places=6)
        coords = canvas.coords(line)
        drawn_dx = coords[-2] - coords[0]
        actual_dx = trajectory(record.rows)[0][-1][0]
        self.assertAlmostEqual(drawn_dx / actual_dx, canvas.coords(plan)[-2] - canvas.coords(plan)[0])

        self.app.disconnect()
        accesses = self.port.calls.copy()
        with patch("plotter.serial.Serial", side_effect=AssertionError("serial accessed")), \
             patch("plotter.list_ports.comports", side_effect=AssertionError("serial enumerated")):
            self.app.load_csv(files[0])
            self.assertEqual(len(canvas.find_withtag("actual")), 1)
            self.now += 1
            self.app.poll()
            self.assertEqual(len(canvas.find_withtag("actual")), 2)
        self.assertEqual(self.port.calls, accesses)

    def test_auto_export_open_failure_prevents_clear(self):
        self.load_slot()
        self.app.preview_path()
        with patch("plotter.RunRecord.open", side_effect=OSError("disk full")):
            self.app.run_path()
        self.assertFalse(any(line.startswith(b"CLEAR,") for line in self.port.tx))
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.assertIn("Write failed", self.app.status.get() + " " + self.app.diagnostic.get())

    def test_done_without_matching_sample_keeps_measured_endpoint(self):
        doc = self.load_slot()
        job, op = self.start_run()
        self.receive(self.state((99, 201), mode="RUN", cfg=doc["revision"], job=job, op=op))
        self.receive(f"DONE,{self.boot},1,{op},{job},{self.n + 1},{(self.n + 1) * 50}")
        self.now += .36
        self.app.poll()
        rows = self.app.record.rows
        self.assertEqual(len([row for row in rows if row["row_kind"] == "SAMPLE"]), 1)
        self.assertEqual(rows[-1]["reason"], "Final sample missing")
        self.assertIsNone(self.app.active_run)

    def test_mid_run_disk_failure_stops_once_and_retains_failed_sample(self):
        doc = self.load_slot()
        job, op = self.start_run()
        record = self.app.record

        class FailedWriter:
            def writerow(self, row):
                raise OSError("disk full")

        record.writer = FailedWriter()
        self.receive(self.state((99, 200), mode="RUN", cfg=doc["revision"], job=job, op=op))
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.assertTrue(record.failed)
        self.assertEqual(len(record.samples), 1)
        self.assertTrue(record.temp.exists())
        self.assertTrue(self.app.run_button.instate(["disabled"]))
        self.receive(f"OK,STOP,{self.boot},2,IDLE", self.state(gen=2))
        self.assertEqual(self.port.tx.count(b"STOP\n"), 2)
        copy = self.path.parent / "recovered.csv"
        self.app.export_csv(copy)
        self.assertIn("EXPORT_ERROR", copy.read_text(encoding="utf-8"))
        self.assertIn("SAMPLE", copy.read_text(encoding="utf-8"))

    def test_g2_errors_empty_reads_late_frames_and_explicit_reconnect(self):
        for failure in ("read", "waiting", "write", "empty", "late"):
            with self.subTest(failure=failure):
                self.connect()
                self.port.fail = failure
                if failure == "write":
                    # An idle link has no write traffic. Exercise an explicit command.
                    self.app.recalibrate_button.invoke()
                    self.app.poll()
                elif failure in ("empty", "late"):
                    self.port.fail = "empty"
                    for _ in range(11):
                        self.now += .19
                        self.app.poll()
                else:
                    self.now += .21
                    self.app.poll()
                self.assertEqual(self.port.tx.count(b"STOP\n"), 2)
                self.assertTrue(self.app.jog_buttons["A", 1].instate(["disabled"]))
                if failure == "late":
                    self.port.fail = None
                    self.now += 1.5
                    self.receive(f"OK,STOP,{self.boot},2,IDLE")
                    self.assertFalse(self.app.session.link_terminated)
                self.now += 2.05
                if failure == "late":
                    self.port.rx.extend((self.state(gen=2) + "\n").encode())
                self.app.poll()
                counts = self.port.calls.copy()
                for _ in range(6):
                    self.now += 2.05
                    self.app.poll()
                    self.assertEqual(self.port.calls, counts)
                    self.assertIn("LINK_WARNING", self.app.status.get() + " " + self.app.diagnostic.get())
                    self.assertTrue(self.app.jog_buttons["A", 1].instate(["disabled"]))
                self.app.disconnect()
                self.assertIn("Unplug 12 V", self.app.status.get() + " " + self.app.diagnostic.get())
                self.assertEqual(self.port.calls, counts)
        self.connect()
        self.assertFalse(self.app.jog_buttons["A", 1].instate(["disabled"]))

    def test_operator_disconnect_waits_for_stop_confirmation(self):
        self.connect()
        self.app.connect_button.invoke()
        self.assertIn("Waiting for STOP", self.app.status.get() + " " + self.app.diagnostic.get())
        self.assertTrue(self.app.jog_buttons["A", 1].instate(["disabled"]))
        self.receive(f"OK,STOP,{self.boot},2,IDLE", self.state(gen=2))
        self.assertIsNone(self.app.session)
        self.assertEqual(self.app.status.get(), "Disconnected by operator")
        self.assertEqual(self.port.tx.count(b"STOP\n"), 2)

    def test_close_cancels_poll_and_theme_idle_work(self):
        self.connect()
        poll_id = self.app.poll_id
        interpreter = self.root.tk
        self.assertIn(poll_id, interpreter.call("after", "info"))
        self.app.close()
        interpreter.call("update")
        self.assertNotIn(poll_id, interpreter.call("after", "info"))
        self.assertIsNone(self.app.poll_id)
