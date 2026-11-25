"""Redone pen plotter operator interface. Run with python plotter.py."""

import tkinter as tk
from time import monotonic
from tkinter import messagebox, ttk

from kinematics import (A_MM_PER_DEG, SHAFT_LIMITS, Calibration, Segment, angles_from_counts,
                        forward, plan_path)
from protocol import Session


class PlotterApp:
    def __init__(self, root):
        self.root = root
        self.session = None
        self.calibration = None
        self.actual = []
        self.preview = []
        self.targets = []
        self.last_sample = None
        self.capturing = False
        self.port = tk.StringVar()
        self.a_sign = tk.StringVar()
        self.b_sign = tk.StringVar()
        self.a_scale = tk.StringVar(value=f"{A_MM_PER_DEG:.10f}")
        self.b_scale = tk.StringVar(value="1.0")
        self.status = tk.StringVar(value="Offline. Preview a path or connect the Arduino.")
        self.feedback = tk.StringVar(value="No encoder feedback")
        root.title("Redone V3 Pen Plotter")
        root.minsize(760, 490)
        root.protocol("WM_DELETE_WINDOW", self.close)

        toolbar = ttk.Frame(root, padding=(12, 12, 12, 6))
        toolbar.pack(fill="x")
        ttk.Label(toolbar, text="Serial port").pack(side="left")
        self.ports = ttk.Combobox(toolbar, textvariable=self.port, width=12, state="readonly")
        self.ports.pack(side="left", padx=6)
        ttk.Button(toolbar, text="Refresh", command=self.refresh_ports).pack(side="left")
        self.connection = ttk.Button(toolbar, text="Connect", command=self.toggle_connection)
        self.connection.pack(side="left", padx=6)
        ttk.Button(toolbar, text="Set manual zero", command=self.set_zero).pack(side="left")
        ttk.Button(toolbar, text="Stop", command=self.stop).pack(side="left", padx=6)

        body = ttk.Frame(root, padding=(12, 6))
        body.pack(fill="both", expand=True)
        panel = ttk.Frame(body, width=230)
        panel.pack(side="left", fill="y", padx=(0, 12))
        calibration = ttk.LabelFrame(panel, text="Installed calibration", padding=8)
        calibration.pack(fill="x")
        for row, (label, value) in enumerate((
                ("A direction (+1 / −1)", self.a_sign),
                ("B direction (+1 / −1)", self.b_sign),
                ("A mm per shaft degree", self.a_scale),
                ("B arm° per shaft degree", self.b_scale))):
            ttk.Label(calibration, text=label).grid(row=row, column=0, sticky="w", pady=2)
            ttk.Entry(calibration, textvariable=value, width=13).grid(row=row, column=1, padx=(6, 0))

        jog = ttk.LabelFrame(panel, text="Sign check · shaft angle from zero", padding=8)
        jog.pack(fill="x", pady=8)
        for column, (label, angles) in enumerate((
                ("A −", (-4.0, 0.0)), ("A +", (4.0, 0.0)),
                ("B −", (0.0, -4.0)), ("B +", (0.0, 4.0)))):
            ttk.Button(jog, text=label, width=5,
                       command=lambda target=angles: self.jog(target)).grid(row=0, column=column)

        ttk.Label(panel, text="Targets in paper mm, one X,Y pair per line").pack(anchor="w")
        self.points = tk.Text(panel, width=28, height=7, font="TkFixedFont", wrap="none")
        self.points.insert("1.0", "2,1\n2,2")
        self.points.pack(fill="x", pady=4)
        actions = ttk.Frame(panel)
        actions.pack(fill="x", pady=4)
        ttk.Button(actions, text="Preview", command=self.preview_path).pack(side="left")
        ttk.Button(actions, text="Run targets", command=self.run_path).pack(side="left", padx=6)

        graph = ttk.Frame(body)
        graph.pack(side="left", fill="both", expand=True)
        ttk.Label(graph, text="Blue · planned     Orange · encoder estimate").pack(anchor="w")
        self.canvas = tk.Canvas(graph, background="#ffffff", highlightthickness=1,
                                highlightbackground="#c7cfd8", width=440, height=380)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda event: self.draw())
        ttk.Label(root, textvariable=self.feedback, padding=(12, 4)).pack(fill="x")
        ttk.Label(root, textvariable=self.status, padding=(12, 2, 12, 12)).pack(fill="x")

        self.refresh_ports()
        self.root.after(25, self.poll)

    def refresh_ports(self):
        try:
            from serial.tools import list_ports
        except ModuleNotFoundError:
            return
        ports = sorted(port.device for port in list_ports.comports())
        self.ports["values"] = ports
        if self.port.get() not in ports and ports:
            self.port.set(ports[0])

    def toggle_connection(self):
        if self.session:
            self.disconnect("Disconnected. Align and set zero after reconnecting.")
            return
        try:
            import serial
        except ModuleNotFoundError:
            self.status.set("For serial control, install pyserial from requirements.txt.")
            return
        try:
            port = serial.Serial(self.port.get(), 115200, timeout=0, write_timeout=0.1)
        except (OSError, ValueError) as error:
            self.status.set(str(error))
            return
        self.session = Session(port, monotonic())
        self.connection.configure(text="Disconnect")
        self.status.set(self.session.message)

    def disconnect(self, message):
        if self.session:
            try:
                self.session.stop(monotonic())
            except OSError:
                pass
            finally:
                self.session.port.close()
                self.session = None
        self.connection.configure(text="Connect")
        self.feedback.set("No encoder feedback")
        self.status.set(message)

    def close(self):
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
            if messagebox.askokcancel(
                    "Set manual zero",
                    "Confirm the crossbar and pen arm are physically aligned with the "
                    "manual zero marks, the mechanism is stationary, and the pen is clear."):
                session.zero(monotonic())
                self.calibration = None
                self.capturing = False
                self.actual.clear()
                self.last_sample = None
                self.draw()
        except (OSError, ValueError) as error:
            self.handle_error(error)

    def stop(self):
        try:
            self.get_session().stop(monotonic())
            self.capturing = False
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
            self.calibration = None
            self.capturing = False
        except (OSError, ValueError) as error:
            self.handle_error(error)

    def read_calibration(self, offline):
        a, b = self.a_sign.get().strip(), self.b_sign.get().strip()
        if offline:
            a, b = a or "1", b or "1"
        if a not in ("+1", "1", "-1") or b not in ("+1", "1", "-1"):
            raise ValueError("Enter the measured A and B signs (+1 or -1).")
        return Calibration(int(a), int(b), float(self.a_scale.get()), float(self.b_scale.get()))

    def read_points(self):
        points = []
        for number, line in enumerate(self.points.get("1.0", "end").splitlines(), 1):
            if not line.strip():
                continue
            try:
                x, y = map(float, line.split(","))
            except ValueError as error:
                raise ValueError(f"Line {number} needs two numbers separated by a comma.") from error
            points.append((x, y))
        if not points:
            raise ValueError("Enter at least one target point.")
        return points

    def prepare(self, start, calibration):
        targets = self.read_points()
        segments = plan_path(start, targets, calibration)
        self.targets = targets
        self.preview = [forward(start, calibration)]
        self.preview.extend(forward(segment.angles, calibration) for segment in segments)
        self.draw()
        return segments

    def preview_path(self):
        if self.session and (self.session.running or self.session.commands
                             or self.session.pending in {"CLEAR", "ADD", "RUN"}):
            self.status.set("Wait until the current trajectory finishes before changing the preview.")
            return
        try:
            now = monotonic()
            ready = self.session and self.session.ready(now)
            start = angles_from_counts(self.session.position.counts) if ready else (0.0, 0.0)
            segments = self.prepare(start, self.read_calibration(offline=not ready))
            duration = sum(segment.duration_ms for segment in segments) / 1000
            label = "Preview from live position" if ready else "Offline preview from zero"
            self.status.set(f"{label} · {len(segments)} segments · {duration:.1f} s")
        except ValueError as error:
            self.handle_error(error)

    def run_path(self):
        try:
            session = self.get_session()
            now = monotonic()
            if not session.ready(now):
                raise ValueError("Set the manual zero and wait for READY.")
            calibration = self.read_calibration(offline=False)
            start = angles_from_counts(session.position.counts)
            segments = self.prepare(start, calibration)
            session.run(segments, now)
            self.calibration = calibration
            self.actual = [forward(start, calibration)]
            self.last_sample = session.position.counts
            self.capturing = True
        except (OSError, ValueError) as error:
            self.handle_error(error)

    def poll(self):
        session = self.session
        if session:
            try:
                message, position = session.message, session.position
                session.poll(monotonic())
                if position is not session.position:
                    self.show_position(session.position)
                if message != session.message:
                    self.status.set(session.message)
            except (OSError, ValueError) as error:
                self.disconnect(str(error))
        self.root.after(25, self.poll)

    def show_position(self, position):
        if position is None:
            return
        a, b = position.angles
        ca, cb = position.counts
        readout = f"{position.state}     A {a:+.2f}° ({ca} counts)     B {b:+.2f}° ({cb} counts)"
        if self.calibration is not None and self.actual:
            point = forward(angles_from_counts(position.counts), self.calibration)
            readout += f"     X {point[0]:+.2f}   Y {point[1]:+.2f} mm"
            ended = position.state in {"FAULT", "UNHOMED"} or self.session.ready(monotonic())
            if self.capturing and (position.state == "RUNNING" or ended):
                if position.counts != self.last_sample:
                    self.actual.append(point)
                    self.last_sample = position.counts
                    self.draw()
                if ended:
                    self.capturing = False
        self.feedback.set(readout)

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
        canvas.create_text(ox + 6 * scale, oy + 16, text="X mm", fill="#384759")
        canvas.create_text(ox - 18, oy - 6 * scale, text="Y mm", fill="#384759")
        for path, color in ((self.preview, "#3468b2"), (self.actual, "#c65a22")):
            if len(path) > 1:
                coords = [coord for x, y in path for coord in (ox + x * scale, oy - y * scale)]
                canvas.create_line(*coords, fill=color, width=2)
        for x, y in self.targets:
            px, py = ox + x * scale, oy - y * scale
            canvas.create_oval(px - 4, py - 4, px + 4, py + 4, outline="#3468b2", width=2)


if __name__ == "__main__":
    window = tk.Tk()
    PlotterApp(window)
    window.mainloop()
