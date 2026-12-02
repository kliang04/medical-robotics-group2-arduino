"""Nonblocking client for the Arduino plotter's line protocol."""

from collections import deque
from dataclasses import dataclass
from math import isfinite

from kinematics import DEGREES_PER_COUNT, MAX_SEGMENTS


@dataclass(frozen=True)
class RackReference:
    """Signed EMG30 coordinates in the frame of the bench witness mark."""
    witness: int
    pen_stops: tuple[int, int] | None = None

    def __post_init__(self):
        if type(self.witness) is not int or not -190 <= self.witness <= 121:
            raise ValueError("The witness count must be an integer from -190 through 121.")
        if self.pen_stops is not None:
            lo, hi = self.pen_stops
            if type(lo) is not int or type(hi) is not int or not -186 < lo < hi < 117:
                raise ValueError("Measured pen stops must satisfy -186 < reverse < forward < 117.")

    @property
    def mode(self):
        return "BARE" if self.pen_stops is None else "PEN"

    @property
    def stops(self):
        return self.pen_stops or (-186, 117)

    def command(self):
        command = f"AREF,{self.witness},{self.mode}"
        if self.pen_stops is not None:
            lo, hi = self.pen_stops
            command += f",{lo},{hi}"
        return command


@dataclass(frozen=True)
class Position:
    state: str
    angles: tuple[float, float]
    counts: tuple[int, int]
    rack: int | None


class Session:
    def __init__(self, port, now):
        self.port = port
        self.position = None
        self.message = "Waiting for controller handshake…"
        self.connected = False
        self.referenced = False
        self.rack_reference = self.pending_reference = None
        self.running = False
        self.run_started = self.run_finished = False
        self.reference_number = 0
        self.controller_state = None
        self.last_fault = None
        self.upload_total = self.upload_acked = 0
        self.pending = ""
        self.commands = deque()
        self.start_counts = None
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
        return (self.connected and self.referenced and self.rack_reference is not None
                and self.position is not None and self.position.rack is not None
                and self.position.state == "READY" and now - self.last_position < 0.35
                and not self.running and not self.pending and not self.commands)

    @property
    def motion_pending(self):
        return self.running or self.pending in {"CLEAR", "ADD", "RUN"} or bool(self.commands)

    def can_register(self):
        return (self.connected and not self.motion_pending and not self.pending
                and self.controller_state != "RUNNING")

    def register_rack(self, reference, now):
        if not self.can_register():
            raise ValueError("Wait until the controller is connected and stopped.")
        self.send(reference.command(), now)
        self.rack_reference = None
        self.pending_reference = reference
        self.referenced = False
        self.message = "Registering rack witness…"

    def can_zero(self):
        if not self.can_register() or not self.rack_reference or not self.position:
            return False
        rack = self.position.rack
        limits = self.rack_reference.pen_stops
        return rack is not None and (limits is None or limits[0] <= rack <= limits[1])

    def zero(self, now):
        if not self.can_zero():
            raise ValueError("Register the rack and align the stationary mechanism inside its work range.")
        self.send("ZERO", now)
        self.message = "Setting manual zero…"

    def check_rack_path(self, segments):
        reference = self.rack_reference
        previous = self.position.rack
        lo, hi = reference.stops
        if reference.pen_stops and not lo <= previous <= hi:
            raise ValueError(f"Rack is outside the measured pen range [{lo}, {hi}].")
        # Increasing shaft counts decrease the signed rack coordinate. Drawing ZERO
        # can change between jobs, so derive its machine coordinate from this sample.
        rack_at_paper_zero = previous + self.position.counts[0]
        for index, segment in enumerate(segments, 1):
            target = rack_at_paper_zero - round(segment.angles[0], 6) / DEGREES_PER_COUNT[0]
            if ((target > hi and (segment.endpoint or target > previous)) or
                    (target < lo and (segment.endpoint or target < previous))):
                raise ValueError(f"Segment {index} requests rack count {target:.2f} outside "
                                 f"the {reference.mode} limits [{lo}, {hi}].")
            previous = target

    def run(self, segments, now):
        if not self.ready(now):
            raise ValueError("Reference the robot and wait for a fresh READY position.")
        if not segments:
            raise ValueError("The target is already at the starting position.")
        self.check_rack_path(segments)
        self.start_counts = self.position.counts
        self.commands.extend(segment.command() for segment in segments)
        a, b = self.start_counts
        self.commands.append(f"RUN,{a},{b}")
        self.send("CLEAR", now)
        self.run_started = self.run_finished = False
        self.upload_acked, self.upload_total = 0, len(segments)
        self.update_upload_message()

    def update_upload_message(self):
        self.message = f"Uploading {self.upload_acked}/{self.upload_total} segments…"

    def stop(self, now):
        self.commands.clear()
        self.pending_reference = None
        self.pending = ""
        self.running = self.referenced = self.run_started = self.run_finished = False
        if self.connected:
            self.send("STOP", now)
            self.message = "Stop requested. Waiting for controller acknowledgement…"

    def mark_running(self):
        self.pending = ""
        self.running = self.run_started = True
        self.message = "Executing trajectory…"

    def finish_run(self, confirmed):
        self.pending = ""
        self.running = False
        self.run_finished = True
        if confirmed:
            self.run_started = True
            self.position = None
            self.message = "Trajectory complete."
        else:
            self.message = "Trajectory stopped. Result unconfirmed (completion message missing)."

    def lose_reference(self, message):
        self.commands.clear()
        self.pending = ""
        self.running = self.referenced = self.run_started = self.run_finished = False
        self.message = message

    def note_fault(self, reason=None):
        if reason or self.controller_state != "FAULT":
            self.last_fault = reason or "Reason unavailable"
        self.controller_state = "FAULT"

    def receive_state(self, state):
        if state == "RUNNING" and self.pending == "RUN":
            self.mark_running()
        elif state == "READY" and self.running:
            self.finish_run(confirmed=False)
        elif state in {"FAULT", "UNHOMED"} and self.pending in {"ZERO", "STOP"}:
            # Telemetry may precede the reply to a command already on the wire.
            self.referenced = False
        elif state in {"FAULT", "UNHOMED"} and (self.referenced or self.motion_pending):
            message = ("Controller fault (reason unavailable). Align and set zero to recover."
                       if state == "FAULT" else "Controller lost its reference. Align and set zero again.")
            self.lose_reference(message)

    def receive(self, fields, now, on_position=None):
        kind = fields[0]
        if kind == "HELLO" and not self.connected:
            if fields != ["HELLO", "3", str(MAX_SEGMENTS)]:
                raise OSError("Load the matching PlotterController v3 firmware with EMG30 limits.")
            self.connected = True
            self.last_position = now
            self.stop(now)
        elif self.connected and kind == "STATE" and len(fields) == 7:
            state = fields[1]
            if state not in {"READY", "RUNNING", "UNHOMED", "FAULT"}:
                return
            try:
                angles = float(fields[2]), float(fields[3])
                counts = int(fields[4]), int(fields[5])
                rack = None if fields[6] == "?" else int(fields[6])
            except ValueError:
                return
            if not all(map(isfinite, angles)):
                return
            self.position = Position(state, angles, counts, rack)
            if rack is None and self.rack_reference is not None:
                self.rack_reference = None
                self.lose_reference("Rack reference lost. Register the physical witness again.")
            self.last_position = now
            if state == "FAULT":
                self.note_fault()
            else:
                self.controller_state = state
            self.receive_state(state)
            if on_position is not None:
                on_position(self.position)
        elif kind == "OK" and fields[1:] == [self.pending] and self.pending:
            command, self.pending = self.pending, ""
            if command == "AREF":
                self.rack_reference, self.pending_reference = self.pending_reference, None
                self.position = None
                self.message = "Rack registered. Align the paper origin and set manual zero."
            elif command == "ZERO":
                self.referenced = True
                self.reference_number += 1
                # A fresh position must arrive after acknowledgement.
                self.position = None
                self.message = "Manual reference set."
            elif command == "STOP":
                self.controller_state = "UNHOMED"
                self.message = ("Stopped. Align and set zero before moving." if self.rack_reference
                                else "Stopped. Register the rack at its physical witness.")
            elif command == "ADD":
                self.upload_acked += 1
                self.update_upload_message()
            elif command == "RUN":
                self.mark_running()
        elif kind == "ERR" and len(fields) == 3 and fields[1] == self.pending:
            self.commands.clear()
            self.pending = ""
            self.pending_reference = None
            if fields[1:] == ["RUN", "START_CHANGED"]:
                self.lose_reference("Start position changed. Align and set zero again.")
            else:
                self.message = f"Controller rejected {fields[1]} ({fields[2]})."
        elif fields == ["DONE"] and (self.running or self.pending == "RUN"):
            self.finish_run(confirmed=True)
        elif kind == "FAULT" and len(fields) == 2:
            self.note_fault(fields[1])
            if self.pending != "STOP":
                self.lose_reference(f"Controller fault ({fields[1]}). Align and set zero to recover.")

    def poll(self, now, on_position=None):
        for byte in self.port.read(min(self.port.in_waiting, 2048)):
            if byte == 10:
                if not self.discarding:
                    try:
                        line = self.rx.decode("ascii")
                    except UnicodeDecodeError:
                        line = ""
                    self.receive(line.rstrip("\r").split(","), now, on_position)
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
            # Resolve a missing RUN reply only after consuming the current batch.
            # An older READY line may precede RUNNING or the reply in that batch.
            if (self.pending == "RUN" and self.last_position == now and self.position is not None
                    and self.position.state == "READY"):
                self.finish_run(confirmed=False)
            else:
                raise OSError(f"No acknowledgement for {self.pending}.")
        if now - self.last_ping >= 0.2:
            self.write("PING")
            self.last_ping = now
        if self.commands and not self.pending:
            command = self.commands.popleft()
            if command.startswith("RUN,") and not self.start_unchanged(now):
                self.stop(now)
                self.message = "Start position changed. Align and set zero again."
            else:
                self.send(command, now)

    def start_unchanged(self, now):
        return (self.referenced and self.position is not None and self.position.state == "READY"
                and now - self.last_position < 0.35
                and self.position.counts == self.start_counts)
