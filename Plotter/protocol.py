"""Nonblocking client for the Arduino plotter's line protocol."""

from collections import deque
from dataclasses import dataclass
from math import isfinite

from kinematics import MAX_SEGMENTS


@dataclass(frozen=True)
class Position:
    state: str
    angles: tuple[float, float]
    counts: tuple[int, int]


class Session:
    def __init__(self, port, now):
        self.port = port
        self.position = None
        self.message = "Waiting for controller handshake…"
        self.connected = False
        self.referenced = False
        self.running = False
        self.pending = ""
        self.commands = deque()
        self.start_angles = None
        self.rx = bytearray()
        self.discarding = False
        self.deadline = now + 6
        self.last_hello = self.last_ping = self.last_position = float("-inf")

    def write(self, line):
        data = (line + "\n").encode("ascii")
        if self.port.write(data) != len(data):
            raise OSError("Incomplete serial write.")

    def send(self, line, now):
        self.write(line)
        self.pending = line.split(",", 1)[0]
        self.deadline = now + 2

    def ready(self, now):
        return (self.connected and self.referenced and self.position is not None
                and self.position.state == "READY" and now - self.last_position < 0.35
                and not self.running and not self.pending and not self.commands)

    def zero(self, now):
        if not self.connected or self.running or self.pending or self.commands:
            raise ValueError("Wait until the controller is connected and stopped.")
        self.referenced = False
        self.send("ZERO", now)

    def run(self, segments, now):
        if not self.ready(now):
            raise ValueError("Reference the robot and wait for a fresh READY position.")
        if not segments:
            raise ValueError("The target is already at the starting position.")
        self.start_angles = self.position.angles
        self.commands.extend(segment.command() for segment in segments)
        self.commands.append("RUN")
        self.send("CLEAR", now)
        self.message = f"Uploading {len(segments)} segments…"

    def stop(self, now):
        self.commands.clear()
        self.pending = ""
        self.running = self.referenced = False
        if self.connected:
            self.send("STOP", now)
            self.message = "Stopping…"

    def receive(self, fields, now):
        kind = fields[0]
        if kind == "HELLO" and not self.connected:
            if fields != ["HELLO", "1", str(MAX_SEGMENTS)]:
                raise OSError("Unexpected firmware version. Load the PlotterController sketch.")
            self.connected = True
            self.last_position = now
            self.stop(now)
        elif self.connected and kind == "STATE" and len(fields) == 6:
            state = fields[1]
            if state not in {"READY", "RUNNING", "UNHOMED", "FAULT"}:
                return
            try:
                angles = float(fields[2]), float(fields[3])
                counts = int(fields[4]), int(fields[5])
            except ValueError:
                return
            if not all(map(isfinite, angles)):
                return
            self.position = Position(state, angles, counts)
            self.last_position = now
            if state in {"UNHOMED", "FAULT"}:
                self.referenced = False
            if state == "UNHOMED" and self.running:
                self.running = False
                self.message = "Controller lost its reference. Align and set zero again."
        elif kind == "OK" and fields[1:] == [self.pending] and self.pending:
            command, self.pending = self.pending, ""
            if command == "ZERO":
                self.referenced = True
                # A fresh position must arrive after acknowledgement.
                self.position = None
                self.message = "Manual reference set."
            elif command == "STOP":
                self.message = "Stopped. Align and set zero before moving."
            elif command == "RUN":
                self.running = True
                self.message = "Executing trajectory…"
        elif kind == "ERR" and len(fields) == 3 and fields[1] == self.pending:
            self.commands.clear()
            self.pending = ""
            self.message = f"Controller rejected {fields[1]} ({fields[2]})."
        elif kind == "DONE" and self.running:
            self.running = False
            self.position = None
            self.message = "Trajectory complete."
        elif kind == "FAULT" and len(fields) == 2:
            self.commands.clear()
            self.pending = ""
            self.running = self.referenced = False
            self.message = f"Controller fault ({fields[1]}). Align and set zero to recover."

    def poll(self, now):
        for byte in self.port.read(min(self.port.in_waiting, 2048)):
            if byte == 10:
                if not self.discarding:
                    try:
                        line = self.rx.decode("ascii")
                    except UnicodeDecodeError:
                        line = ""
                    self.receive(line.rstrip("\r").split(","), now)
                self.rx.clear()
                self.discarding = False
            elif len(self.rx) >= 96:
                self.discarding = True
            elif not self.discarding:
                self.rx.append(byte)
        if not self.connected:
            if now >= self.deadline:
                raise OSError("No plotter handshake. Check the port and selected sketch.")
            if now - self.last_hello >= 0.45:
                self.write("HELLO")
                self.last_hello = now
            return
        if now - self.last_position >= 2:
            raise OSError("Controller telemetry timed out.")
        if self.pending and now >= self.deadline:
            raise OSError(f"No acknowledgement for {self.pending}.")
        if now - self.last_ping >= 0.2:
            self.write("PING")
            self.last_ping = now
        if self.commands and not self.pending:
            command = self.commands.popleft()
            if command == "RUN" and not self.start_unchanged(now):
                self.stop(now)
                self.message = "Start position changed. Align and set zero again."
            else:
                self.send(command, now)

    def start_unchanged(self, now):
        return (self.referenced and self.position is not None and self.position.state == "READY"
                and now - self.last_position < 0.35
                and all(abs(actual - start) <= 0.55
                        for actual, start in zip(self.position.angles, self.start_angles)))
