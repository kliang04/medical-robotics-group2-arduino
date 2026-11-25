"""Exercise the actual Tk GUI against the v2 serial protocol without a board."""

from math import isclose
import sys
import tkinter as tk
from tkinter import font, ttk
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from plotter import PlotterApp
from test_plotter import FakeSerial


class FakePort(FakeSerial):
    def __init__(self, name):
        super().__init__()
        self.port = self.name = name
        self.closed = False

    def close(self):
        self.closed = True


class PlotterGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk desktop unavailable: {error}")
        self.addCleanup(self.close_window)
        self.root.geometry("760x490")
        self.now = 0.0
        clock = patch("plotter.monotonic", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.devices = ["COM3", "COM9"]
        self.opened = {}
        serial = ModuleType("serial")
        serial_tools = ModuleType("serial.tools")
        serial.Serial = self.open_port
        serial.tools = serial_tools
        serial_tools.list_ports = SimpleNamespace(
            comports=lambda: [SimpleNamespace(device=device) for device in self.devices],
        )
        fake_serial = patch.dict(sys.modules, {"serial": serial, "serial.tools": serial_tools})
        fake_serial.start()
        self.addCleanup(fake_serial.stop)
        self.app = PlotterApp(self.root)
        self.root.update()

    def close_window(self):
        if hasattr(self, "app"):
            self.app.close()
        else:
            self.root.destroy()

    def open_port(self, name, *args, **kwargs):
        self.assertIn(name, self.devices)
        self.opened[name] = FakePort(name)
        return self.opened[name]

    def widgets(self, parent=None):
        for widget in (parent or self.root).winfo_children():
            yield widget
            yield from self.widgets(widget)

    def button(self, text):
        return next(w for w in self.widgets() if isinstance(w, ttk.Button) and w.cget("text") == text)

    def label_text(self, label):
        variable = str(label.cget("textvariable"))
        return str(label.getvar(variable) if variable else label.cget("text"))

    def displayed_text(self):
        self.root.update_idletasks()
        return "\n".join(self.label_text(w) for w in self.widgets()
                         if isinstance(w, ttk.Label) and w.winfo_ismapped())

    def assert_inside_window(self, widget):
        self.assertTrue(widget.winfo_ismapped())
        x = widget.winfo_rootx() - self.root.winfo_rootx()
        y = widget.winfo_rooty() - self.root.winfo_rooty()
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(x + widget.winfo_width(), self.root.winfo_width())
        self.assertLessEqual(y + widget.winfo_height(), self.root.winfo_height())
        self.assertGreaterEqual(widget.winfo_width(), widget.winfo_reqwidth())
        text_height = font.nametofont("TkDefaultFont").metrics("linespace")
        self.assertGreaterEqual(widget.winfo_height(), max(widget.winfo_reqheight(), text_height))

    def step(self, lines="", *, layout=True):
        if lines:
            self.app.session.port.incoming.extend(lines.encode("ascii"))
        self.now += 0.025
        self.app.poll()
        if layout:
            self.root.update_idletasks()

    def connect(self, name="COM3"):
        self.app.port.set(name)
        self.button("Connect").invoke()
        self.step()
        self.assertIn("HELLO", self.opened[name].outgoing)
        self.step("HELLO,2,120\n")
        self.assertIn("STOP", self.opened[name].outgoing)
        self.step("OK,STOP\nSTATE,UNHOMED,0,0,0,0\n")

    def set_zero(self, confirm=True):
        with patch("plotter.messagebox.askokcancel", return_value=confirm) as dialog:
            self.button("Set manual zero").invoke()
        self.assertEqual(dialog.call_count, 1)

    def ready(self):
        self.connect()
        self.set_zero()
        self.step("OK,ZERO\nSTATE,READY,0,0,0,0\n")
        self.app.a_sign.set("+1")
        self.app.b_sign.set("+1")

    def set_points(self, lines):
        self.app.points.delete("1.0", "end")
        self.app.points.insert("1.0", lines)
        self.root.update_idletasks()

    def start_upload(self):
        self.set_points("0,0.5")
        self.button("Run targets").invoke()
        self.assertEqual(self.app.session.pending, "CLEAR")

    def start_motion(self):
        self.start_upload()
        self.step("OK,CLEAR\n")
        self.assertEqual(self.app.session.pending, "ADD")
        self.step("OK,ADD\n")
        self.assertEqual(self.app.session.pending, "RUN")
        self.step("OK,RUN\n")
        self.assertTrue(self.app.session.running)

    def test_set_zero_does_not_open_modal_during_upload_or_run(self):
        self.ready()
        self.start_upload()
        with patch("plotter.messagebox.askokcancel", return_value=False) as dialog:
            zero = self.button("Set manual zero")
            self.assertTrue(zero.instate(["disabled"]))
            zero.invoke()
            self.app.set_zero()
            dialog.assert_not_called()
            self.step("OK,CLEAR\n")
            self.step("OK,ADD\n")
            self.step("OK,RUN\n")
            zero = self.button("Set manual zero")
            self.assertTrue(zero.instate(["disabled"]))
            zero.invoke()
            self.app.set_zero()
            dialog.assert_not_called()
        self.assertFalse(self.button("Stop").instate(["disabled"]))

    def test_stop_reports_request_immediately_and_ack_only_after_reply(self):
        self.ready()
        self.start_upload()
        self.button("Stop").invoke()
        self.assertEqual(self.opened["COM3"].outgoing[-1], "STOP")
        requested = self.displayed_text()
        self.assertRegex(requested, r"(?i)Stop (requested|sent)|已请求停止")
        self.assertNotRegex(requested, r"(?i)\bStopped\b|已停止")
        self.step("OK,CLEAR\nSTATE,UNHOMED,0,0,0,0\n")
        self.assertRegex(self.displayed_text(), r"(?i)Stop (requested|sent)|已请求停止")
        self.assertFalse(any(command.startswith("RUN,") for command in self.opened["COM3"].outgoing))
        self.step("OK,STOP\n")
        self.assertRegex(self.displayed_text(), r"(?i)\bStopped\b|已停止")

    def test_fault_before_stop_ack_does_not_hide_stop_request_or_fault_reason(self):
        self.ready()
        self.start_motion()
        self.step("STATE,RUNNING,0,1.928,0,8\n")
        prior = self.app.actual.copy()
        self.button("Stop").invoke()
        self.step("FAULT,TRACKING\nSTATE,FAULT,0,1.928,0,8\n")
        self.assertRegex(self.displayed_text(), r"(?i)Stop (requested|sent)|已请求停止")
        self.assertIn("TRACKING", self.displayed_text())
        self.step("OK,STOP\nSTATE,UNHOMED,0,0,0,0\n")
        self.assertRegex(self.displayed_text(), r"(?i)\bStopped\b|已停止")
        self.assertIn("TRACKING", self.displayed_text())
        self.assertEqual(self.app.actual, prior)

    def test_selector_is_locked_on_the_active_port_and_cleared_without_ports(self):
        self.connect()
        self.assertEqual(self.app.ports.get(), "COM3")
        self.assertTrue(self.app.ports.instate(["disabled"]))
        self.assert_inside_window(self.app.ports)
        self.button("Disconnect").invoke()
        self.assertTrue(self.opened["COM3"].closed)
        self.devices.clear()
        self.button("Refresh").invoke()
        self.assertEqual(self.app.ports.get(), "")

    def test_enumeration_error_clears_port_and_displays_the_reason(self):
        self.assertEqual(self.app.ports.get(), "COM3")
        list_ports = sys.modules["serial.tools"].list_ports
        with patch.object(list_ports, "comports", side_effect=OSError("Enumeration failed")):
            self.button("Refresh").invoke()
        self.assertEqual(self.app.ports.get(), "")
        self.assertIn("Enumeration failed", self.label_text(self.app.status_label))

    def test_unreferenced_replacement_port_cannot_add_to_previous_trace(self):
        self.ready()
        self.start_motion()
        self.step("STATE,RUNNING,0,1.928,0,8\n")
        prior = self.app.actual.copy()
        self.assertEqual(len(prior), 2)
        self.button("Disconnect").invoke()
        self.connect("COM9")
        self.step("STATE,UNHOMED,4,3.855,2,16\n")
        self.assertEqual(self.app.actual, prior)
        self.assertRegex(self.app.feedback.get(), r"4\.00.*2.*3\.(?:85|86).*16")
        self.assertNotRegex(self.app.feedback.get(), r"\b[XY]\s*[+-]?\d")

    def test_cancel_and_rejected_zero_preserve_recorded_trace(self):
        self.ready()
        self.start_motion()
        self.step("STATE,RUNNING,0,1.928,0,8\n")
        self.step("DONE\nSTATE,READY,0,1.928,0,8\n")
        prior = self.app.actual.copy()
        self.assertEqual(len(prior), 2)
        sent = len(self.opened["COM3"].outgoing)
        self.set_zero(confirm=False)
        self.assertEqual(len(self.opened["COM3"].outgoing), sent)
        self.assertEqual(self.app.actual, prior)
        self.set_zero()
        self.step("ERR,ZERO,ENCODER_MOVING\nSTATE,READY,0,1.928,0,8\n")
        self.assertIn("ENCODER_MOVING", self.displayed_text())
        self.assertEqual(self.app.actual, prior)

    def test_acknowledged_zero_starts_a_new_reference_without_mutating_history(self):
        self.ready()
        self.start_motion()
        self.step("STATE,RUNNING,0,1.928,0,8\n")
        self.step("DONE\nSTATE,READY,0,1.928,0,8\n")
        prior = self.app.actual.copy()

        self.set_zero()
        self.assertEqual(self.app.actual, prior)
        self.step("OK,ZERO\n")
        self.assertFalse(self.app.session.ready(self.now))
        self.step("STATE,READY,0,0,0,0\n")
        self.assertTrue(self.app.session.ready(self.now))
        self.assertEqual(self.app.actual, prior)

        self.start_motion()
        self.assertEqual(self.app.actual, [(0.0, 0.0)])
        self.step("STATE,RUNNING,0,-1.928,0,-8\n")
        self.assertLess(self.app.actual[-1][0], 0)
        self.assertGreater(prior[-1][0], 0)

    def test_batched_and_separate_telemetry_keep_the_same_out_and_back(self):
        self.ready()
        samples = [
            "STATE,RUNNING,0,0,0,0\n",
            "STATE,RUNNING,0,1.928,0,8\n",
            "STATE,RUNNING,0,0,0,0\n",
        ]
        terminal = "DONE\nSTATE,READY,0,0,0,0\n"
        self.start_motion()
        for event in [*samples, terminal]:
            self.step(event)
        separate = self.app.actual.copy()
        self.assertEqual(len(separate), 3)
        self.assertTrue(isclose(separate[1][0], 1.68, abs_tol=0.01))
        self.assertEqual(separate[0], separate[-1])

        self.start_motion()
        with patch.object(self.app, "draw", wraps=self.app.draw) as redraw:
            self.step("".join(samples) + terminal, layout=False)
            self.assertLessEqual(redraw.call_count, 1)
        self.root.update_idletasks()
        self.assertEqual(self.app.actual, separate)
        canvas = self.app.canvas
        traces = []
        for item in canvas.find_all():
            coords = canvas.coords(item)
            if canvas.type(item) == "line" and len(coords) == 6:
                if coords[:2] == coords[-2:] and coords[2] > coords[0]:
                    traces.append(item)
        self.assertEqual(len(traces), 1)
        trace_color = canvas.itemcget(traces[0], "fill")

        self.set_points("0,0.5")
        self.button("Preview").invoke()
        self.root.update_idletasks()
        self.assertEqual(self.app.graph_mode.get(), "plan")
        self.assertEqual(self.app.actual, separate)
        self.assertFalse(any(canvas.itemcget(item, "fill") == trace_color
                             for item in canvas.find_all() if canvas.type(item) == "line"))

        trace_button = next(w for w in self.widgets() if isinstance(w, ttk.Radiobutton)
                            and w.cget("text") == "Encoder trace")
        trace_button.invoke()
        self.root.update_idletasks()
        self.assertTrue(any(canvas.itemcget(item, "fill") == trace_color
                            for item in canvas.find_all() if canvas.type(item) == "line"))

    def test_upload_progress_and_job_targets_survive_edits(self):
        self.ready()
        self.set_points("0,1.5")
        self.button("Run targets").invoke()
        self.assertIn("Uploading 0/2", self.displayed_text())
        snapshot = self.app.task_list.get("1.0", "end-1c")
        self.assertRegex(snapshot, r"\b1\.50*\b")
        self.assertEqual(self.app.task_list.cget("state"), "disabled")

        self.set_points("0,-1.5")
        self.assertTrue(self.button("Run targets").instate(["disabled"]))
        self.assertTrue(self.button("Preview").instate(["disabled"]))
        self.step("OK,CLEAR\n")
        self.step("OK,ADD\n")
        self.assertIn("Uploading 1/2", self.displayed_text())
        self.assertEqual(self.app.task_list.get("1.0", "end-1c"), snapshot)

        self.step("OK,ADD\n")
        commands = self.opened["COM3"].outgoing
        uploaded = [float(command.split(",")[1]) for command in commands if command.startswith("ADD,")]
        self.assertEqual(len(uploaded), 2)
        self.assertTrue(all(angle > 0 for angle in uploaded))
        self.assertEqual(commands[-1], "RUN,0,0")

    def test_jog_shows_absolute_targets_and_preserves_the_other_axis(self):
        jogs = [self.button(text) for text in ("A −4°", "A +4°", "B −4°", "B +4°")]
        self.assertTrue(all(button.instate(["disabled"]) for button in jogs))
        self.ready()
        self.step("STATE,READY,4,0,2,0\n")
        self.assertTrue(all(not button.instate(["disabled"]) for button in jogs))
        self.button("B +4°").invoke()
        self.assertEqual(self.app.session.pending, "CLEAR")
        self.step("OK,CLEAR\n")
        _, axis_a, axis_b, *_ = self.opened["COM3"].outgoing[-1].split(",")
        self.assertEqual((float(axis_a), float(axis_b)), (4.0, 4.0))

    def test_completion_recovery_and_timeout_have_distinct_status(self):
        self.ready()
        self.start_motion()
        self.step("DONE\nSTATE,READY,0,0,0,0\n")
        self.assertRegex(self.displayed_text(), r"(?i)trajectory complete|已完成")

        self.start_motion()
        self.step("STATE,READY,0,0,0,0\n")
        self.assertRegex(self.displayed_text(), r"(?i)unconfirmed|结果未确认")
        self.now += 2.01
        self.step()
        self.assertIsNone(self.app.session)
        self.assertTrue(self.opened["COM3"].closed)
        self.assertRegex(self.displayed_text(), r"(?i)timed out|timeout|超时")

    def test_status_and_stop_fit_minimum_window_at_desktop_scaling(self):
        self.assertEqual((self.root.winfo_width(), self.root.winfo_height()), (760, 490))
        self.assertGreater(float(self.root.tk.call("tk", "scaling")), 0)
        self.ready()
        self.start_motion()
        self.step("FAULT,TRACKING\nSTATE,FAULT,0,0,0,0\n")
        self.assert_inside_window(self.button("Stop"))
        labels = [w for w in self.widgets() if isinstance(w, ttk.Label)]
        fault_label = next(w for w in labels if "TRACKING" in self.label_text(w))
        self.assert_inside_window(fault_label)
        feedback = next(w for w in labels if "counts" in self.label_text(w))
        self.assert_inside_window(feedback)
        self.button("Preview").invoke()
        self.root.update_idletasks()
        self.assertIn("TRACKING", self.displayed_text())
        self.assert_inside_window(fault_label)


if __name__ == "__main__":
    unittest.main()
