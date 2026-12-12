"""KEATS2 Plotter control, teaching, and experiment replay."""
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import time
import tkinter as tk
from tkinter import filedialog, ttk

import serial
from serial.tools import list_ports

from kinematics import forward, plan_path
from protocol import JOG_PULSES, INWARD_PULSE, JogDone, Session, center_jog_pulse
from run_log import (
    CSV_COLUMNS, RunRecord, SaveCsvDialog, degrees, read_record, replay_times, trajectory, unwrap,
)
import travel_profile as profiles
from travel_wizard import LINK_WARNING, MARK_LABELS, TravelWizard, error_text

EXPERIMENTS = {
    "Exp 1: Point (1,1) mm": ((0, 0), (1, 1)),
    "Exp 2: Square 2 mm": ((0, 0), (2, 0), (2, 2), (0, 2), (0, 0)),
}
JOG_KEYS = dict(Up=("A", 1), Down=("A", -1), Left=("B", -1), Right=("B", 1))
@dataclass
class HeldJog:
    source: object
    direction: tuple[str, int]
    preset: int
    generation: int
    q: int
    reserve_before: int
    acknowledged: JogDone | None = None
    repeat_scheduled: bool = False


@dataclass(frozen=True)
class CanvasGeometry:
    ox: float
    oy: float
    scale: float

    def to_pixels(self, x, y):
        return self.ox + x * self.scale, self.oy - y * self.scale

    def to_mm(self, x, y):
        return (x - self.ox) / self.scale, (self.oy - y) / self.scale


BLUE = "#2165ba"
ORANGE = "#d46510"
STOP_WARNING = "STOP unconfirmed · Unplug 12 V"


def square_points(side):
    """Start and close at paper zero, at the midpoint of the first edge."""
    half = side / 2
    return ((0, 0), (half, 0), (half, side), (-half, side), (-half, 0), (0, 0))


class PlotterApp:
    def __init__(self, root, *, profile_path=None, clock=None):
        self.root = root
        self.clock = clock or time.monotonic
        self.profile_path = profile_path
        self.ser = self.session = self.wizard = None
        self.disconnect_pending = False
        self.board_boot = self.board_ms = None
        self.closed = False
        self.poll_id = None
        self.held_keys = set()
        self.held_jog = None
        self.mark_dialog = None
        self.last_hold_press = float("-inf")
        self.last_click = {}
        self.preview = self.record = self.active_run = None
        self.jog_rows = []
        self.display_probe = self.diag_deadline = None
        self.replay = None
        self.experiment = "Canvas points"
        self.points = ()
        self.mapping = None
        self.pen_snapshot = None
        self.offline_profile = None
        self.mirror = [1, 1]
        self.stop_unconfirmed = False
        self.status = tk.StringVar(root, "Disconnected")
        self.position = tk.StringVar(root, "Waiting for encoder feedback")
        self.diagnostic = tk.StringVar(root)
        try:
            self.offline_profile = profiles.preview_profile(profile_path)
        except (OSError, ValueError) as error:
            self.diagnostic.set(error_text(error))
        self.port = tk.StringVar(root)
        self.assembly = tk.StringVar(root, "plotter")
        self.assembly.trace_add("write", self.assembly_changed)
        root.title("Plotter · KEATS2")
        root.minsize(740, 540)

        connection = ttk.Frame(root, padding=8)
        connection.pack(fill="x")
        self.port_selector = ttk.Combobox(connection, textvariable=self.port, state="readonly", width=18)
        self.port_selector.pack(side="left")
        self.button(connection, "Refresh ports", self.refresh_ports)
        self.connect_button = self.button(connection, "Connect", self.toggle_connection)
        self.stop_button = self.button(connection, "STOP", self.stop)
        self.clear_fault_button = self.button(connection, "Clear fault", lambda: self.wizard_action("clear_fault"))
        status_row = ttk.Frame(root, padding=(8, 0))
        status_row.pack(fill="x")
        ttk.Label(status_row, text="Status").pack(side="left", padx=(0, 8))
        ttk.Label(status_row, textvariable=self.status).pack(side="left")
        ttk.Label(root, textvariable=self.position, padding=(8, 4)).pack(anchor="w")
        ttk.Label(root, textvariable=self.diagnostic, wraplength=720, padding=(8, 0)).pack(anchor="w")

        controls = ttk.Frame(root, padding=(8, 0))
        controls.pack(fill="x")
        self.jog_buttons, self.count_selectors = {}, {}
        for axis, options in JOG_PULSES.items():
            row = ttk.Frame(controls)
            row.pack(anchor="w")
            ttk.Label(row, text=f"{axis} axis · {options[2][0]} PWM").pack(side="left")
            for direction in (-1, 1):
                if direction == 1:
                    selector = ttk.Combobox(row, values=tuple(options), state="readonly", width=4)
                    self.count_selectors[axis] = selector
                    selector.current(0)
                    selector.pack(side="left")
                    ttk.Label(row,text="counts").pack(side="left")
                    selector.bind("<<ComboboxSelected>>", self.changed_counts)
                key = axis, direction
                button = self.button(row,axis + ("−" if direction < 0 else "+"),
                                     lambda key=key: self.jog(*key))
                self.jog_buttons[key] = button
                button.bind("<ButtonPress-1>",lambda event,key=key: self.press_jog(event.widget,key))
                button.bind("<ButtonRelease-1>",self.release_mouse_jog)
                button.bind("<Leave>",self.release_mouse_jog)
                for name in ("space","Return"):
                    button.bind(f"<KeyPress-{name}>",lambda event,key=key: self.key_jog(event.keysym,key))
        self.jog_hint = ttk.Label(controls)
        self.jog_hint.pack(side="left")


        binding = ttk.Frame(root, padding=(8, 0))
        binding.pack(fill="x")
        self.reuse_button = self.button(binding, "Reuse at marks", lambda: self.wizard_action("reuse"))
        self.paper_button = self.button(binding, "Change paper zero", lambda: self.wizard_action("begin_paper"))
        self.recalibrate_button = self.button(binding, "Recalibrate assembly",
                                              lambda: self.wizard_action("begin_recalibration"))
        self.teach = ttk.Frame(root, padding=(8, 4))
        self.teach_button = self.button(self.teach, "", self.teach_step)
        self.cancel_teach_button = self.button(self.teach, "Cancel", self.cancel_teaching)
        self.assembly_frame = ttk.Frame(root, padding=(8, 4))
        ttk.Label(self.assembly_frame, text="Assembly").pack(side="left", padx=(0, 4))
        self.assembly_entry = ttk.Entry(self.assembly_frame, textvariable=self.assembly, width=22)
        self.assembly_entry.pack(side="left")
        self.setup = ttk.Frame(root, padding=(8, 4))
        self.setup.pack(fill="x")
        ttk.Label(self.setup, text="Paper ↑ A (Y)   → B (X)").pack(side="left", padx=4)
        experiments = ttk.Frame(root, padding=(8, 4))
        experiments.pack(fill="x")
        for name in tuple(EXPERIMENTS)[1:]:
            # Selecting or mirroring a preset only previews; Run is the sole start action.
            self.button(experiments, name, lambda name=name: self.select_experiment(name))
        self.button(experiments, "Mirror X", lambda: self.flip(0))
        self.button(experiments, "Mirror Y", lambda: self.flip(1))
        self.button(experiments, "Preview", self.preview_path)
        self.run_button = self.button(experiments, "Run", self.run_path)
        custom = ttk.Frame(root, padding=(8, 0))
        custom.pack(fill="x")
        ttk.Label(custom, text="Square side (mm)").pack(side="left")
        self.square_size = ttk.Combobox(custom, values=tuple(range(1, 41)), width=4, state="readonly")
        self.square_size.pack(side="left", padx=4)
        self.square_size.bind("<<ComboboxSelected>>", self.select_square)
        self.button(custom, "Return to zero", self.select_origin)
        ttk.Label(custom, text="Paper zero is the midpoint of the first edge.").pack(side="left")
        exports = ttk.Frame(root, padding=(8, 0))
        exports.pack(fill="x")
        self.button(exports, "Export CSV", self.export_csv)
        self.button(exports, "Replay CSV", self.load_csv)
        ttk.Label(exports, text="Blue: planned     Orange: encoder estimate").pack(side="left", padx=12)
        self.undo_button = self.button(exports, "Undo point", lambda: self.edit_points(self.points[:-1]))
        self.clear_points_button = self.button(exports, "Clear points", lambda: self.edit_points(()))
        self.canvas = tk.Canvas(root, background="white", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas.bind("<Button-1>", self.add_canvas_point)
        self.canvas.bind("<Configure>", lambda event: self.draw())
        root.bind("<KeyPress>", self.key_press)
        root.bind("<KeyRelease>", self.key_release)
        root.bind("<FocusOut>", self.focus_out)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh_ports()
        self.update_controls(self.clock())
        self.poll_id = root.after(25, self.poll_tick)

    @staticmethod
    def button(parent, label, command):
        button = ttk.Button(parent, text=label, command=command)
        button.pack(side="left", padx=(0, 4))
        return button

    def refresh_ports(self):
        if self.ser:
            return
        try:
            values = tuple(info.device for info in list_ports.comports())
        except OSError as error:
            values = ()
            self.diagnostic.set(error_text(error))
        self.port_selector.configure(values=values)
        if self.port.get() not in values:
            self.port.set(values[0] if values else "")

    def toggle_connection(self):
        if self.ser:
            if self.session.link_terminated:
                self.disconnect()
            elif not self.disconnect_pending:
                self.disconnect_pending = True
                self.stop()
                self.set_status("Disconnecting · Waiting for STOP")
            return
        if not self.port.get():
            self.set_status("Select a port")
            return
        try:
            self.attach(serial.Serial(self.port.get(), 115200, timeout=0, write_timeout=.1))
        except OSError as error:
            self.diagnostic.set(error_text(error))

    def attach(self, port):
        self.cancel_mark()
        self.held_jog = None
        self.ser = port
        self.session = Session(port, self.clock())
        self.wizard = TravelWizard(self.session, self.profile_path)
        self.assembly.set(self.wizard.assembly)
        self.board_boot = self.board_ms = None
        self.preview = self.replay = None
        self.pen_snapshot = None
        self.last_click.clear()
        self.jog_rows.clear()
        self.display_probe = self.diag_deadline = None
        self.reset_counts()
        self.diagnostic.set("")
        self.set_status("Checking board and STOP")
        self.update_controls(self.clock())
        self.draw()

    def disconnect(self, confirmed=False):
        self.cancel_mark()
        self.held_jog = None
        if self.session:
            now = self.clock()
            if not confirmed:
                self.session.stop(now)
            self.finish("STOP", "DISCONNECT" if confirmed else "DISCONNECT_UNCONFIRMED", now)
            try:
                self.ser.close()
            except OSError:
                pass
        self.ser = self.session = self.wizard = self.preview = None
        self.disconnect_pending = False
        self.position.set("Waiting for encoder feedback")
        if confirmed:
            self.stop_unconfirmed = False
        self.set_status("Disconnected by operator" if confirmed else STOP_WARNING)
        try:
            self.offline_profile = profiles.preview_profile(self.profile_path)
        except (OSError, ValueError) as error:
            self.offline_profile = None
            self.diagnostic.set(error_text(error))
        self.update_controls(self.clock())
        self.draw()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.poll_id is not None:
            self.root.after_cancel(self.poll_id)
            self.poll_id = None
        self.disconnect()
        # Drain pending ttk geometry/theme work before destroying the interpreter's window.
        self.root.update_idletasks()
        self.root.destroy()

    def stop(self):
        self.cancel_mark()
        self.held_jog = None
        if self.session and not self.session.link_terminated:
            now = self.clock()
            self.session.stop(now)
            self.wizard.clear()
            self.preview = None
            self.set_status("STOP requested")
            self.update_controls(now)

    def key_press(self, event):
        if event.keysym not in JOG_KEYS or isinstance(event.widget, (ttk.Combobox, ttk.Entry)):
            return
        return self.key_jog(event.keysym, JOG_KEYS[event.keysym])

    def key_jog(self, keysym, direction):
        if keysym not in self.held_keys:
            self.held_keys.add(keysym)
            if keysym in JOG_KEYS:
                self.press_jog(keysym, direction)
            else:
                self.jog(*direction)
        return "break"

    def key_release(self, event):
        self.held_keys.discard(event.keysym)
        self.release_jog(event.keysym)
        if event.keysym in ("space", "Return") and event.widget in self.jog_buttons.values():
            return "break"

    def focus_out(self, event):
        if self.held_jog:
            self.release_jog(self.held_jog.source)
        # An OS repeat after refocus must still wait for the original key release.

    def counts(self, axis):
        return int(self.count_selectors[axis].get())

    def changed_counts(self, *_):
        self.held_jog = None
        if self.session:
            self.session.segment = None
        self.cancel_mark()
        self.update_controls(self.clock())

    def reset_counts(self):
        for selector in self.count_selectors.values():
            selector.current(0)

    def assembly_changed(self, *_):
        if self.session:
            pending = self.session.pending
            if self.held_jog or self.session.traversed or any(self.session.jog_passes.values()) or (pending and pending.op == "JOG"):
                self.stop()
            self.session.reset_trials()
        self.held_jog = None
        self.cancel_mark()

    def press_jog(self, source, direction):
        now = self.clock()
        if self.held_jog:
            if direction != self.held_jog.direction:
                self.release_jog(self.held_jog.source)
            return "break"
        if now - self.last_hold_press < .45:
            return "break"
        preset = self.counts(direction[0])
        repeatable = self.wizard and self.wizard.can_jog(*direction, now, preset=preset)
        index = profiles.GUARD_DIRECTIONS.index(direction)
        repeatable = repeatable and not self.wizard.outside()
        reserve_before = self.session.observed_guards[index] if repeatable else None
        q = self.jog(*direction)
        if q is not None:
            self.last_hold_press = now
            if repeatable:
                self.held_jog = HeldJog(source, direction, preset, self.session.generation,
                                        q, reserve_before)
                self.set_status('Holding jog · Release to stop repeating')
            else:
                self.set_status('Inward retreat')
        return "break"

    def release_jog(self, source):
        if self.held_jog and self.held_jog.source == source:
            self.held_jog = None
            self.session.segment = None
            self.set_status('Jog repeat stopped')

    def release_mouse_jog(self, event):
        self.release_jog(event.widget)
        if event.type == tk.EventType.ButtonRelease:
            return "break"

    def continue_jog(self, events, now):
        hold = self.held_jog
        if hold is None:
            return
        index = profiles.GUARD_DIRECTIONS.index(hold.direction)
        if (self.disconnect_pending or self.session.link_terminated or
                self.session.generation != hold.generation or
                self.counts(hold.direction[0]) != hold.preset or
                any(event.kind in ("error", "fault", "stopped") for event in events)):
            self.held_jog = None
            return
        ready = False
        for event in events:
            if event.kind == "jog_done" and event.q == hold.q and event.gen == hold.generation:
                _, _, step = center_jog_pulse(*hold.direction, hold.preset)
                if event.data.why != "STEP" or event.reason or event.data.peak - step > hold.reserve_before:
                    self.held_jog = None
                    if event.reason == "POSITION_MISMATCH":
                        self.set_status("Jog repeat stopped")
                        self.show_diagnostic("Encoder displacement differs from the jog reply · Repeat stopped")
                    elif event.reason or event.data.peak - step > hold.reserve_before:
                        self.set_status("Release and press again")
                        self.show_diagnostic("Coast recorded. Release and press again · Repeat stopped")
                    else:
                        self.show_message(self.wizard.message)
                    return
                if self.session.observed_guards[index] > hold.reserve_before:
                    self.held_jog = None
                    self.set_status("Update coast margins")
                    self.show_diagnostic("Coast recorded. Release and press again · Safety margin increased")
                    return
                hold.acknowledged = event.data
            elif (hold.acknowledged and event.kind == "state" and
                  event.data.g == hold.generation and event.data is self.session.last_state):
                ack = hold.acknowledged
                if event.data.e != ack.e or event.data.raw != (ack.rA, ack.rB):
                    self.held_jog = None
                    self.set_status("Jog repeat stopped")
                    self.show_diagnostic("Jog reply and current position differ · Repeat stopped")
                    return
                ready = not (event.data.pa or event.data.pb)
        if ready and not hold.repeat_scheduled:
            hold.repeat_scheduled = True
            self.root.after_idle(self.repeat_held_jog, hold)

    def repeat_held_jog(self, hold):
        # Give queued release, leave and focus events priority over a new write.
        if self.held_jog is not hold:
            return
        now = self.clock()
        state = self.session.last_state
        ack = hold.acknowledged
        index = profiles.GUARD_DIRECTIONS.index(hold.direction)
        if (self.disconnect_pending or self.session.link_terminated or
                self.session.generation != hold.generation or self.counts(hold.direction[0]) != hold.preset or
                not state or state.g != hold.generation or not ack or
                state.e != ack.e or state.raw != (ack.rA, ack.rB) or
                not self.wizard.can_jog(*hold.direction, now, preset=hold.preset) or
                self.wizard.outside()):
            self.held_jog = None
            self.set_status("Jog repeat stopped")
            self.show_diagnostic("Repeat stopped · Check limits, margins and jog permission")
            return
        reserve_before = self.session.observed_guards[index]
        q = self.jog(*hold.direction, repeat=True)
        if q is None:
            self.held_jog = None
        else:
            hold.q = q
            hold.reserve_before = reserve_before
            hold.acknowledged = None
            hold.repeat_scheduled = False

    def jog(self, axis, direction, *, repeat=False):
        if self.active_run or self.mark_dialog or not self.wizard:
            return
        now = self.clock()
        key = axis, direction
        if not repeat and (self.held_jog or now - self.last_click.get(key, float("-inf")) < .45):
            return
        preset = self.counts(axis)
        if not self.wizard.can_jog(axis,direction,now,preset=preset):
            return
        q = self.wizard_action("jog", axis, direction, preset=preset)
        request = self.session.pending
        if q is not None and request and request.op == "JOG" and request.q == q:
            self.last_click[key] = now
            pwm, limit_ms, step = request.args[3:6]
            if self.wizard.outside():
                self.count_selectors[axis].current(0)
            label = f"{axis} axis · {pwm} PWM / {limit_ms} ms · {step} counts"
            self.display_probe = self.session.generation, q, label
            self.diagnostic.set(f"{label} · Waiting for jog diagnostics")
            self.diag_deadline = now + 3
            return q

    def show_diagnostic(self, message):
        probe = self.diagnostic.get()
        if self.display_probe and probe.startswith(self.display_probe[2]):
            self.diagnostic.set(f"{probe.split(' | ', 1)[0]} | {message}")
        else:
            self.diagnostic.set(message)

    def set_status(self, message):
        if message == STOP_WARNING:
            self.stop_unconfirmed = True
        if self.stop_unconfirmed:
            message = STOP_WARNING
        elif (self.session and self.session.last_state and self.session.last_state.mode == "FAULT"
              and message not in ("STOP requested", "Disconnecting · Waiting for STOP")):
            message = "Fault · Keep drives off"
        self.status.set(message)

    def show_message(self, message):
        self.show_diagnostic(message)
        if self.wizard.teaching or self.wizard.editing:
            self.set_status("Calibrating")
        elif self.session.last_state and self.session.last_state.mode == "FAULT":
            self.set_status("Fault · Keep drives off")
        elif self.wizard.profile:
            if self.session.exceeded_guard_directions:
                self.set_status("Update coast margins")
            else:
                self.set_status("Ready" if self.session.ready(self.clock()) else "Connected · Run unavailable")
        elif self.wizard.can_reuse(self.clock()):
            self.set_status("Align both axes at their marks")
        elif message.startswith("STOP confirmed"):
            self.set_status("STOP confirmed")
        else:
            self.set_status("Connected · Run unavailable")

    def wizard_action(self, action, *args, **options):
        if self.wizard is None:
            return
        now = self.clock()
        message = self.wizard.message
        if action == "begin_recalibration":
            self.held_jog = None
        try:
            result = getattr(self.wizard, action)(*args, now, **options)
        except (OSError, ValueError) as error:
            self.diagnostic.set(error_text(error))
            return
        self.preview = None
        if self.wizard.message != message:
            self.show_message(self.wizard.message)
        self.update_controls(now)
        self.draw()
        return result

    def teaching_options(self):
        if self.wizard:
            self.wizard.assembly = self.assembly.get()

    def mark(self, kind):
        wizard = self.wizard
        if self.mark_dialog or not wizard or not wizard.can_mark(kind, self.clock()):
            return
        self.held_jog = None
        if kind == "ZERO":
            self.teaching_options()
            self.wizard_action("mark", kind)
            return
        start = self.session.last_state
        anchor = wizard.anchor if wizard.profile and wizard.profile["revision"] == start.id else (0, 0)
        a, b = profiles.machine_counts(start.raw, anchor)
        dialog = self.mark_dialog = tk.Toplevel(self.root)
        dialog.title(MARK_LABELS[kind])
        dialog.transient(self.root)
        ttk.Label(dialog, padding=10, text=f"Current A {a} counts, B {b} counts. Confirm: {MARK_LABELS[kind]} here?"
                  "\nThis limit can only move inward until the next board reset.").pack()
        def confirm():
            self.cancel_mark()
            state = self.session.last_state if self.session else None
            if (self.wizard is not wizard or not state or not wizard.can_mark(kind, self.clock()) or
                    (state.b, state.g, state.e, state.raw, state.id) != (start.b, start.g, start.e, start.raw, start.id)):
                self.diagnostic.set("Position or reference changed. Confirm the limit again.")
                return
            self.teaching_options()
            self.wizard_action("mark", kind)
        self.button(dialog, "Cancel", self.cancel_mark).focus_set()
        self.button(dialog, "Confirm mark", confirm)
        dialog.protocol("WM_DELETE_WINDOW", self.cancel_mark)
        dialog.bind("<Escape>", lambda _: self.cancel_mark())
        self.update_controls(self.clock())

    def cancel_mark(self):
        if self.mark_dialog:
            self.mark_dialog.destroy()
            self.mark_dialog = None
            self.update_controls(self.clock())

    def teach_step(self):
        wizard = self.wizard
        if wizard.teaching and wizard.next_mark:
            self.mark(wizard.next_mark)
        elif wizard.editing:
            self.mark("ZERO")
        else:
            self.save_profile()

    def cancel_teaching(self):
        self.held_jog = None
        self.wizard_action("cancel")

    def save_profile(self):
        self.teaching_options()
        self.wizard_action("save")

    def select_experiment(self, name):
        if self.active_run:
            return
        self.square_size.set("")
        self.experiment = name
        self.points = EXPERIMENTS[name]
        self.mirror = [1, 1]
        self.preview_path()

    def select_origin(self):
        if self.active_run:
            return
        self.square_size.set("")
        self.experiment = "Return to paper zero"
        self.points = ((0, 0),)
        self.mirror = [1, 1]
        self.preview_path()

    def select_square(self, event=None):
        if self.active_run:
            return
        if self.square_size.current() < 0:
            return
        side = int(self.square_size.get())
        self.experiment = f"Square {side} mm"
        self.points = square_points(side)
        self.mirror = [1, 1]
        self.preview_path()

    def flip(self, axis):
        if self.active_run:
            return
        self.mirror[axis] *= -1
        self.preview_path()

    def workspace_profile(self):
        if self.wizard:
            return self.wizard.profile or self.wizard.original or self.wizard.bundled
        return self.offline_profile

    def checked_plan(self, doc, start, points):
        model = profiles.calibration(doc)
        segments = plan_path(start, points, model)
        for segment in segments:
            profiles.encoded_target(segment.angles, doc)
        return model, segments

    def paper_waypoints(self, points, *, canvas):
        mirrored = tuple((x * self.mirror[0], y * self.mirror[1]) for x, y in points)
        return ((0, 0), *mirrored) if canvas and mirrored else mirrored

    def edit_points(self, points):
        if self.active_run:
            return
        self.experiment = "Canvas points"
        self.points = points
        self.square_size.set("")
        self.preview = self.replay = None
        if points:
            x, y = self.paper_waypoints(points[-1:], canvas=False)[0]
            self.diagnostic.set(f"{len(points)} points · Last X {x:.2f} mm, Y {y:.2f} mm")
        else:
            self.diagnostic.set("Click the paper to add a point")
        self.update_controls(self.clock())
        self.draw()

    def add_canvas_point(self, event):
        if not self.mapping or self.active_run or self.replay:
            return
        x, y = self.mapping.to_mm(event.x, event.y)
        candidate = (*(self.points if self.experiment == "Canvas points" else ()),
                     (x * self.mirror[0], y * self.mirror[1]))
        doc = self.workspace_profile()
        try:
            if doc is None:
                raise ValueError("A travel profile is required")
            if self.wizard and (self.wizard.teaching or self.wizard.editing):
                raise ValueError("Finish or cancel calibration first")
            start = (0, 0)
            if self.wizard and self.wizard.profile and self.wizard.anchor is not None:
                raw = self.session.last_state.raw
                start = profiles.shaft_angles(profiles.machine_counts(raw, self.wizard.anchor), doc["zero"])
            points = self.paper_waypoints(candidate, canvas=True)
            self.checked_plan(doc, start, points)
        except ValueError as error:
            self.preview = None
            self.set_status("Point rejected")
            self.diagnostic.set(error_text(error))
            self.update_controls(self.clock())
            self.draw()
            return
        self.edit_points(candidate)

    def snapshot(self):
        state = self.session.last_state
        return state.b, state.g, state.id, state.e, state.raw

    def preview_path(self):
        if self.active_run:
            return
        self.replay = None
        self.preview = None
        now = self.clock()
        points = self.paper_waypoints(self.points, canvas=self.experiment == "Canvas points")
        try:
            if not points:
                raise ValueError("Click the paper to add a point")
            if self.wizard and (self.wizard.recalibrating or self.wizard.editing
                                or self.session.exceeded_guard_directions):
                raise ValueError(self.wizard.message)
            if self.session and self.wizard and self.wizard.profile and self.session.ready(now):
                doc = self.wizard.profile
                raw = self.session.last_state.raw
                start = profiles.shaft_angles(profiles.machine_counts(raw, self.wizard.anchor), doc["zero"])
                model, segments = self.checked_plan(doc, start, points)
                self.preview = (self.snapshot(), start, segments,
                                [forward(start, model), *(forward(s.angles, model) for s in segments)])
                if not segments:
                    self.set_status("Already at target")
                else:
                    note = ""
                    if start != (0, 0):
                        note = (" · Lift the pen before running the return" if len(points) == 1 else
                                " · Dashed approach to paper zero. For a clean approach, lift the pen "
                                "and run Return to zero separately.")
                    seconds = sum(s.duration_ms for s in segments) / 1000
                    self.set_status("Ready · Click Run")
                    self.diagnostic.set(f"{len(segments)} segments · {seconds:.1f} s planned{note}")
            elif self.wizard and self.wizard.profile and self.wizard.anchor is not None:
                raise ValueError("Run unavailable. Check READY and fresh feedback. At a limit, jog inward into the measured inner bounds and preview again.")
            else:
                doc = self.workspace_profile()
                if doc:
                    self.checked_plan(doc, (0, 0), points)
                self.preview = (None, None, (), list(points))
                self.set_status("Coordinate preview")
        except ValueError as error:
            self.diagnostic.set(error_text(error))
        self.update_controls(now)
        self.draw()

    def preview_valid(self, now):
        return bool(self.preview and self.preview[0] is not None and self.preview[2] and self.session
                    and self.wizard.profile and not (self.wizard.editing or self.wizard.recalibrating)
                    and self.session.ready(now)
                    and self.snapshot() == self.preview[0] and not self.active_run)

    def run_path(self):
        now = self.clock()
        if self.mark_dialog or not self.preview_valid(now):
            self.set_status("Preview required")
            self.diagnostic.set("Preview expired. Preview again.")
            return
        _, start, segments, _ = self.preview
        label = self.experiment
        if label == "Canvas points":
            label = "Exp 1: Canvas point" if len(self.points) == 1 else "Custom polyline"
        record = RunRecord(self.session.last_state, label, start, segments,
                           self.wizard.profile, self.wizard.anchor, now)
        self.record = self.active_run = record
        try:
            record.open(self.wizard.path.parent / "runs")
        except OSError as error:
            self.disk_error(error, now)
            self.active_run = None
            self.preview = None
            self.update_controls(now)
            self.draw()
            return
        try:
            job = self.session.run(segments, self.clock())
        except (OSError, ValueError) as error:
            self.finish("STOP", error_text(error), now)
            self.diagnostic.set(error_text(error))
        else:
            try:
                record.identify_plan(job)
            except OSError as error:
                self.disk_error(error, now)
        self.preview = None
        self.update_controls(now)
        self.draw()

    def disk_error(self, error, now):
        record = self.record
        if record.failed:
            return
        record.failed = True
        try:
            record.abandon_stream()
        except OSError:
            pass
        record.add("EVENT", now, event="EXPORT_ERROR", reason=error_text(error))
        if self.session:
            self.session.revoke(now, "EXPORT_ERROR")
            self.wizard.clear()
        self.set_status("Write failed · Export CSV")
        self.diagnostic.set(error_text(error))

    def finish(self, event, reason, now, **fields):
        record, self.active_run = self.active_run, None
        if record:
            try:
                record.add("EVENT", now, event=event, reason=reason, **fields)
                record.finish(now)
            except OSError as error:
                self.disk_error(error, now)

    def record_event(self, event):
        record = self.active_run
        if event.kind == "diagnostic":
            data = event.data
            edge = ("No encoder edge" if data.first_us == -1 else
                    f"First edge {data.first_us} µs {'after cutoff' if data.first_us > data.off_us else 'during pulse'}")
            window = bool(data.fault or data.first_us < 0 or data.first_us > data.off_us)
            if self.display_probe and self.display_probe[:2] == (event.gen, event.q):
                self.diag_deadline = None
                tail = "window end" if window else "settled"
                cut = f" · {data.fault}/{data.cut} · trip {data.trip:+d} / off {data.off:+d}" if data.fault else ""
                self.diagnostic.set(f"{self.display_probe[2]} · {edge} · cutoff {data.off_us} µs{cut} · "
                                    f"peak {data.peak_delta:+d} / {tail} {data.final_delta:+d} counts")
            self.jog_rows.append(dict(
                row_kind="EVENT", event="DIAG", boot=event.boot, gen=event.gen, op_q=event.q,
                host_utc=datetime.now(timezone.utc).isoformat(), host_mono_s=event.now,
                reason=(f"axis={data.axis} first_us={data.first_us} off_us={data.off_us} "
                        f"peak_delta={data.peak_delta} final_delta={data.final_delta} "
                        f"fault={data.fault} cut={data.cut} trip={data.trip} off={data.off} "
                        f"sample={'window_end' if window else 'settled'}"),
            ))
        elif event.kind == "calibration_started":
            self.display_probe = self.diag_deadline = None
            self.diagnostic.set("")
        elif event.kind == "fault_cleared":
            self.reset_counts()
        elif event.kind == "jog_done":
            data = event.data
            self.jog_rows.append(dict(
                row_kind="EVENT", event="JOG", boot=event.boot, gen=event.gen, op_q=event.q,
                host_utc=datetime.now(timezone.utc).isoformat(), host_mono_s=event.now,
                raw_a=data.rA, raw_b=data.rB, epoch=data.e,
                reason=(f"{data.why} trip={data.trip} off={data.off} peak={data.peak} "
                        f"final={data.final} off_us={data.off_us}"),
            ))
        if event.kind == "state":
            state = event.data
            if state.b != self.board_boot:
                self.board_boot, self.board_ms = state.b, None
            stamp = unwrap(state.t, self.board_ms)
            self.board_ms = stamp if self.board_ms is None else max(stamp, self.board_ms)
        if not record:
            return
        try:
            if event.kind == "state":
                record.sample(event.data, stamp)
            elif event.kind == "run_accepted":
                record.op = event.q
                record.add("EVENT", event.now, event="START")
                self.set_status("Running")
            elif event.kind == "done":
                if event.data.sample:
                    record.sample(event.data.sample, unwrap(event.data.sample.t, self.board_ms))
                self.finish("DONE", "" if event.data.sample else "Final sample missing", event.now,
                            sample_n=event.data.n, board_ms=unwrap(event.data.t, self.board_ms))
                if not record.failed:
                    self.set_status("Run complete" if event.data.sample else "DONE received · Final sample missing")
            elif event.kind == "fault":
                record.add("EVENT", event.now, event="FAULT", reason=event.reason)
            elif event.kind == "stopped":
                self.finish("STOP", event.reason, event.now)
            elif event.kind == "error":
                if self.session.link_terminated:
                    self.finish("LINK_WARNING", event.reason, event.now)
                elif event.reason != "EXPORT_ERROR":
                    record.add("EVENT", event.now, event="STOP", reason=event.reason)
        except (OSError, ValueError) as error:
            self.disk_error(error, event.now)

    def poll_tick(self):
        self.poll_id = None
        if not self.closed:
            self.poll()
            self.poll_id = self.root.after(25, self.poll_tick)

    def poll(self):
        now = self.clock()
        prior_preview = self.preview
        row_count = len(self.record.rows) if self.record else 0
        if self.session:
            events = self.session.poll(now)
            if any(event.kind == "stopped" for event in events):
                self.stop_unconfirmed = False
            previous_message = self.wizard.message
            self.wizard.events(events, now)
            if self.wizard.recalibrating or self.session.exceeded_guard_directions:
                self.preview = None
            for event in events:
                self.record_event(event)
            if self.disconnect_pending:
                confirmed = any(e.kind == "stopped" for e in events)
                if confirmed or self.session.link_terminated:
                    self.disconnect(confirmed=confirmed)
                    return
                self.wizard.clear()
            if self.session.link_warning:
                self.set_status(STOP_WARNING)
                self.diagnostic.set(LINK_WARNING)
            elif (self.wizard.message != previous_message or any(e.kind == "stopped" for e in events)) and not (
                self.record and self.record.failed and self.active_run
            ):
                self.show_message(self.wizard.message)
            self.continue_jog(events, now)
            if self.held_jog and not self.session.link_warning:
                self.set_status('Holding jog · Release to stop repeating')
            self.show_position()
        if self.diag_deadline is not None and now >= self.diag_deadline:
            self.diag_deadline = None
            gen, q, label = self.display_probe
            self.diagnostic.set(f"{label} · Jog diagnostics missing")
            self.jog_rows.append(dict(row_kind="EVENT", event="DIAG_MISSING", op_q=q, gen=gen,
                                      boot=self.board_boot, host_mono_s=now,
                                      host_utc=datetime.now(timezone.utc).isoformat(),
                                      reason="diagnostic frame not received"))
        self.update_controls(now)
        state = self.pen_state(now)
        pen = (state.id, state.raw) if state else None
        if (pen != self.pen_snapshot or self.replay or
                (self.record and len(self.record.rows) != row_count) or prior_preview is not self.preview):
            self.pen_snapshot = pen
            self.draw()

    def pen_state(self, now):
        if self.wizard and self.wizard.profile and not self.session.link_terminated:
            state = self.session.last_state
            if (state and state.id == self.wizard.profile["revision"]
                    and 0 <= now - state.now < .350):
                return state
        return None

    def show_position(self):
        state = self.session.last_state
        if not state:
            return
        doc = self.wizard.profile
        anchored = doc is not None and doc["revision"] == state.id
        anchor = self.wizard.anchor if anchored else (0, 0)
        try:
            counts = profiles.machine_counts(state.raw, anchor)
            a, b = profiles.shaft_angles(counts, doc["zero"] if anchored else (0, 0))
            ref = f"Paper workspace · {doc['tool']}" if anchored else "Unreferenced / relative to this boot"
            if self.wizard.connected and self.wizard.outside():
                for axis, sign in self.wizard.outside():
                    pwm, ms, step = INWARD_PULSE[axis]
                    ref += f" · Click {axis}{'+' if sign > 0 else '−'} inward retreat ({pwm} PWM, {ms} ms, {step} counts)"
            self.position.set(f"A {counts[0]} counts / raw {state.rA} / {a:.2f}°   "
                              f"B {counts[1]} counts / raw {state.rB} / {b:.2f}°   {ref}")
        except ValueError as error:
            self.position.set(f"Position unavailable · {error_text(error)}")

    def update_controls(self, now):
        wizard = self.wizard
        if self.session and self.session.link_warning:
            self.set_status(STOP_WARNING)
        self.port_selector.configure(state="disabled" if self.ser else "readonly")
        self.connect_button.configure(text="Disconnecting…" if self.disconnect_pending else "Disconnect" if self.ser else "Connect")
        ready = bool(wizard and not self.active_run and not self.mark_dialog)
        can_run = ready and self.preview_valid(now)
        if self.status.get() == "Ready · Click Run" and not can_run:
            self.set_status("Preview required")
        elif self.status.get() == "Ready" and not (self.session and self.session.ready(now)):
            self.set_status("Connected · Run unavailable")
        for selector in self.count_selectors.values():
            selector.configure(state="readonly" if ready and wizard.fresh(now) else "disabled")
        if wizard and wizard.recalibrating and not self.assembly_frame.winfo_manager():
            self.assembly_frame.pack(fill="x", before=self.setup)
        elif not (wizard and wizard.recalibrating):
            self.assembly_frame.pack_forget()
        flags = [(self.stop_button, self.session and not self.session.link_terminated),
                 (self.clear_fault_button, ready and self.session.can_clear_fault(now)),
                 (self.run_button, can_run),

                 (self.reuse_button, ready and wizard.can_reuse(now)),
                 (self.recalibrate_button, ready and wizard.can_recalibrate(now)),
                 (self.assembly_entry, ready and wizard.recalibrating and wizard.fresh(now)),
                 (self.paper_button, ready and wizard.profile and wizard.fresh(now)
                  and not (wizard.editing or wizard.recalibrating) and not wizard.outside())]
        next_mark = wizard.next_mark if wizard and wizard.teaching else None
        if wizard and (wizard.teaching or wizard.editing or wizard.can_save(now)):
            if not self.teach.winfo_manager():
                self.teach.pack(fill="x", before=self.setup)
            if next_mark:
                step = profiles.MARKS.index(next_mark) + 1
                label = ("A−", "A+", "B−", "B+", "Paper zero")[step - 1]
                title, enabled = f"{step}/5 {label}", wizard.can_mark(next_mark, now)
            elif wizard.editing:
                title, enabled = MARK_LABELS["ZERO"], wizard.can_mark("ZERO", now)
            else:
                title, enabled = "Save & apply", wizard.can_save(now)
            self.teach_button.configure(text=title)
            flags.extend(((self.teach_button, ready and enabled),
                          (self.cancel_teach_button, ready and wizard.candidate is None
                           and (wizard.teaching or wizard.editing))))
        else:
            self.teach.pack_forget()
            self.teach_button.state(["disabled"])
            self.cancel_teach_button.state(["disabled"])
        has_points = self.experiment == "Canvas points" and bool(self.points) and not self.active_run
        flags.extend(((self.undo_button, has_points), (self.clear_points_button, has_points)))
        hint = "Check clearance before jogging · Release to stop repeating"
        if ready and wizard.fresh(now) and self.counts("B") == 20 and not wizard.outside():
            neg, pos = (self.session.jog_distance("B", direction, 20) for direction in (-1, 1))
            hint = f"B20 required visible clearance · B− at least {neg} counts · B+ at least {pos} counts · Release to stop repeating"
        self.square_size.state(["disabled" if self.active_run else "!disabled"])
        self.jog_hint.configure(text=hint)
        for (ax,sgn), button in self.jog_buttons.items():
            inward = wizard and wizard.fresh(now) and (ax,sgn) in wizard.outside()
            suffix = f" · retreat {INWARD_PULSE[ax][2]} counts" if inward else ""
            button.configure(text=ax + ("−" if sgn < 0 else "+") + suffix)
        flags.extend((button, ready and wizard.can_jog(*key, now, preset=self.counts(key[0])))
                     for key, button in self.jog_buttons.items())
        for button, enabled in flags:
            button.state(["!disabled" if enabled else "disabled"])

    def export_csv(self, path=None):
        rows = self.jog_rows
        if self.replay:
            rows = self.replay[1]
        elif self.record:
            end = self.record.rows[-1]["host_mono_s"]
            rows = self.record.rows + [r for r in self.jog_rows if r["host_mono_s"] > end]
        if not rows:
            self.set_status("No experiment data")
            return
        if path is None:
            path = SaveCsvDialog(self.root, "Export run CSV").go(
                self.csv_directory(), "*.csv", "plotter-run.csv", key="keats-export")
        if path:
            try:
                with open(path, "w", encoding="utf-8", newline="") as stream:
                    writer = csv.DictWriter(stream, CSV_COLUMNS)
                    writer.writeheader()
                    writer.writerows(rows)
                self.set_status("CSV exported")
                self.diagnostic.set(str(path))
            except OSError as error:
                self.diagnostic.set(error_text(error))

    def csv_directory(self):
        profile = Path(self.profile_path) if self.profile_path else profiles.default_profile_path()
        runs = profile.parent / "runs"
        return runs if runs.is_dir() else Path.cwd()

    def load_csv(self, path=None):
        if self.ser:
            self.set_status("Disconnect before opening a replay")
            return
        if path is None:
            path = filedialog.LoadFileDialog(self.root, "Open run CSV").go(
                self.csv_directory(), "*.csv", key="keats-replay")
        if path:
            try:
                rows = read_record(path)
                times = replay_times(rows)
                origin = min(times, default=0)
                self.replay = (self.clock() - origin, rows, times)
                self.preview = None
                self.set_status("Offline replay")
                self.diagnostic.set(Path(path).name)
                self.draw()
            except (OSError, ValueError, csv.Error) as error:
                self.diagnostic.set(error_text(error))

    def draw(self):
        rows = []
        if self.replay:
            offset, all_rows, times = self.replay
            limit = self.clock() - offset
            rows = [row for row, stamp in zip(all_rows, times) if row["row_kind"] == "PLAN" or
                    stamp <= limit]
        elif self.record and not self.preview:
            all_rows = rows = self.record.rows
        else:
            all_rows = []
        plan = (self.preview[3] if self.preview else
                [(float(row["plan_x_mm"]), float(row["plan_y_mm"])) for row in rows
                 if row["row_kind"] == "PLAN" and row.get("plan_x_mm") not in (None, "")
                 and row.get("plan_y_mm") not in (None, "")])
        paths = trajectory(rows)
        canvas = self.canvas
        width, height = canvas.winfo_width(), canvas.winfo_height()
        doc = self.workspace_profile()
        boundary = []
        if doc:
            model = profiles.calibration(doc)
            (amin, amax), (bmin, bmax) = model.shaft_bounds
            corners = ((amin, bmin), (amax, bmin), (amax, bmax), (amin, bmax), (amin, bmin))
            for (a, b), (end_a, end_b) in zip(corners, corners[1:]):
                for step in range(65):
                    fraction = step / 64
                    boundary.append(forward((a + fraction * (end_a - a),
                                             b + fraction * (end_b - b)), model))
        pending = [(x * self.mirror[0], y * self.mirror[1]) for x, y in self.points] if (
            self.experiment == "Canvas points" and not self.preview and not self.replay and not self.active_run) else []
        full_paths = paths if rows is all_rows else trajectory(all_rows)
        extent = [(0, 0), *boundary, *plan, *pending, *(point for path in full_paths for point in path)]
        if doc:
            neutral_b = max(bmin, min(0, bmax))
            extent.extend(forward((a, neutral_b), model) for a in (amin, amax))
        xs, ys = zip(*extent)
        half_width = max(1, max(map(abs, xs)))
        low, high = min(ys), max(1, max(ys))
        scale = min(max(1, width - 48) / (2 * half_width), max(1, height - 48) / (high - low))
        ox, oy = width / 2, height - 24 + low * scale
        self.mapping = CanvasGeometry(ox, oy, scale)
        canvas.delete("all")
        canvas.create_line(12, oy, width - 12, oy, fill="#aab4c1")
        canvas.create_line(ox, 12, ox, height - 12, fill="#aab4c1")
        canvas.create_text(width - 12, oy + 12, text="X mm", anchor="e")
        canvas.create_text(ox + 22, 12, text="Y mm")
        if boundary:
            canvas.create_line(*(v for x, y in boundary for v in self.mapping.to_pixels(x, y)),
                               fill="#778a9c", tags="workspace")
        if len(pending) > 1:
            canvas.create_line(*(v for x, y in pending for v in self.mapping.to_pixels(x, y)),
                               fill=BLUE, dash=(2, 3), tags="waypoint")
        for x, y in pending:
            px, py = self.mapping.to_pixels(x, y)
            canvas.create_oval(px - 3, py - 3, px + 3, py + 3, fill=BLUE, outline="", tags="waypoint")
        state = self.pen_state(self.clock())
        if state:
            angles = profiles.shaft_angles(profiles.machine_counts(state.raw, self.wizard.anchor), doc["zero"])
            x, y = forward(angles, model)
            px, py = self.mapping.to_pixels(x, y)
            canvas.create_oval(px - 4, py - 4, px + 4, py + 4, fill=ORANGE, outline="", tags="pen")
        if self.preview:
            origin = next((i for i, point in enumerate(plan) if point == (0, 0)), 0)
        else:
            origin = max(0, sum(row.get("reason") == "RETURN_TO_ZERO" and row["row_kind"] == "PLAN"
                                for row in rows) - 1)
        if origin:
            coords = [v for x, y in plan[:origin + 1] for v in self.mapping.to_pixels(x, y)]
            canvas.create_line(*coords, fill=BLUE, width=2, dash=(5, 3), tags=("plan", "approach"))
        for color, tag, lines in ((BLUE, "plan", [plan[origin:]]), (ORANGE, "actual", paths)):
            for line in lines:
                coords = [v for x, y in line for v in self.mapping.to_pixels(x, y)]
                if len(coords) > 2:
                    canvas.create_line(*coords, fill=color, width=2, tags=tag)
                elif coords:
                    x, y = coords
                    canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="", tags=tag)


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--travel-profile")
    options = parser.parse_args()
    window = tk.Tk()
    PlotterApp(window, profile_path=options.travel_profile)
    window.mainloop()
