"""Input handling and exact preflight for the KEATS2 interface."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

from plotter import EXPERIMENTS
from test_s2_ui import UIHarness
from test_s2_protocol import BOOT, UID, Port


class PlotterInputTests(UIHarness):
    def test_connect_button_uses_selected_mock_port_and_rejects_r3(self):
        self.port = Port()
        self.port.close = lambda: None
        self.port.rx.extend(b"\xff\x00")
        self.port.reset_input_buffer = Mock(side_effect=self.port.rx.clear)
        self.boot = BOOT
        self.app.port_selector.current(0)
        with patch("plotter.serial.Serial", return_value=self.port) as serial, patch(
                "plotter.time.sleep", side_effect=lambda _: self.port.rx.extend(b"late STATE")) as delay:
            self.app.connect_button.invoke()
        serial.assert_called_once_with("MOCK", 115200, timeout=0, write_timeout=.1)
        delay.assert_called_once_with(0.3)
        self.port.reset_input_buffer.assert_called_once_with()
        self.assertFalse(self.port.rx)
        self.app.show_message("Waiting")
        self.assertNotIn("Upgrade", self.app.status.get())
        self.app.poll()
        self.receive(f"HELLO,4,120,KEATS1,{UID},{BOOT}", self.state(gen=0))
        self.app.jog_buttons["B", -1].invoke()
        self.app.run_button.invoke()
        self.assertTrue(self.app.jog_buttons["B", -1].instate(["disabled"]))
        self.assertFalse(any(line.startswith((b"JOG,", b"CLEAR,", b"RUN,")) for line in self.port.tx))

    def test_failed_input_reset_closes_port_before_session(self):
        port = Mock()
        port.reset_input_buffer.side_effect = OSError("reset failed")
        self.app.port_selector.current(0)
        with patch("plotter.serial.Serial", return_value=port), patch("plotter.Session") as session:
            self.app.connect_button.invoke()
        session.assert_not_called()
        port.close.assert_called_once_with()
        self.assertIsNone(self.app.ser)
        self.assertIn("reset failed", self.app.diagnostic.get())

    def test_experiment_button_previews_until_run_is_pressed(self):
        self.load_slot()
        prior = self.port.tx.copy()
        buttons = self.app.run_button.master.winfo_children()
        for label in (*tuple(EXPERIMENTS)[1:], "Mirror X"):
            next(button for button in buttons if button.cget("text") == label).invoke()
            self.assertEqual(self.port.tx, prior)
        self.assertTrue(self.app.preview_valid(self.now))
        self.app.run_button.invoke()
        self.assertEqual(len(self.port.tx), len(prior) + 1)
        self.assertTrue(self.port.tx[-1].startswith(b"CLEAR,"))

    def test_selected_duration_and_fixed_inward_pulse_from_a_single_mark(self):
        self.connect()
        self.app.count_selectors["B"].current(0)
        self.app.jog_buttons["B", 1].invoke()
        q = self.request("JOG")[3]
        self.assertEqual(self.request("JOG")[7:], ["50", "55", "2"])
        self.e += 1
        self.receive(f"OK,JOG,{self.boot},1,{q},{self.e},100,201,1,1,1,1,55000,TIMER",
                     self.state((100, 201)))
        self.begin_calibration()
        self.mark("AMIN", (70, 200), 1)
        self.mark("AMAX", (130, 200), 3)
        self.mark("BMIN", (100, 160), 7)
        self.mark("BMAX", (100, 204), 15)
        self.app.count_selectors["B"].current(1)
        self.assertFalse(self.path.exists())
        self.assertIn("inward retreat", self.app.position.get())
        self.assertEqual([key for key, button in self.app.jog_buttons.items()
                          if not button.instate(["disabled"])], [("B", -1)])
        self.app.jog_buttons["B", -1].invoke()
        self.assertEqual(self.request("JOG")[5:], ["B", "-1", "50", "45", "1"])
        self.assertIn("B axis · 50 PWM / 45 ms", self.app.diagnostic.get())

    def test_tk_space_binding_suppresses_repeated_jog(self):
        self.connect()
        button = self.app.jog_buttons["B", 1]
        # Invoke the registered Tk callbacks with event substitutions on the withdrawn root.
        for widget, binding, event_type, repeats in (
                (button, "<KeyPress-space>", "2", 5), (self.root, "<KeyRelease>", "3", 1)):
            command = widget.bind(binding).split("[", 1)[1].split()[0]
            fields = ["0"] * 19
            fields[12], fields[14], fields[15] = "space", str(button), event_type
            for _ in range(repeats):
                self.root.tk.call(command, *fields)
        self.assertEqual(self.request("JOG")[5:7], ["B", "1"])
        self.assertEqual(sum(line.startswith(b"JOG,") for line in self.port.tx), 1)

    def test_key_hold_double_click_and_pending_never_queue_jog(self):
        self.connect()
        event = SimpleNamespace(keysym="Up", widget=self.root)
        self.app.key_press(event)
        self.assertIsNone(self.app.mark_dialog)
        req = self.request("JOG")
        for _ in range(8):
            self.app.key_press(event)
            self.app.jog_buttons["A", 1].invoke()
            self.app.jog_buttons["B", 1].invoke()
        self.app.key_release(event)
        self.e += 1
        self.receive(f"OK,JOG,{self.boot},1,{req[3]},{self.e},101,200,2,2,2,1,5000,STEP",
                     self.state((101, 200)))
        self.app.key_press(event)
        self.app.key_release(event)
        self.app.jog_buttons["A", 1].invoke()
        self.assertEqual(len([line for line in self.port.tx if line.startswith(b"JOG,")]), 1)
        self.now += .5
        self.receive(self.state((101, 200)))
        self.app.key_press(event)
        self.app.key_release(event)
        self.assertIsNone(self.app.mark_dialog)
        self.assertEqual(len([line for line in self.port.tx if line.startswith(b"JOG,")]), 2)

    def test_preview_loads_presets_and_mirror_without_serial_writes(self):
        single, square = EXPERIMENTS
        self.app.select_experiment(single)
        self.assertEqual(self.app.preview[3], [(0, 0), (1, 1)])
        self.app.select_experiment(square)
        self.app.flip(0)
        self.assertEqual(self.app.preview[3][-5:], [(0, 0), (-2, 0), (-2, 2), (0, 2), (0, 0)])
        doc = self.load_slot()
        prior = list(self.port.tx)
        self.app.select_experiment(square)
        self.assertEqual(self.port.tx, prior)
        self.assertTrue(self.app.preview_valid(self.now))
        self.e += 1
        self.receive(self.state((101, 200), mode="READY", cfg=doc["revision"]))
        self.assertFalse(self.app.preview_valid(self.now))
        self.app.run_path()
        self.assertEqual(self.port.tx, prior)
        self.app.preview_path()
        self.assertNotEqual(self.app.preview[3][0], (0, 0))
        self.assertIn((0, 0), self.app.preview[3])
        self.now += .351
        self.assertFalse(self.app.preview_valid(self.now))

    def test_mark_and_jog_disable_when_telemetry_is_stale(self):
        self.connect()
        prior = list(self.port.tx)
        self.now += .350001
        self.app.update_controls(self.now)
        self.app.jog_buttons["A", -1].invoke()
        self.app.teach_button.invoke()
        self.assertEqual(self.port.tx, prior)
