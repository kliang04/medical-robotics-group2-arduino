"""Redone pen plotter operator interface. Run with python plotter.py."""

from dataclasses import dataclass
import tkinter as tk
from math import ceil, isfinite
from time import monotonic
from tkinter import messagebox, ttk

from kinematics import (A_MM_PER_DEG, CHECKPOINT_SETTLE_MS, CONTROL_TICK_MS, SHAFT_LIMITS,
                        Calibration, Segment, WaypointError, angles_from_counts,
                        forward, inverse, plan_path)
from protocol import Session


@dataclass
class EncoderTrace:
    port: str
    reference: tuple[int, int]
    job: int
    calibration: Calibration
    points: list[tuple[float, float]]
    last_counts: tuple[int, int]


class PlotterApp:
    def __init__(self, root):
        self.root = root
        self.session = None
        self.active_port = None
        self.available_ports = ()
        self.connection_number = self.job_number = 0
        self.capture = self.trace = None
        self.preview = []
        self.targets = []
        self.target_angles = ()
        self.port = tk.StringVar()
        self.a_sign = tk.StringVar()
        self.b_sign = tk.StringVar()
        self.a_scale = tk.StringVar(value=f"{A_MM_PER_DEG:.10f}")
        self.b_scale = tk.StringVar(value="1.0")
        self.status = tk.StringVar(value="Offline. Preview a path or connect the Arduino.")
        self.feedback = tk.StringVar(value="No encoder feedback")
        self.controller_status = tk.StringVar(value="Controller · disconnected")
        self.fault_status = tk.StringVar(value="Last fault · —")
        self.preview_status = tk.StringVar(value="Preview · no path yet")
        self.preview_angles = tk.StringVar(value="")
        self.calibration_hint = tk.StringVar(value="")
        self.trace_status = tk.StringVar(value="Encoder trace · no drawing recorded")
        self.task_targets = tk.StringVar(value="No job sent")
        self.graph_mode = tk.StringVar(value="plan")
        root.title("Redone V3 Pen Plotter")
        root.minsize(760, 490)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        def wrapped_label(parent, row, variable, column=0, columns=1, style="TLabel"):
            label = ttk.Label(parent, textvariable=variable, width=1, style=style, justify="left")
            label.grid(row=row, column=column, columnspan=columns, sticky="ew", pady=1)
            label.bind("<Configure>", lambda event: label.configure(wraplength=event.width))
            return label

        style = ttk.Style(root)
        style.configure("PlotterStop.TButton", font="TkHeadingFont")
        style.configure("PlotterFault.TLabel", foreground="#8b241c")

        toolbar = ttk.Frame(root, padding=(12, 8))
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(4, weight=1)
        ttk.Label(toolbar, text="Serial port").grid(row=0, column=0, sticky="w")
        self.ports = ttk.Combobox(toolbar, textvariable=self.port, width=12, state="readonly")
        self.ports.grid(row=0, column=1, padx=6)
        self.refresh_button = ttk.Button(toolbar, text="Refresh", width=-1, command=self.refresh_ports)
        self.refresh_button.grid(row=0, column=2)
        self.connection = ttk.Button(toolbar, text="Connect", width=-1, command=self.toggle_connection)
        self.connection.grid(row=0, column=3, padx=6)
        self.zero_button = ttk.Button(toolbar, text="Set manual zero", width=-1, command=self.set_zero)
        self.zero_button.grid(row=0, column=5, padx=(0, 6))
        self.stop_button = ttk.Button(toolbar, text="Stop", width=-8, command=self.stop,
                                      style="PlotterStop.TButton")
        self.stop_button.grid(row=0, column=6, sticky="e")

        body = ttk.Frame(root, padding=(12, 0, 12, 6))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        panel = ttk.Frame(body)
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(3, weight=1)

        calibration = ttk.LabelFrame(panel, text="Installed sign and scale", padding=(6, 3))
        calibration.grid(row=0, column=0, sticky="ew")
        calibration.columnconfigure(2, weight=1)
        for row, (label, sign, scale) in enumerate((
                ("A rack mm / shaft°", self.a_sign, self.a_scale),
                ("B arm° / shaft°", self.b_sign, self.b_scale))):
            ttk.Label(calibration, text=label).grid(row=row, column=0, sticky="w")
            ttk.Combobox(calibration, textvariable=sign, values=("", "+1", "-1"),
                         width=3, state="readonly").grid(row=row, column=1, padx=(6, 4), pady=1)
            ttk.Entry(calibration, textvariable=scale, width=10).grid(
                row=row, column=2, sticky="ew", pady=1)
        wrapped_label(calibration, 2, self.calibration_hint, columns=3)

        jog = ttk.LabelFrame(panel, text="Absolute shaft targets from zero", padding=(5, 2))
        jog.grid(row=1, column=0, sticky="ew", pady=(4, 2))
        self.jog_buttons = []
        for column, (label, angles) in enumerate((
                ("A −4°", (-4.0, 0.0)), ("A +4°", (4.0, 0.0)),
                ("B −4°", (0.0, -4.0)), ("B +4°", (0.0, 4.0)))):
            jog.columnconfigure(column, weight=1)
            button = ttk.Button(jog, text=label, width=6,
                                command=lambda target=angles: self.jog(target))
            button.grid(row=0, column=column, sticky="ew", padx=1)
            self.jog_buttons.append(button)

        ttk.Label(panel, text="Paper targets (mm), one X,Y pair per line").grid(
            row=2, column=0, sticky="w", pady=(1, 2))
        editor = ttk.Frame(panel)
        editor.grid(row=3, column=0, sticky="nsew")
        editor.columnconfigure(0, weight=1)
        editor.rowconfigure(0, weight=1)
        self.points = tk.Text(editor, width=29, height=3, font="TkFixedFont", wrap="none")
        self.points.insert("1.0", "2,1\n2,2")
        self.points.grid(row=0, column=0, sticky="nsew")
        editor_scroll = ttk.Scrollbar(editor, orient="vertical", command=self.points.yview)
        editor_scroll.grid(row=0, column=1, sticky="ns")
        self.points.configure(yscrollcommand=editor_scroll.set)
        actions = ttk.Frame(panel)
        actions.grid(row=4, column=0, sticky="ew", pady=(4, 0))
        self.preview_button = ttk.Button(actions, text="Preview", command=self.preview_path)
        self.preview_button.pack(side="left")
        self.run_button = ttk.Button(actions, text="Run targets", command=self.run_path)
        self.run_button.pack(side="left", padx=6)

        graph = ttk.Frame(body)
        graph.grid(row=0, column=1, sticky="nsew")
        graph.columnconfigure(0, weight=1)
        graph.rowconfigure(4, weight=1)
        view = ttk.Frame(graph)
        view.grid(row=0, column=0, columnspan=2, sticky="w")
        for mode, label in (("plan", "Plan"), ("trace", "Encoder trace")):
            ttk.Radiobutton(view, text=label, variable=self.graph_mode, value=mode,
                            command=self.draw).pack(side="left", padx=(0, 10))
        self.preview_label = wrapped_label(graph, 1, self.preview_status, columns=2)
        wrapped_label(graph, 2, self.preview_angles, columns=2)
        wrapped_label(graph, 3, self.trace_status, columns=2)
        self.canvas = tk.Canvas(graph, background="#ffffff", highlightthickness=1,
                                highlightbackground="#c7cfd8", width=240, height=160)
        self.canvas.grid(row=4, column=0, sticky="nsew")

        snapshot = ttk.LabelFrame(graph, text="Job targets (mm)", padding=4)
        snapshot.grid(row=4, column=1, sticky="ns", padx=(5, 0))
        snapshot.columnconfigure(0, weight=1)
        snapshot.rowconfigure(0, weight=1)
        self.task_list = tk.Text(snapshot, width=12, height=3, font="TkFixedFont",
                                 wrap="word", takefocus=False, state="disabled")
        self.task_list.grid(row=0, column=0, sticky="nsew")
        task_scroll = ttk.Scrollbar(snapshot, orient="vertical", command=self.task_list.yview)
        task_scroll.grid(row=0, column=1, sticky="ns")
        self.task_list.configure(yscrollcommand=task_scroll.set)

        def refresh_task_list(*_):
            self.task_list.configure(state="normal")
            self.task_list.delete("1.0", "end")
            self.task_list.insert("1.0", self.task_targets.get())
            self.task_list.configure(state="disabled")

        self.task_targets.trace_add("write", refresh_task_list)
        refresh_task_list()

        ttk.Separator(root).grid(row=2, column=0, sticky="ew")
        footer = ttk.Frame(root, padding=(12, 3, 12, 6))
        footer.grid(row=3, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        footer.columnconfigure(1, weight=2)
        self.controller_label = wrapped_label(footer, 0, self.controller_status)
        self.fault_label = wrapped_label(footer, 0, self.fault_status, column=1,
                                         style="PlotterFault.TLabel")
        self.fault_label.grid_configure(padx=(8, 0))
        self.status_label = wrapped_label(footer, 1, self.status, columns=2)
        self.feedback_label = wrapped_label(footer, 2, self.feedback, columns=2)
        self.canvas.bind("<Configure>", lambda event: self.draw())

        self.bind_preview_inputs()
        self.refresh_ports()
        self.update_controls(monotonic())
        self.poll_timer = self.root.after(25, self.poll_tick)

    @property
    def actual(self):
        return self.trace.points if self.trace is not None else []

    def refresh_ports(self):
        if self.session is not None:
            return
        try:
            from serial.tools import list_ports
            ports = tuple(sorted(port.device for port in list_ports.comports()))
            message = f"Serial ports found: {len(ports)}." if ports else "No serial ports found."
        except ImportError:
            ports = ()
            message = "For serial control, install pyserial from requirements.txt."
        except OSError as error:
            ports = ()
            message = f"Could not list serial ports: {error}"
        self.available_ports = ports
        self.ports.configure(values=ports)
        if self.port.get() not in ports:
            self.port.set(ports[0] if ports else "")
        self.status.set(message)

    def toggle_connection(self):
        if self.session is not None:
            self.disconnect("Align and set zero after reconnecting.")
            return
        try:
            import serial
        except ImportError:
            self.status.set("For serial control, install pyserial from requirements.txt.")
            return
        selected = self.port.get()
        if not selected:
            self.status.set("Select a serial port or refresh the port list.")
            return
        try:
            port = serial.Serial(selected, 115200, timeout=0, write_timeout=0.1)
        except (OSError, ValueError) as error:
            self.status.set(f"Could not open {selected}: {error}")
            return
        now = monotonic()
        self.session = Session(port, now)
        self.connection_number += 1
        self.active_port = port.port or selected
        self.port.set(self.active_port)
        self.ports.configure(values=(self.active_port,), state="disabled")
        self.connection.configure(text="Disconnect")
        self.fault_status.set("Last fault · —")
        self.sync_session(now, show_message=True)

    def disconnect(self, message):
        if self.session is not None:
            port_name = self.active_port
            if self.session.referenced:
                self.mark_preview_stale()
            try:
                self.session.stop(monotonic())
            except OSError as error:
                message += f" Stop request failed: {error}"
            try:
                self.session.port.close()
                message = f"Serial port {port_name} closed. {message}"
            except OSError as error:
                message += f" Could not close {port_name}: {error}"
        self.session = self.active_port = None
        self.capture = None
        self.connection.configure(text="Connect")
        self.ports.configure(values=self.available_ports, state="readonly")
        if self.port.get() not in self.available_ports:
            self.port.set(self.available_ports[0] if self.available_ports else "")
        self.controller_status.set("Controller · disconnected")
        self.feedback.set("No encoder feedback")
        self.status.set(message)
        self.update_trace_status()
        self.update_controls(monotonic())

    def close(self):
        self.root.after_cancel(self.poll_timer)
        self.disconnect("Disconnected.")
        self.root.destroy()

    def get_session(self):
        if self.session is None:
            raise ValueError("Connect the Arduino first.")
        return self.session

    def handle_error(self, error):
        if isinstance(error, OSError):
            self.disconnect(str(error))
        else:
            self.status.set(str(error))

    def set_zero(self):
        try:
            session = self.get_session()
            if not session.can_zero():
                return
            confirmed = messagebox.askokcancel(
                "Set manual zero",
                "Confirm the crossbar and pen arm are physically aligned with the "
                "manual zero marks, the mechanism is stationary, and the pen is clear.",
                parent=self.root,
            )
            if confirmed and self.session is session:
                now = monotonic()
                session.zero(now)
                self.sync_session(now, show_message=True)
        except (OSError, ValueError) as error:
            self.handle_error(error)

    def stop(self):
        try:
            session = self.get_session()
            if not session.connected:
                self.disconnect("Stopped waiting for the controller handshake.")
                return
            now = monotonic()
            if session.referenced:
                self.mark_preview_stale()
            session.stop(now)
            self.capture = None
            self.sync_session(now, show_message=True)
        except (OSError, ValueError) as error:
            self.handle_error(error)

    def jog(self, target):
        try:
            session = self.get_session()
            now = monotonic()
            if not session.ready(now):
                raise ValueError("Set the manual reference before running a sign check.")
            a, b = angles_from_counts(session.position.counts)
            # Keep the other shaft at its current position, within the command envelope.
            angles = (target[0], b) if target[0] else (a, target[1])
            if any(abs(angle) > limit for angle, limit in zip(angles, SHAFT_LIMITS)):
                raise ValueError("A shaft is outside the sign-check envelope. Realign at zero.")
            duration = max(100, int(1000 * max(abs(angles[0] - a) / 8, abs(angles[1] - b) / 4)))
            session.run([Segment(angles, duration)], now)
            self.capture = None
            self.task_targets.set(f"Jog\nA {angles[0]:+.2f}°\nB {angles[1]:+.2f}°")
            self.sync_session(now, show_message=True)
        except (OSError, ValueError) as error:
            self.handle_error(error)

    def bind_preview_inputs(self):
        self._preview_summary = ""
        self.preview_stale = False
        self.points.edit_modified(False)
        self.points.bind("<<Modified>>", self.on_points_edit)
        for variable in (self.a_sign, self.b_sign, self.a_scale, self.b_scale):
            variable.trace_add("write", self.on_calibration_edit)
        self.update_calibration_hint()

    def on_points_edit(self, _event):
        if self.points.edit_modified():
            self.points.edit_modified(False)
            self.mark_preview_stale()

    def on_calibration_edit(self, *_args):
        self.mark_preview_stale()
        self.update_calibration_hint()

    def mark_preview_stale(self):
        if self._preview_summary:
            self.preview_stale = True
            summary = f"Preview out of date · {self._preview_summary}"
            if self.preview_status.get() != summary:
                self.preview_status.set(summary)

    def read_calibration(self, offline):
        a, b = self.a_sign.get().strip(), self.b_sign.get().strip()
        if offline:
            a, b = a or "+1", b or "+1"
        if a not in ("+1", "1", "-1") or b not in ("+1", "1", "-1"):
            raise ValueError("Choose the measured A and B directions (+1 or -1).")
        scales = []
        for axis, field, unit in (("A", self.a_scale, "mm/shaft°"),
                                  ("B", self.b_scale, "arm°/shaft°")):
            try:
                value = float(field.get())
            except ValueError:
                value = float("nan")
            if not isfinite(value) or value <= 0:
                raise ValueError(f"{axis} scale must be positive and finite ({unit}).")
            scales.append(value)
        return Calibration(int(a), int(b), *scales)

    def update_calibration_hint(self):
        try:
            calibration = self.read_calibration(offline=True)
        except ValueError as error:
            self.calibration_hint.set(str(error))
            return
        rack_mm = abs(forward(angles_from_counts((1, 0)), calibration)[1])
        lateral_mm = abs(forward(angles_from_counts((0, 1)), calibration)[0])
        hints = [f"A {rack_mm:.3g} mm/count · B {lateral_mm:.3g} mm/count at zero"]
        for axis, scale, nominal, unit in (
                ("A", calibration.mm_per_a_degree, A_MM_PER_DEG, "mm/shaft°"),
                ("B", calibration.arm_degrees_per_b_degree, 1.0, "arm°/shaft°")):
            if not nominal / 4 <= scale <= nominal * 4:
                hints.append(f"Check {axis} units ({unit}, nominal {nominal:.3g}).")
        self.calibration_hint.set(" · ".join(hints))

    def read_points(self):
        points = []
        for number, line in enumerate(self.points.get("1.0", "end-1c").splitlines(), 1):
            if not line.strip():
                continue
            fields = tuple(field.strip() for field in line.split(","))
            if len(fields) != 2:
                raise ValueError(f"Line {number} needs two values separated by a comma (X,Y mm).")
            values = []
            for axis, field in zip(("X", "Y"), fields):
                try:
                    value = float(field)
                except ValueError as error:
                    raise ValueError(f"Line {number}: {axis}={field!r} is not a number.") from error
                if not isfinite(value):
                    raise ValueError(f"Line {number}: {axis}={field} must be finite.")
                values.append(value)
            points.append((number, tuple(values), fields))
        if not points:
            raise ValueError("Enter at least one target point.")
        return points

    def prepare(self, start, calibration, *, live=False):
        lines = self.read_points()
        targets = [point for _, point, _ in lines]
        try:
            segments = plan_path(start, targets, calibration)
        except WaypointError as error:
            number, _, (x, y) = lines[error.index]
            raise ValueError(f"Line {number} (X={x}, Y={y} mm): {error}") from error

        self.targets = targets
        self.target_angles = tuple(inverse(point, calibration) for point in targets)
        self.preview = [forward(start, calibration)]
        self.preview.extend(forward(segment.angles, calibration) for segment in segments)
        self.points.edit_modified(False)
        self.preview_stale = False

        interpolation_ms = sum(segment.duration_ms for segment in segments)
        leg_ms = estimated_ms = 0
        for segment in segments:
            leg_ms += segment.duration_ms
            if segment.endpoint:
                # The controller checks each corner on its next control tick.
                leg_ticks = ceil(leg_ms / CONTROL_TICK_MS)
                estimated_ms += leg_ticks * CONTROL_TICK_MS + CHECKPOINT_SETTLE_MS
                leg_ms = 0
        start_label = "From live position" if live else "Offline from zero"
        self._preview_summary = (
            f"{start_label} · {len(segments)} segments · {interpolation_ms / 1000:.3f} s interpolation"
            f" · ≈{estimated_ms / 1000:.2f} s incl. settling"
        )
        self.preview_status.set(self._preview_summary)
        a, b = self.target_angles[-1]
        self.preview_angles.set(f"Last target from zero · A {a:+.2f}° · B {b:+.2f}°")
        return segments

    def preview_path(self):
        if self.session and self.session.motion_pending:
            self.preview_status.set("Wait until the current trajectory finishes before previewing.")
            return
        try:
            ready = bool(self.session and self.session.ready(monotonic()))
            start = angles_from_counts(self.session.position.counts) if ready else (0.0, 0.0)
            self.prepare(start, self.read_calibration(offline=not ready), live=ready)
        except ValueError as error:
            self.mark_preview_stale()
            prefix = "Preview out of date · " if self.preview_stale else ""
            self.preview_status.set(f"{prefix}{error}")
            return
        self.graph_mode.set("plan")
        self.draw()

    def run_path(self):
        try:
            session = self.get_session()
            now = monotonic()
            if not session.ready(now):
                raise ValueError("Set the manual zero and wait for READY.")
            calibration = self.read_calibration(offline=False)
            counts = session.position.counts
            start = angles_from_counts(counts)
            segments = self.prepare(start, calibration, live=True)
            session.run(segments, now)
            self.job_number += 1
            self.capture = EncoderTrace(self.active_port, self.reference_key(), self.job_number,
                                        calibration, [forward(start, calibration)], counts)
            self.task_targets.set("\n".join(
                f"{index}. {x:g}, {y:g}\n   A {a:+.2f}°\n   B {b:+.2f}°"
                for index, ((x, y), (a, b)) in enumerate(zip(self.targets, self.target_angles), 1)
            ))
            self.graph_mode.set("trace")
            self.draw()
            self.sync_session(now, show_message=True)
        except (OSError, ValueError) as error:
            self.handle_error(error)

    def reference_key(self):
        if self.session is not None and self.session.referenced:
            return self.connection_number, self.session.reference_number
        return None

    def capture_position(self, position):
        capture = self.capture
        if capture is None or capture.reference != self.reference_key():
            return False
        session = self.session
        finished = position.state == "READY" and session.run_finished and session.run_started
        if not finished and not (position.state == "RUNNING" and session.running):
            return False
        changed = self.trace is not capture or position.counts != capture.last_counts
        self.trace = capture
        if position.counts != capture.last_counts:
            capture.points.append(forward(angles_from_counts(position.counts), capture.calibration))
            capture.last_counts = position.counts
        if finished:
            self.capture = None
        return changed

    def poll_tick(self):
        self.poll()
        self.poll_timer = self.root.after(25, self.poll_tick)

    def poll(self):
        session = self.session
        if session is not None:
            now = monotonic()
            previous_message = session.message
            previous_reference = self.reference_key()
            redraw = False

            def record(position):
                nonlocal redraw
                redraw |= self.capture_position(position)

            try:
                session.poll(now, on_position=record)
                if self.reference_key() != previous_reference:
                    self.mark_preview_stale()
                if self.capture is not None:
                    if (self.capture.reference != self.reference_key()
                            or (not session.motion_pending and not session.run_started)):
                        self.capture = None
                    elif session.run_finished and session.position is not None:
                        # RUN can be resolved from the last READY after reading the whole batch.
                        record(session.position)
                    elif session.running and self.trace is not self.capture:
                        self.trace = self.capture
                        redraw = True
                self.sync_session(now, show_message=session.message != previous_message)
                if redraw and self.graph_mode.get() == "trace":
                    self.draw()
            except (OSError, ValueError) as error:
                self.disconnect(str(error))

    @staticmethod
    def update_text(variable, message):
        if variable.get() != message:
            variable.set(message)

    def sync_session(self, now, *, show_message=False):
        session = self.session
        if show_message:
            self.status.set(session.message)
        if not session.connected:
            state = "connecting"
        else:
            state = session.controller_state or "waiting for position"
            if session.pending:
                state += f" · {session.pending} pending"
        self.update_text(self.controller_status, f"Controller · {self.active_port} · {state}")
        self.update_text(self.fault_status, f"Last fault · {session.last_fault or '—'}")
        self.update_trace_status()
        self.show_position(session.position)
        self.update_controls(now)

    def update_trace_status(self):
        trace = self.trace
        if trace is None:
            label = "Encoder trace · no drawing recorded"
        else:
            state = "frozen"
            if self.capture is trace:
                state = "awaiting final position" if self.session.run_finished else "recording"
            label = (f"Encoder trace · {trace.port} · connection {trace.reference[0]} · "
                     f"zero {trace.reference[1]} · job {trace.job} · {state}")
        self.update_text(self.trace_status, label)

    def update_controls(self, now):
        session = self.session
        ready = session is not None and session.ready(now)
        controls = (
            (self.refresh_button, session is None),
            (self.zero_button, session is not None and session.can_zero()),
            (self.stop_button, session is not None),
            (self.preview_button, session is None or not session.motion_pending),
            (self.run_button, ready),
            *((button, ready) for button in self.jog_buttons),
        )
        for button, enabled in controls:
            button.state(("!disabled" if enabled else "disabled",))

    def show_position(self, position):
        if position is None:
            self.update_text(self.feedback, "Waiting for fresh encoder feedback")
            return
        a, b = position.angles
        ca, cb = position.counts
        readout = f"A {a:+.2f}° ({ca} counts)    B {b:+.2f}° ({cb} counts)"
        if self.reference_key() is not None:
            try:
                calibration = (self.capture.calibration if self.capture is not None
                               else self.read_calibration(offline=False))
            except ValueError:
                calibration = None
            if calibration is not None:
                x, y = forward(angles_from_counts(position.counts), calibration)
                readout += f"    X {x:+.2f}   Y {y:+.2f} mm"
        self.update_text(self.feedback, readout)

    def draw(self):
        canvas = self.canvas
        width, height = canvas.winfo_width(), canvas.winfo_height()
        scale = max(1.0, min(width - 52, height - 52) / 14)
        ox, oy = width / 2, height / 2
        canvas.delete("all")
        for tick in range(-6, 7):
            x, y = ox + tick * scale, oy - tick * scale
            color = "#adb8c5" if tick == 0 else "#e7ecf1"
            canvas.create_line(x, oy - 6 * scale, x, oy + 6 * scale, fill=color)
            canvas.create_line(ox - 6 * scale, y, ox + 6 * scale, y, fill=color)
            if tick and tick % 2 == 0:
                canvas.create_text(x, oy + 11, text=str(tick), fill="#536273")
                canvas.create_text(ox - 13, y, text=str(tick), fill="#536273")
        canvas.create_text(ox + 6 * scale, oy + 28, text="X mm", anchor="e", fill="#384759")
        canvas.create_text(ox, oy - 6 * scale - 13, text="Y mm", fill="#384759")
        showing_plan = self.graph_mode.get() == "plan"
        path, color = (self.preview, "#3468b2") if showing_plan else (self.actual, "#c65a22")
        if len(path) > 1:
            coords = [coord for x, y in path for coord in (ox + x * scale, oy - y * scale)]
            canvas.create_line(*coords, fill=color, width=2)
        if showing_plan:
            for x, y in self.targets:
                px, py = ox + x * scale, oy - y * scale
                canvas.create_oval(px - 4, py - 4, px + 4, py + 4, outline=color, width=2)


if __name__ == "__main__":
    window = tk.Tk()
    PlotterApp(window)
    window.mainloop()
