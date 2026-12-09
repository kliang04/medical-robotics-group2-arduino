"""Host state machine for the isolated midspan commissioning firmware.

Use a 115200 baud port with nonblocking reads and bounded writes. All `now`
arguments use the same monotonic clock in seconds. Invalid requests raise
ValueError, and I/O failures raise OSError and revoke local authorization.
"""

import re


_LINE_LIMIT = 255
_READ_LIMIT = 4096
_CAPS = {"A": (8, 80, 35, 2, 3), "B": (18, 80, 45, 6, 4)}
_MODES = {"LOCKED", "IDLE", "ARMED", "PULSE", "SETTLING", "FAULT"}
_TRIGGERS = {"STEP", "TIMER", "STOP", "FAULT", "LINK"}


def _sid(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9A-F]{8}", value)


def _integer(value, low, high):
    return re.fullmatch(r"-?[0-9]{1,10}", value) and low <= int(value) <= high


class CommissionSession:
    """Explicit HELLO, STOP, OPEN, then single-click ARM and GO."""

    def __init__(self, port, now):
        self.port = port
        self.mode = "LOCKED"
        self.sid = None
        self.position = None
        self._compatible = False
        self._stop_confirmed = False
        self._pending = None
        self._deadline = now
        self._ping_due = now
        self._bounds = None
        self._opening = None
        self._first_bounds = None
        self._used_sids = set()
        self._next_n = 1
        self._sample = None
        self._interrupted_samples = {}
        self._line = bytearray()
        self._discard = False
        self._closed = False

    def _revoke(self):
        self.sid = None
        self.position = None
        if self.mode != "FAULT":
            self.mode = "LOCKED"
        self._pending = None
        self._opening = None
        self._bounds = None
        self._stop_confirmed = False
        if self._sample is not None and self._sample[4] is not None:
            self._interrupted_samples[self._sample[:2]] = self._sample
        self._sample = None

    def _write(self, *fields):
        frame = (",".join(map(str, fields)) + "\n").encode("ascii")
        try:
            if self._closed or self.port.write(frame) != len(frame):
                raise OSError("Commissioning serial write incomplete")
        except OSError:
            self._revoke()
            self._compatible = False
            raise

    def _wait(self, operation, now, duration=2):
        self._pending = operation
        self._deadline = now + duration

    def hello(self, now):
        if self.sid is not None or self._pending is not None:
            raise ValueError("Stop the current operation before HELLO")
        self._compatible = False
        self._stop_confirmed = False
        self._write("HELLO")
        self._wait("HELLO", now)

    def stop(self, now):
        already_waiting = self._pending == "STOP"
        if already_waiting:
            return
        self._revoke()
        self._write("STOP")
        self._wait("STOP", now)

    def open(self, sid, bounds, now):
        if not self._compatible or not self._stop_confirmed or self._pending is not None:
            raise ValueError("Confirm HELLO and STOP before OPEN")
        if self.mode == "FAULT" or not _sid(sid) or sid in self._used_sids:
            raise ValueError("OPEN requires a fresh sid and a board without a fault")
        bounds = tuple(bounds)
        if len(bounds) != 4 or any(type(value) is not int for value in bounds):
            raise ValueError("OPEN bounds must be four integer counts")
        alo, ahi, blo, bhi = bounds
        if not (-8 <= alo <= 0 <= ahi <= 8 and -18 <= blo <= 0 <= bhi <= 18):
            raise ValueError("OPEN bounds must contain zero and fit inside the board caps")
        if self._first_bounds is not None:
            fa, fb, fc, fd = self._first_bounds
            if not (fa <= alo <= ahi <= fb and fc <= blo <= bhi <= fd):
                raise ValueError("OPEN cannot enlarge the first window")
        self._stop_confirmed = False
        self._used_sids.add(sid)
        self._write("OPEN", sid, *bounds)
        self._opening = (sid, bounds)
        self._wait("OPEN", now)

    def _require_idle(self):
        if self.sid is None or self.mode != "IDLE" or self.position is None or self._pending:
            raise ValueError("Commissioning session must be confirmed and idle")

    def align(self, now):
        self._require_idle()
        self._write("ALIGN", self.sid)
        self._wait("ALIGN", now)

    def step(self, axis, direction, pwm, ms, step, reserve, now):
        self._require_idle()
        if axis not in _CAPS or any(type(value) is not int for value in
                                    (direction, pwm, ms, step, reserve)):
            raise ValueError("Invalid single-step parameters")
        _, max_pwm, max_ms, max_step, min_reserve = _CAPS[axis]
        if not (direction in (-1, 1) and 1 <= pwm <= max_pwm and 1 <= ms <= max_ms
                and 1 <= step <= max_step and reserve >= min_reserve):
            raise ValueError("Single-step parameters exceed the board limits")
        index = 0 if axis == "A" else 1
        limit = self._bounds[2 * index + (direction == 1)]
        if direction * (limit - self.position[index]) < step + reserve:
            raise ValueError("The requested direction has insufficient window clearance")
        seq = self._next_n
        self._next_n += 1
        self._write("ARM", self.sid, seq, axis, direction, pwm, ms, step, reserve)
        self._sample = (self.sid, str(seq), axis, str(direction), None,
                        self._bounds[2 * index:2 * index + 2], step, reserve)
        self.mode = "ARMED"
        self._wait("ARM", now)

    def _ping(self, now):
        self._write("PING", self.sid)
        self._ping_due = now + 0.2

    def _positions(self, values, inside_window=True):
        if not (_integer(values[0], -8, 8) and _integer(values[1], -18, 18)):
            return None
        a, b = map(int, values)
        if inside_window:
            alo, ahi, blo, bhi = self._bounds
            if not (alo <= a <= ahi and blo <= b <= bhi):
                return None
        return a, b

    def _accept_sample(self, fields, now):
        key = fields[1:3]
        active = self._pending == "SAMPLE" and key == self._sample[:2]
        expected = self._sample if active else self._interrupted_samples.get(key)
        if expected is None:
            if key and key[0] != self.sid and key[0] in self._used_sids:
                return None
            return False if self._pending == "SAMPLE" else None
        if not active and len(fields) == 14 and fields[13] == "STABLE":
            return None
        if not self._valid_sample(fields, expected):
            self._interrupted_samples.pop(key, None)
            self._sample = None
            return False
        if not active:
            del self._interrupted_samples[key]
            return True
        self._sample = None
        if fields[13] == "TRUNCATED":
            self.stop(now)
            return True
        a, b = self.position
        end = int(fields[11])
        self.position = (end, b) if fields[3] == "A" else (a, end)
        self.mode = "IDLE"
        self._pending = None
        return True

    def _valid_sample(self, fields, expected):
        if len(fields) != 14 or fields[1:5] != expected[:4]:
            return False
        trigger, status = fields[5], fields[13]
        if trigger not in _TRIGGERS or status not in ("STABLE", "TRUNCATED"):
            return False
        stable = status == "STABLE"
        if stable and trigger not in ("STEP", "TIMER"):
            return False
        telemetry = []
        for index, value in enumerate(fields[6:13]):
            low = 0 if index in (4, 6) else -(2**31)
            high = 2**32 - 1 if index == 6 else 2**31 - 1
            if not stable and value == "?":
                telemetry.append(None)
            elif _integer(value, low, high):
                telemetry.append(int(value))
            else:
                return False
        start, trip, off, peak, rebound, end, _ = telemetry
        direction = int(expected[3])
        (low, high), step, reserve = expected[5:]
        limit = high if direction == 1 else low
        # GO checks fresh encoder counts. The last host position may be older.
        if start is not None and (
            not low <= start <= high or direction * (limit - start) < step + reserve
        ):
            return False
        if peak is not None and any(
            value is not None and direction * (peak - value) < 0 for value in (off, end)
        ):
            return False
        coast_reference = peak if peak is not None else off
        if coast_reference is not None and end is not None and rebound is not None:
            retreat = direction * (coast_reference - end)
            if rebound < (retreat if stable else min(retreat, 2**31 - 1)):
                return False
        if trigger == "STEP" and start is not None and trip is not None:
            if direction * (trip - start) < step:
                return False
        if not stable:
            return True
        return (
            all(low <= value <= high for value in (trip, off, peak, end))
            and direction * (trip - start) >= 1
            and direction * (peak - start) >= 1
            and direction * (off - trip) >= 0
            and direction * (peak - off) <= reserve
            and direction * (peak - start) <= step + reserve
            and rebound <= direction * (peak - (low if direction == 1 else high))
        )

    def _event(self, fields, now):
        operation = self._pending
        if fields == ("HELLO", "MC", "1") and operation == "HELLO":
            self._compatible = True
            self._pending = None
        elif fields[0] == "HELLO" and operation == "HELLO":
            self._pending = None
            return ("ERR", "HELLO", "INCOMPATIBLE")
        elif fields == ("OK", "STOP") and operation == "STOP":
            self._pending = None
            self._stop_confirmed = self._compatible
        elif operation == "OPEN" and fields == ("OK", self._opening[0], "OPEN"):
            self.sid, self._bounds = self._opening
            self._opening = None
            if self._first_bounds is None:
                self._first_bounds = self._bounds
            self._next_n = 1
            self._ping(now)
            self._write("STATE?")
            self._wait("STATE", now)
        elif operation == "STATE" and len(fields) == 4 and fields[0] == "STATE":
            if fields[1] not in _MODES:
                return None
            position = self._positions(fields[2:])
            if fields[1] == "IDLE" and position is not None:
                self.position = position
                self.mode = "IDLE"
                self._pending = None
            else:
                if fields[1] == "FAULT":
                    self.mode = "FAULT"
                self.stop(now)
        elif (operation == "ALIGN" and len(fields) == 4
              and fields[:2] == ("ALIGNED", self.sid)):
            position = self._positions(fields[2:])
            if position is None:
                return None
            self.position = position
            self._pending = None
        elif operation == "ARM" and fields == ("ARMED", *self._sample[:2]):
            sid, seq = self._sample[:2]
            self._sample = (*self._sample[:4], now, *self._sample[5:])
            self.mode = "PULSE"
            self._wait("SAMPLE", now, 3)
            self._write("GO", sid, seq)
        elif fields[0] == "SAMPLE" and self._compatible:
            accepted = self._accept_sample(fields, now)
            if accepted is None:
                return None
            if not accepted:
                self.mode = "FAULT"
                self.stop(now)
                return ("ERR", "SAMPLE", "INVALID_EVIDENCE")
        elif fields[0] == "FAULT" and self._compatible and len(fields) == 2 and fields[1]:
            self.mode = "FAULT"
            self.stop(now)
        elif fields[0] == "ERR" and len(fields) == 3 and fields[2]:
            failed_op = {"STATE": "STATE?", "SAMPLE": "GO"}.get(operation, operation)
            if fields[1] != failed_op:
                return None
            if operation in ("HELLO", "STOP"):
                self._revoke()
            else:
                self.stop(now)
        else:
            return None
        return fields

    def poll(self, now):
        """Service bounded input and return validated CSV fields as tuples."""
        if self._closed:
            return []
        events = []
        if self._pending is not None and now >= self._deadline:
            expired = self._pending
            if expired in ("HELLO", "STOP"):
                self._revoke()
            else:
                self.stop(now)
            events.append(("ERR", {"STATE": "STATE?", "SAMPLE": "GO"}.get(expired, expired),
                           "TIMEOUT"))
        if self.sid is not None and now >= self._ping_due:
            if now >= self._ping_due + 0.8:
                self.stop(now)
                events.append(("ERR", "PING", "TIMEOUT"))
            else:
                self._ping(now)
        try:
            count = min(self.port.in_waiting, _READ_LIMIT)
            chunk = self.port.read(count) if count > 0 else b""
        except OSError:
            self._revoke()
            self._compatible = False
            raise
        for byte in chunk:
            if byte == 10:
                if not self._discard:
                    line = bytes(self._line)
                    if line.endswith(b"\r"):
                        line = line[:-1]
                    if 0 < len(line) <= _LINE_LIMIT and all(32 <= b <= 126 for b in line):
                        event = self._event(tuple(line.decode("ascii").split(",")), now)
                        if event is not None:
                            events.append(event)
                self._line.clear()
                self._discard = False
            elif not self._discard:
                self._line.append(byte)
                if len(self._line) > _LINE_LIMIT + 1:
                    self._line.clear()
                    self._discard = True
        return events

    def close(self):
        if self._closed:
            return
        try:
            self.stop(0)
        finally:
            self._closed = True
            self._revoke()
            self.port.close()
