"""KEATS2 host serial session and immutable receive events."""

from dataclasses import dataclass
import re

import travel_profile as profiles
from kinematics import check_angles

UINT = 2**32 - 1
STATE_WINDOW = 64
# Legacy timings and PWM. V5 retains the timings and uses its own presets.
V5_JOG_PWM = {"A": (95, 105), "B": (75, 85)}
JOG_PULSES = {"A": {2: (80,55), 5: (80,70), 10: (80,110)},
              "B": {2: (50,55), 5: (50,65), 20: (50,120)}}
A_COAST_LIMIT = 15
B_LONG_COAST_LIMIT = 20
A_LONG_TRIAL_EXTRA = 8
INWARD_PULSE = {"A": (80,55,2), "B": (50,45,1)}


def center_jog_pulse(axis, direction, counts):
    if direction not in (-1,1) or type(counts) is not int or counts not in JOG_PULSES.get(axis, {}):
        raise ValueError("Select a valid count for this axis")
    return (*JOG_PULSES[axis][counts], counts)


def jog_end(raw, axis, direction, length):
    i = "AB".index(axis)
    end = list(raw)
    end[i] = (end[i] + direction * length) & UINT
    return tuple(end)


MODES = frozenset("IDLE READY JOG SETTLING RUN FAULT".split())
FAULTS = frozenset("ENCODER PRESTART_MOTION REVERSE OTHER_AXIS COAST NO_FEEDBACK UNSTABLE LINK_TIMEOUT TRACKING TRAVEL_LIMIT WINDOW TX_TIMEOUT RX_ERROR CONTROL_TIME INTERNAL".split())
ERRORS = frozenset("TRACKING ARG VERSION SESSION SEQ BUSY STALE LIMIT CONFIG QUEUE HEARTBEAT FAULT RESET_REQUIRED VERIFY_A VERIFY_B".split())
OPS = frozenset("JOG MARK CFG CLEAR ADD RUN UNFAULT CALBEGIN".split())


INVALID_FRAME = "invalid KEATS2 frame"


def require(condition, message=INVALID_FRAME):
    if not condition:
        raise ValueError(message)


def number(value, low=0, high=UINT):
    require(re.fullmatch(r"0|-?[1-9][0-9]*", value))
    result = int(value)
    require(low <= result <= high)
    return result


def hexadecimal(value, width):
    require(re.fullmatch(f"[0-9A-F]{{{width}}}", value))
    return value


def choice(value, options):
    require(value in options)
    return value


def optional(parse, value):
    return None if value == "-" else parse(value)


def newer(value, old):
    return 0 < ((value - old) & UINT) < 2**31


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


@dataclass(frozen=True)
class State:
    b: str
    g: int
    n: int
    t: int
    mode: str
    e: int
    rA: int
    rB: int
    ta: int | None
    tb: int | None
    aa: int
    ab: int
    pa: int
    pb: int
    job: int
    op: int
    seg: int | None
    id: str | None
    mask: int
    fault: str | None
    now: float

    @property
    def raw(self):
        return self.rA, self.rB

    @property
    def boot(self):
        return self.b

    @property
    def gen(self):
        return self.g

    @property
    def epoch(self):
        return self.e


@dataclass(frozen=True)
class Event:
    kind: str
    now: float
    boot: str | None
    gen: int | None
    q: int | None = None
    data: object = None
    op: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class JogDone:
    e: int
    rA: int
    rB: int
    trip: int
    off: int
    peak: int
    final: int
    off_us: int
    why: str


@dataclass(frozen=True)
class Diagnostic:
    axis: str
    first_us: int
    off_us: int
    peak_delta: int
    final_delta: int
    fault: str | None = None
    cut: str | None = None
    trip: int | None = None
    off: int | None = None


@dataclass(frozen=True)
class Mark:
    k: str
    e: int
    rA: int
    rB: int
    mask: int

    @property
    def raw(self):
        return self.rA, self.rB


@dataclass(frozen=True)
class Done:
    job: int
    n: int
    t: int
    sample: State | None


@dataclass(frozen=True)
class Request:
    op: str
    q: int
    deadline: float
    args: tuple
    raw: tuple
    sample_n: int


def parse_state(f, now):
    require(len(f) == 21)
    _, b, g, n, t, mode, e, ra, rb, ta, tb, aa, ab, pa, pb, job, op, seg, id_, mask, fault = f
    def angle(v):
        return number(v, -2**63, 2**63 - 1)
    state = State(hexadecimal(b, 32), number(g), number(n), number(t), choice(mode, MODES),
                  number(e), number(ra), number(rb), optional(angle, ta), optional(angle, tb),
                  angle(aa), angle(ab), number(pa, -255, 255), number(pb, -255, 255),
                  number(job), number(op), optional(lambda v: number(v, 0, 119), seg),
                  optional(lambda v: hexadecimal(v, 16), id_), number(mask, 0, 31),
                  optional(lambda v: choice(v, FAULTS), fault), now)
    require((state.ta is None) == (state.tb is None))
    require((state.mode == "FAULT") == (state.fault is not None))
    require(state.mode not in ("IDLE", "READY", "FAULT", "SETTLING") or not (state.pa or state.pb))
    return state


class Session:
    def __init__(self, port, now, *, sid_factory=None):
        self.port = port
        self.uid = self.boot = self.generation = self.last_state = None
        self.link_terminated = False
        self.link_warning = None
        self._stop_reason = None
        self._phase = "hello"
        self.v5 = self.supports_center = False
        self._bad_frames = 0
        self._hello_at = now + (1.8 if hasattr(port, "dtr") else 0)
        self._deadline = self._hello_at + 4
        self._ping_at = now
        self._lease_until = None
        self._last_ping_n = None
        self._q = self._h = 0
        self._events = []
        self._rx = bytearray()
        self._discard = False
        self._partial = False
        self._stop_ack = None
        self._stop_state = None
        self._request = None
        self._last_reply = None
        self._cfg = None
        self._calibration = None
        self._binding = None
        self._persisted = None
        self._upload = None
        self._active = None
        self._done = None
        self._samples = {}
        self._marks = {}
        self.edge_raw = {}  # Boot-local safety limits survive STOP; never substitute for new MARK evidence.
        self._observed_guards = profiles.DEFAULT_GUARDS
        self._observed_guard_directions = set()
        self._exceeded_guard_directions = frozenset()
        self._jog_epoch = None
        self._probes = {}
        self.reset_trials()
        self._stopped_fault = None
        self._quiet_since = None
        self._clearing = None
        self._reset_required = False
        self._verify_axes = set()

    @property
    def pending(self):
        return self._request

    @property
    def running(self):
        return self._active is not None

    @property
    def motion_pending(self):
        return self.running or self._upload is not None or self._calibration is not None or (
            self.pending is not None and self.pending.op in ("JOG", "CALBEGIN"))

    def _emit(self, kind, now, q=None, data=None, op=None, reason=None):
        self._events.append(Event(kind, now, self.boot, self.generation, q, data, op, reason))

    def _write(self, *fields):
        self._write_bytes((",".join(map(str, fields)) + "\n").encode("ascii"))

    def _write_bytes(self, payload):
        require(not self.link_terminated and len(payload) <= 256)
        self._partial = True
        count = self.port.write(payload)
        if count != len(payload):
            raise OSError("serial short write")
        self._partial = False

    def _clear_work(self):
        self._request = self._last_reply = self._cfg = self._binding = self._persisted = None
        self._upload = self._active = self._done = None
        self._samples.clear()
        self._marks.clear()
        self._jog_epoch = None
        self._calibration = self._clearing = self._lease_until = None

    def _terminate(self, now, reason):
        self._clear_work()
        self.link_terminated = True
        if reason == "LINK_WARNING":
            self.link_warning = reason
        self._phase = "terminated"
        self._emit("error", now, reason=reason)

    def _begin_stop(self, now, reason):
        self.reset_trials()
        self._stop_reason = reason
        self._clear_work()
        self._phase = "stop"
        self._deadline = now + 2
        self._stop_ack = None
        self._stop_state = None
        if self._partial:
            try:
                self._write_bytes(b"!\n")
            except OSError:
                pass
        try:
            self._write("STOP")
        except OSError:
            pass

    def stop(self, now):
        if self.link_terminated or self._phase == "stop":
            return
        if self.boot is None:
            self._terminate(now, "LINK_WARNING")
        else:
            self._begin_stop(now, "OPERATOR")

    def revoke(self, now, reason):
        if self.link_terminated or self._phase == "stop":
            return
        if self.boot is None:
            self._terminate(now, reason)
            return
        self._emit("error", now, reason=reason)
        self._begin_stop(now, reason)

    def _fresh(self, now, modes):
        state = self.last_state
        return (self._phase == "online" and state is not None
                and (self._stopped_fault is None or state.mode == "FAULT")
                and state.mode in modes and not (state.pa or state.pb)
                and (self._jog_epoch is None or state.e == self._jog_epoch)
                and 0 <= now - state.now < .350)

    def _snapshot(self, now, epoch):
        require(self._fresh(now, ("IDLE", "READY")) and not self.motion_pending
                and self.pending is None and self._cfg is None and self.last_state.e == epoch
                and type(epoch) is int, "fresh, idle snapshot required")
        return self.last_state

    def _request_send(self, now, op, *args):
        require(self.pending is None)
        if self._q == UINT:
            self.revoke(now, "SEQ")
            raise ValueError("command sequence exhausted")
        self._q += 1
        self._request = Request(op, self._q, now + (2.5 if op == "JOG" else 2), args,
                                self.last_state.raw, self.last_state.n)
        try:
            self._write(op, self.boot, self.generation, self._q, *args)
        except OSError:
            self.revoke(now, "SERIAL_WRITE")
        return self._q

    @property
    def next_request_q(self):
        return self._q + 1

    def reset_trials(self):
        self.jog_passes = {}
        self.traversed = None
        self.segment = None

    def long_trial(self, axis, direction, step):
        return step == (10 if axis == "A" else 20) and self.jog_passes.get((axis,direction,step), 0) < 2

    def jog_distance(self, axis, direction, step):
        side = profiles.GUARD_DIRECTIONS.index((axis,direction))
        if self.v5:
            return step + self.observed_guards[side]
        trial = (A_LONG_TRIAL_EXTRA if axis == "A" else 12) if self.long_trial(axis,direction,step) else 0
        floor = A_COAST_LIMIT + profiles.COAST_MARGIN if axis == "A" else 12
        if axis == "B" and step == 20:
            floor = B_LONG_COAST_LIMIT + profiles.COAST_MARGIN
        return step + max(floor, self.observed_guards[side]) + trial

    def distance(self, axis, direction):
        key = axis + ("MAX" if direction == 1 else "MIN")
        edge = self.edge_raw.get(key)
        if edge is not None:
            return direction * profiles.machine_counts(edge,self.last_state.raw)["AB".index(axis)]

    def release_jog(self, now):
        if self.v5 and self.pending and self.pending.op == "JOG":
            try:
                self._write("RELEASE")
            except OSError:
                self.revoke(now, "SERIAL_WRITE")

    def jog_room(self, axis, direction, step):
        """Board-independent check of every bound reported by STOP, MARK or CFG."""
        dest = self.distance(axis,direction)
        required = self.jog_distance(axis,direction,step)
        near = []
        for i,(ax,sign) in enumerate(profiles.GUARD_DIRECTIONS):
            room = self.distance(ax,sign)
            if room is None:
                continue
            opposite = self.distance(ax,-sign)
            if (room < 0 and not self.v5) or (opposite is not None and room+opposite <=
                            self.observed_guards[i]+self.observed_guards[i^1]):
                return False, False
            if self.v5 and -profiles.JITTER[i//2] <= room < 0:
                continue
            if room < self.observed_guards[i]:
                near.append((ax,-sign))
        inward = (axis,direction) in near and step == INWARD_PULSE[axis][2]
        return ((dest is None or dest >= required) and
                (inward if near else step != 1)), inward

    def segment_fits(self, axis, direction, step):
        seg, state = self.segment, self.last_state
        if not seg or not state:
            return False
        key, end, e, q = seg
        return (key == (self.boot,self.generation,axis,direction,step) and state.e == e and
                self.next_request_q == q+1 and direction *
                profiles.machine_counts(end,state.raw)["AB".index(axis)] >= self.jog_distance(axis,direction,step))

    def jog(self, axis, direction, pwm, ms, step, now, *, epoch, proof=0):
        self._snapshot(now, epoch)
        require(axis in JOG_PULSES and type(direction) is int and direction in (-1,1))
        expected = JOG_PULSES[axis].get(step)
        retreat = INWARD_PULSE[axis]
        allowed = V5_JOG_PWM[axis] if self.v5 else (retreat[0],)
        require(all(type(v) is int for v in (pwm,ms,step,proof)) and pwm in allowed and
                ((expected and ms == expected[1]) or (ms,step) == retreat[1:]),
                "invalid jog pulse")
        fits, inward = self.jog_room(axis,direction,step)
        require(fits, "Insufficient clearance or inside a protected zone")
        dest = self.distance(axis,direction)
        required = self.jog_distance(axis,direction,step)
        if proof == -2:
            require(not inward and not self.long_trial(axis,direction,step) and
                    self.segment_fits(axis,direction,step), "Confirmed path exhausted")
        elif proof > 0:
            b_span = profiles.V5_B_SPAN if self.v5 else profiles.KEATS_B_SPAN
            require(required <= proof <= (profiles.KEATS_A_SPAN if axis == "A" else b_span) and
                    (dest is None or proof <= dest), "Confirmed clearance is insufficient or exceeds a limit")
        elif proof == -1:
            path = self.traversed
            require(path is not None and path[:3] == (axis,epoch,self.last_state.raw) and
                    direction * profiles.machine_counts(path[3 if direction < 0 else 4],self.last_state.raw)["AB".index(axis)] >= required,
                    "Insufficient verified path or reference changed")
        else:
            require(proof == 0, "invalid clearance field")
        q = self._request_send(now, "JOG", epoch, axis, direction, pwm, ms, step, *((proof,) if proof else ()))
        if self._request is None:
            return None
        if proof > 0:
            self.segment = ((self.boot,self.generation,axis,direction,step),
                            jog_end(self.last_state.raw,axis,direction,proof),None,q)
        elif proof != -2:
            self.segment = None
        self._probes[self.generation, q] = axis
        if len(self._probes) > STATE_WINDOW:
            del self._probes[next(iter(self._probes))]
        return q

    def can_clear_fault(self, now):
        state = self.last_state
        since = self._quiet_since
        return (self._fresh(now, ("FAULT",)) and self._stop_ack == "FAULT"
                and self._stopped_fault == "NO_FEEDBACK"
                and state.fault == self._stopped_fault and not self._reset_required
                and self.pending is None and self._clearing is None and since is not None
                and 300 <= ((state.t - since.t) & UINT) < 2**31)

    def clear_fault(self, now):
        require(self.can_clear_fault(now), "settled NO_FEEDBACK and confirmed STOP required")
        state = self.last_state
        q = self._request_send(now, "UNFAULT", state.e)
        if self.pending:
            self._clearing = (q, state.n, now + 2)
        return q

    def begin_calibration(self, now):
        require(self.last_state is not None, "fresh, idle snapshot required")
        state = self._snapshot(now, self.last_state.e)
        return self._request_send(now, "CALBEGIN", state.e)

    def _finish_calibration(self, now):
        if self._calibration is None:
            return
        q, sequence, epoch, raw, _ = self._calibration
        state = self.last_state
        if not newer(state.n, sequence) or not 0 <= now - state.now < .350:
            return
        require(state.mode == "IDLE" and not (state.id or state.mask or state.op or state.job
                or state.pa or state.pb) and state.ta is None and state.e == epoch and state.raw == raw,
                "calibration reference changed")
        self._calibration = self._binding = self._persisted = None
        self.edge_raw.clear()
        self._marks.clear()
        self._exceeded_guard_directions = frozenset()
        self.reset_trials()
        self._emit("calibration_started", now, q, state, "CALBEGIN")

    def mark(self, kind, now, *, epoch):
        self._snapshot(now, epoch)
        choice(kind, profiles.MARKS[:4] if self.v5 else profiles.MARKS)
        self._persisted = None
        return self._request_send(now, "MARK", epoch, kind)

    @property
    def observed_guards(self):
        """Directional guard floors for this boot, including bound configurations."""
        return self._observed_guards

    @property
    def observed_guard_directions(self):
        """Directions backed by a successful JOG or an accepted configuration."""
        return frozenset(self._observed_guard_directions)

    @property
    def exceeded_guard_directions(self):
        """Directions requiring larger saved guards before drawing."""
        return self._exceeded_guard_directions

    def guards_for_new(self, previous_profile=None):
        """Combine observed guards with a caller-selected same-assembly archive."""
        if previous_profile is None:
            return self.observed_guards
        previous = profiles.validate(previous_profile)
        require(self.v5 or previous["uid"] == self.uid, "profile UID mismatch")
        return tuple(map(max, zip(self.observed_guards, previous["guards"])))

    def configure(self, how, profile, anchor_raw, now, *, epoch):
        state = self._snapshot(now, epoch)
        choice(how, ("NEW", "REUSE", "CENTER") if self.v5 else ("NEW", "REUSE", "PAPER", "EDIT"))
        profile = profiles.validate(profile)
        require(self.v5 == profiles.corner(profile), "Incompatible origin model")
        require(self.v5 or profile["uid"] == self.uid, "profile UID mismatch")
        anchor = tuple(anchor_raw)
        require(how != "REUSE" or anchor == state.raw, "witness snapshot changed")
        if how == "CENTER":
            require(self.supports_center and state.mode == "IDLE" and not self._marks,
                    "CENTER requires matching firmware and an idle unbound board")
            require(anchor == profiles.centre_anchor(state.raw, profile), "centre snapshot changed")
        if self._verify_axes:
            raise ValueError("VERIFY_" + sorted(self._verify_axes)[0])
        require(tuple(profile["guards"]) == self.guards_for_new(profile),
                "jog reserves increased; profile guards below measured reserves")
        if how == "NEW":
            required = profiles.MARKS[:4] if self.v5 else profiles.MARKS
            require(set(self._marks) == set(required), "Missing MARK acknowledgements")
            expected_anchor, bounds = profiles.bounds_from_marks(self._marks)
            require(anchor == expected_anchor and tuple(profile["bounds"]) == bounds
                    and profile["zero"] == [0, 0], "profile differs from captured MARKs")
        if how in ("PAPER", "EDIT"):
            require(self._binding is not None, "active reference required")
            previous, old_anchor = self._binding
            bounds, zero = profiles.edited_geometry(previous, old_anchor, self._marks)
            require(anchor == old_anchor and profile["revision"] != previous["revision"]
                    and all(profile[key] == previous[key]
                            for key in ("uid", "assembly", "tool", "frame"))
                    and tuple(profile["bounds"]) == bounds and tuple(profile["zero"]) == zero,
                    "profile differs from captured MARKs or active reference")
            increased = profile["guards"] != previous["guards"]
            require(self._marks or increased, "EDIT requires a MARK or increased guards")
            if how == "PAPER":
                require(set(self._marks) == {"ZERO"} and not increased, "PAPER changes only ZERO")
        payload = profiles.wire_payload(profile, anchor)
        point = profiles.measured(profiles.machine_counts(state.raw, anchor), profile)
        bounds = profile["bounds"]
        require(all(bounds[i*2] <= point[i] <= bounds[i*2+1] for i in range(2)),
                "current position outside taught bounds")
        self._binding = self._persisted = None
        self._cfg = (profile, anchor, payload, state.n, now + 2)
        return self._request_send(now, "CFG", epoch, how, *payload)

    def confirm_profile(self, path, now):
        """Authorize the matched CFG after its corresponding STATE and disk readback."""
        require(self._binding is not None and self._fresh(now, ("READY",))
                and self.pending is None and self._cfg is None and not self.motion_pending
                and self.observed_guards == tuple(self._binding[0]["guards"]) and not self._marks,
                "configuration has no fresh READY evidence")
        profile, _ = self._binding
        try:
            target = profiles.select_profile_path(path)
            saved, digest = profiles.load_with_digest(target)
            require(saved == profile and self.last_state.id == profile["revision"],
                    "persisted profile differs from active configuration")
        except (OSError, ValueError):
            self.revoke(now, "CONFIG")
            raise
        self._persisted = (target, digest)
        self._exceeded_guard_directions = frozenset()

    def ready(self, now):
        return bool(self._persisted and self._binding and not self._marks and not self.motion_pending
                    and not self.pending and self._fresh(now, ("READY",))
                    and self.last_state.id == self._binding[0]["revision"]
                    and self._inside(self.last_state.raw))

    def _inside(self, raw):
        profile, anchor = self._binding
        point = profiles.measured(profiles.machine_counts(raw, anchor), profile)
        return all(lo <= v <= hi for v, (lo, hi) in zip(point, profiles.inner_bounds(profile)))

    def _check_disk(self, now):
        path, expected = self._persisted
        try:
            profile, digest = profiles.load_with_digest(path)
            require(digest == expected and profile == self._binding[0], "profile changed")
        except (OSError, ValueError):
            self.revoke(now, "CONFIG")
            raise

    def run(self, segments, now):
        require(not self.exceeded_guard_directions,
                "measured jog reserves increased; teach and save a new configuration")
        require(self.ready(now), "persisted READY configuration required")
        segments = tuple(segments)
        require(1 <= len(segments) <= 120 and segments[-1].endpoint)
        profile, anchor = self._binding
        calibration = profiles.calibration(profile)
        start = profiles.shaft_angles(profiles.measured(profiles.machine_counts(self.last_state.raw, anchor), profile), profile["zero"])
        check_angles(start, calibration)
        encoded = []
        for segment in segments:
            check_angles(segment.angles, calibration)
            require(type(segment.duration_ms) is int and 5 <= segment.duration_ms <= 10000
                    and type(segment.endpoint) is bool)
            angles = profiles.encoded_target(segment.angles, profile)
            encoded.append((*angles, segment.duration_ms, int(segment.endpoint)))
        duration = sum(row[2] for row in encoded)
        require(duration <= (300000 if self.v5 else 120000))
        self._check_disk(now)
        state = self.last_state
        self._upload = (self._q + 1, state.e, state.raw, state.id, tuple(encoded),
                        duration / 1000 + 2 * sum(row[3] for row in encoded) + 2)
        return self._request_send(now, "CLEAR", state.e, state.id, len(encoded))

    def _advance_upload(self, index, now):
        job, epoch, raw, id_, rows, _ = self._upload
        if self.v5 and any(abs(v)>j for v,j in zip(profiles.machine_counts(self.last_state.raw,raw),profiles.JITTER)):
            self._upload = None
            self._emit("error", now, op="ADD", reason="STALE")
            return
        if not self.v5:
            self._check_disk(now)
        require(self._fresh(now, ("READY",)) and self.last_state.id == id_
                and (self.v5 or (self.last_state.e == epoch and self.last_state.raw == raw)), "upload snapshot changed")
        if index == len(rows):
            self._lease_until = now + 1
            self._last_ping_n = self.last_state.n
            self._ping_at = now
            self._request_send(now, "RUN", job, len(rows), epoch, id_)
        else:
            self._request_send(now, "ADD", job, index, *rows[index])

    def _same_generation(self, boot, gen, *, stop_evidence=False):
        require(boot == self.boot, "wrong boot")
        if self.generation is None:
            return False
        if self._phase == "stop":
            expected = self.generation + 1
            require(gen <= (expected if stop_evidence else self.generation), "future generation")
            return stop_evidence and gen == expected
        require(gen <= self.generation, "future generation")
        return gen == self.generation

    def _state(self, f, now):
        state = parse_state(f, now)
        require(state.b == self.boot, "wrong boot")
        if self._phase == "initial":
            self.generation = state.g
            self.last_state = state
            self._stopped_fault = state.fault
            self._reset_required = state.fault not in (None, "NO_FEEDBACK")
            self._begin_stop(now, "INITIAL")
            return
        if not self._same_generation(state.b, state.g, stop_evidence=True):
            return
        if self._phase == "stop":
            if state.mode in ("IDLE", "FAULT"):
                previous = self._stop_state
                if previous is None or newer(state.n, previous.n):
                    self._stop_state = state
                self._finish_stop(now)
            return
        advances = self.last_state is None or newer(state.n, self.last_state.n)
        if not advances and ((self.last_state.n - state.n) & UINT) >= STATE_WINDOW:
            return
        if state.n in self._samples:
            return
        if advances:
            self._samples = {
                n: sample for n, sample in self._samples.items()
                if ((state.n - n) & UINT) < STATE_WINDOW
            }
        self._samples[state.n] = state
        self._emit("state", now, data=state)
        if advances:
            previous = self.last_state
            self.last_state = state
            if self._jog_epoch is not None and (state.e == self._jog_epoch or newer(state.e, self._jog_epoch)):
                self._jog_epoch = None
            if self.pending is None:
                self._finish_cfg(now)
            if state.mode == "FAULT":
                if state.fault != self._stopped_fault:
                    self._fault(state.op, state.fault, now)
                elif (previous.mode != "FAULT" or previous.e != state.e or
                      previous.raw != state.raw or now - previous.now >= .350):
                    self._quiet_since = state
            self._finish_clear(now)
            self._finish_calibration(now)
        self._finish_done()

    def _finish_stop(self, now):
        state = self._stop_state
        if not self._stop_ack or state is None or state.mode != self._stop_ack:
            return
        self.generation = state.g
        self.last_state = state
        self._samples[state.n] = state
        self._q = self._h = 0
        self._ping_at = now
        # STOP confirms that outputs are off. Only a matched UNFAULT may clear
        # a previously reported fault; an unexpected IDLE cannot release it.
        self._stopped_fault = state.fault or self._stopped_fault
        if state.fault not in (None, "NO_FEEDBACK"):
            self._reset_required = True
        self._quiet_since = state if state.fault else None
        self._phase = "online"
        self._emit("stopped", now, data=state, reason=self._stop_reason)
        self._emit("state", now, data=state)

    def _fault(self, q, reason, now):
        if reason == self._stopped_fault:
            return
        if reason == "NO_FEEDBACK" and self.pending and self.pending.op == "JOG":
            self._verify_axes.add(self.pending.args[1])
        self._stopped_fault = reason
        if reason != "NO_FEEDBACK":
            self._reset_required = True
        self._emit("fault", now, q, reason=reason)
        self.revoke(now, reason)

    def _finish_clear(self, now):
        if not self._clearing or self.pending:
            return
        q, n, _ = self._clearing
        state = self.last_state
        if (newer(state.n, n) and 0 <= now - state.now < .350 and state.mode == "IDLE" and state.id is None
                and not (state.mask or state.job or state.op) and state.ta is None):
            self._clearing = self._stopped_fault = self._quiet_since = None
            self._emit("fault_cleared", now, q, state, "UNFAULT")

    def _finish_cfg(self, now):
        if self._cfg is None:
            return
        profile, anchor, payload, n, _ = self._cfg
        state = self.last_state
        if state.mode == "READY" and state.id == profile["revision"] and newer(state.n, n):
            self._binding = (profile, anchor)
            for i, (kind, edge) in enumerate(zip(profiles.MARKS[:4], profile["bounds"])):
                self.edge_raw[kind] = (((anchor[0] + edge) & UINT, anchor[1]) if i < 2
                                       else (anchor[0], (anchor[1] + edge) & UINT))
            self._observed_guards = self.guards_for_new(profile)
            self._observed_guard_directions.update(profiles.GUARD_DIRECTIONS)
            self._marks.clear()
            self._cfg = None

    def _finish_done(self, *, expired=False):
        if self._done is None:
            return
        q, job, n, t, received, _ = self._done
        sample = self._samples.get(n)
        if sample is not None and (
            (sample.job, sample.op, sample.t) != (job, q, t)
            or sample.pa or sample.pb or sample.ta is None
        ):
            sample = None
        if sample is not None or expired:
            self._emit("done", received, q, Done(job, n, t, sample), "RUN")
            self._done = self._active = self._lease_until = None

    def _frame(self, f, now):
        if f[0] == "HELLO":
            require(len(f) == 6 and f[1:3] == ["5", "120"] and f[3] in ("KEATS2", "KEATS2V5MIN", "KEATS2V5CENTER"), "VERSION")
            uid, boot = (hexadecimal(v, 32) for v in f[4:])
            require(int(uid, 16) and int(boot, 16))
            if self.boot is None:
                self.v5 = f[3] != "KEATS2"
                self.supports_center = f[3] == "KEATS2V5CENTER"
                if self.v5:
                    self._observed_guards = (0,)*4
                self.uid, self.boot = uid, boot
                self._phase = "initial"
                self._deadline = now + 2
                self._emit("hello", now, data=uid)
            else:
                require((uid, boot) == (self.uid, self.boot), "wrong identity")
            return
        if self.boot is None:
            return
        if f[0] == "DIAG":
            self._diagnostic(f, now)
            return
        if f[0] == "STATE":
            self._state(f, now)
            return
        if f[:2] == ["OK", "STOP"]:
            require(len(f) in (5, 13))
            gen = number(f[3])
            mode = choice(f[4], ("IDLE", "FAULT"))
            if self._same_generation(f[2], gen, stop_evidence=True) and self._phase == "stop":
                # The STOP reply describes all four board bounds, including absent sides.
                edges = {}
                if len(f) == 13:
                    bounds = [None if v == "-" else number(v) for v in f[5::2]]
                    floors = tuple(number(v, 1, 0x7fffffff) for v in f[6::2])
                    self._observed_guards = tuple(map(max, self.observed_guards, floors))
                    for i, (name, v) in enumerate(zip(profiles.MARKS, bounds)):
                        if v is not None:
                            edges[name] = (v, 0) if i < 2 else (0, v)
                self.edge_raw.clear()
                self.edge_raw.update(edges)
                self._stop_ack = mode
                self._finish_stop(now)
            return
        if f[0] == "FAULT":
            require(len(f) == 5)
            gen, q = map(number, f[2:4])
            reason = choice(f[4], FAULTS)
            if self._same_generation(f[1], gen):
                self._fault(q, reason, now)
            return
        if f[0] == "DONE":
            require(len(f) == 7)
            gen = number(f[2])
            q, job = (number(v, 1) for v in f[3:5])
            n, t = map(number, f[5:])
            if not self._same_generation(f[1], gen):
                return
            require(self._active and (q, job) == self._active[:2], "wrong DONE request")
            if self._done is None:
                self._done = (q, job, n, t, now, now + .350)
                self._finish_done()
            else:
                require(self._done[:4] == (q, job, n, t), "conflicting DONE")
            return
        if f[:2] == ["ERR", "LINE"]:
            require(len(f) == 3 and f[2] in ("ARG", "BUSY"))
            self.revoke(now, f[2])
            return
        error = f[0] == "ERR"
        if error:
            require(len(f) == 6)
            _, boot, gen, q, op, reason = f
            choice(reason, ERRORS)
            q = number(q)
        else:
            require(f[0] == "OK" and len(f) >= 5)
            _, op, boot, gen, q, *args = f
            q = number(q, 1)
        choice(op, OPS)
        if not error:
            data = self._parse_ack(op, args)
        if not self._same_generation(boot, number(gen)):
            return
        frame = tuple(f)
        if frame == self._last_reply:
            return
        if self.v5 and error and reason in ("LIMIT", "HEARTBEAT", "TRACKING") and self._active and q == self._active[0] and op == "RUN":
            self._active = self._lease_until = None
            self._emit("error", now, q, op=op, reason=reason)
            self._begin_stop(now, reason)
            return
        request = self.pending
        require(request is not None and (q, op) == (request.q, request.op), "wrong ACK request")
        self._last_reply = frame
        if error:
            self._request = None
            self._emit("error", now, q, op=op, reason=reason)
            if self.v5 and reason in ("LIMIT", "STALE"):
                self._upload = self._lease_until = self._cfg = None
                return
            if reason == "STALE" and op == "CFG" and request.args[1] == "REUSE":
                self._cfg = None
                return
            if op == "UNFAULT":
                self._clearing = None
                if reason == "RESET_REQUIRED":
                    self._reset_required = True
                elif reason == "STALE":
                    self._quiet_since = self.last_state
                else:
                    self.revoke(now, reason)
                return
            if op == "CFG" and reason in ("VERIFY_A", "VERIFY_B"):
                self._verify_axes.add(reason[-1])
            if op in ("CLEAR", "ADD", "RUN", "CFG") or reason in ("HEARTBEAT", "FAULT", "SESSION", "SEQ"):
                self.revoke(now, reason)
            return
        self._accept(request, args, data, now)

    def _diagnostic(self, f, now):
        # Optional measurement from the original probe, including its coast after STOP.
        # Missing, unrelated or invalid measurements never change control state.
        if len(f) not in (9, 13) or f[1] != self.boot:
            return
        try:
            gen, q = number(f[2]), number(f[3], 1)
            if self._probes.get((gen, q)) != f[4]:
                return
            extra = ()
            if len(f) == 13:
                extra = (choice(f[9], ("COAST", "REVERSE", "NO_FEEDBACK")),
                         choice(f[10], ("STEP", "TIMER", "FAULT")),
                         number(f[11], -2**31, 2**31-1), number(f[12], -2**31, 2**31-1))
            data = Diagnostic(f[4], number(f[5], -1), number(f[6]),
                              number(f[7], -2**31, 2**31 - 1), number(f[8], -2**31, 2**31 - 1), *extra)
        except ValueError:
            return
        self._events.append(Event("diagnostic", now, self.boot, gen, q, data, "JOG"))
        del self._probes[gen, q]

    def _parse_ack(self, op, args):
        size = {"JOG": 9, "MARK": 5, "CFG": 20, "CLEAR": 2, "ADD": 2, "RUN": 1, "UNFAULT": 0, "CALBEGIN": 4}
        require(len(args) == size[op])
        if op == "CALBEGIN":
            return tuple(map(number, args))
        if op == "JOG":
            e, ra, rb = map(number, args[:3])
            counts = tuple(number(v, -2**31, 2**31 - 1) for v in args[3:7])
            return JogDone(e, ra, rb, *counts, number(args[7]), choice(args[8], ("STEP", "TIMER")))
        if op == "MARK":
            kind = choice(args[0], profiles.MARKS)
            mask = number(args[4], 0, 31)
            require(mask & (1 << profiles.MARKS.index(kind)))
            return Mark(kind, *map(number, args[1:4]), mask)
        if op == "CFG":
            hexadecimal(args[0], 16)
            number(args[1])
            number(args[2])
            require(args[3:6] == ["PEN", "1", "1"])
            for scale in args[6:8]:
                number(scale, 1, 10000000)
            require((args[8] == "-") == (args[9] == "-"))
            for field in args[8:10]:
                optional(lambda v: number(v, -2**31, 2**31 - 1), field)
            for field in args[10:16]:
                number(field, -2**31, 2**31 - 1)
            for guard in args[16:]:
                number(guard, 0 if self.v5 else 1)
        elif op != "UNFAULT":
            number(args[0], 1)
            if op == "CLEAR":
                number(args[1], 1, 120)
            if op == "ADD":
                number(args[1], 0, 119)
        return None

    def _invalidate_undersized_guards(self):
        if self._binding is None:
            return False
        profile, _ = self._binding
        exceeded = {direction for direction, observed, installed in
                    zip(profiles.GUARD_DIRECTIONS, self.observed_guards, profile["guards"])
                    if observed > installed}
        if not exceeded:
            return False
        self._exceeded_guard_directions = self.exceeded_guard_directions.union(exceeded)
        self._persisted = self._cfg = None
        self._upload = self._active = self._done = None
        return True

    def _accept(self, request, args, data, now):
        q, op = request.q, request.op
        self._request = None
        if op == "JOG":
            _, axis, direction, _, _, step = request.args[:6]
            if self.v5:
                self._jog_epoch = data.e if newer(data.e, self.last_state.e) else None
                self._emit("jog_done", now, q, data, op)
                return
            require(1 <= data.trip <= data.off <= data.peak and data.final <= data.peak
                    and (data.trip >= step) == (data.why == "STEP"), "invalid JOG feedback")
            extra = data.peak - min(step, data.trip)
            if axis == "A":
                require(extra <= A_COAST_LIMIT, "board accepted excess A coast")
            if axis == "B" and step == 20:
                require(extra <= B_LONG_COAST_LIMIT, "board accepted excess B20 coast")
            require(data.final > 0, "unstable JOG")
            previous = self._observed_guards
            self._observed_guards = profiles.guards_with_jog(
                self.observed_guards, axis, direction, min(step, data.trip), data.peak)
            self._observed_guard_directions.add((axis, direction))
            self._verify_axes.discard(axis)
            guard_exceeded = self._invalidate_undersized_guards()
            e = data.e
            if self.last_state.e != e and newer(e, self.last_state.e):
                self._jog_epoch = e
            start = request.raw
            end = data.rA, data.rB
            i = "AB".index(axis)
            delta = profiles.machine_counts(end,start)
            path = self.traversed
            self.traversed = None
            aligned = delta[1-i] == 0 and delta[i]*direction == data.final
            if aligned and data.why == "STEP" and not guard_exceeded:
                lo, hi = (start,end) if direction > 0 else (end,start)
                if path and path[:3] == (axis,request.args[0],start):
                    if profiles.machine_counts(lo,path[3])[i] >= 0:
                        lo = path[3]
                    if profiles.machine_counts(hi,path[4])[i] <= 0:
                        hi = path[4]
                self.traversed = axis,data.e,end,lo,hi
            stable = aligned and data.why == "STEP" and self._observed_guards == previous and not guard_exceeded
            key = axis, direction, step
            if not stable:
                self.jog_passes.pop((axis, direction, 10 if axis == "A" else 20), None)
            elif step == (10 if axis == "A" else 20):
                self.jog_passes[key] = min(2, self.jog_passes.get(key, 0) + 1)
            if self.segment and stable:
                self.segment = (*self.segment[:2],data.e,q)
            else:
                self.segment = None
            reason = None if aligned else "POSITION_MISMATCH"
            if self._observed_guards != previous:
                reason = "GUARD_LEARNED"
            self._emit("jog_done", now, q, data, op, "GUARD_EXCEEDED" if guard_exceeded else reason)
        elif op == "CALBEGIN":
            epoch, ra, rb, sequence = data
            require((epoch,) == request.args and (ra, rb) == request.raw and
                    (sequence == request.sample_n or newer(sequence, request.sample_n)),
                    "CALBEGIN snapshot mismatch")
            self._calibration = (q, sequence, epoch, request.raw, now + 2)
            self._finish_calibration(now)
        elif op == "MARK":
            require((data.e, data.k) == request.args and data.raw == request.raw,
                    "MARK differs from requested snapshot")
            self._marks[data.k] = data.raw
            if data.k != "ZERO":
                self.edge_raw[data.k] = data.raw
            self._emit("mark", now, q, data, op)
        elif op == "UNFAULT":
            self._finish_clear(now)
        elif op == "CFG":
            payload = self._cfg[2]
            require(args == list(map(str, payload)), "CFG readback mismatch")
            self._emit("cfg", now, q, payload, op)
            self._finish_cfg(now)
        elif op == "CLEAR":
            require(args == [str(q), str(len(self._upload[4]))])
            self._advance_upload(0, now)
        elif op == "ADD":
            require(args == list(map(str, request.args[:2])))
            self._advance_upload(request.args[1] + 1, now)
        else:
            job = self._upload[0]
            require(args == [str(job)])
            self._active = (q, job, now + self._upload[-1])
            self._upload = None
            self._emit("run_accepted", now, q, job, op)

    def _expired(self, now):
        if self._phase in ("hello", "initial", "stop") and now >= self._deadline:
            if self._phase == "initial":
                self.revoke(now, "HANDSHAKE_TIMEOUT")
            else:
                self._terminate(now, "LINK_WARNING")
        elif self._phase == "online":
            if now - self.last_state.now >= 2:
                self.revoke(now, "STATE_TIMEOUT")
            elif self._lease_until is not None and not self._done and now >= self._lease_until:
                self.revoke(now, "HEARTBEAT")
            elif ((self.pending and now >= self.pending.deadline)
                  or (self._cfg and now >= self._cfg[-1])
                  or (self._calibration and now >= self._calibration[-1])
                  or (self._clearing and now >= self._clearing[-1])
                  or (self._active and not self._done and now >= self._active[-1])):
                self.revoke(now, "ACK_TIMEOUT")
            elif self._done and now >= self._done[-1]:
                self._finish_done(expired=True)

    def _renew_run(self, now):
        if not self._active or self._done or now < self._ping_at:
            return
        state = self.last_state
        if (state.mode != "RUN" or (state.op, state.job) != self._active[:2]
                or state.id != self._binding[0]["revision"] or not 0 <= now - state.now < .300
                or not newer(state.n, self._last_ping_n)):
            return
        if self._h == UINT:
            self.revoke(now, "HEARTBEAT")
            return
        self._h += 1
        self._write("PING", self.boot, self.generation, self._h, state.n)
        self._last_ping_n = state.n
        self._ping_at = now + .2
        self._lease_until = now + 1

    def poll(self, now, on_position=None):
        """Read bounded input, advance deadlines, and return ordered events."""
        if not self.link_terminated:
            self._expired(now)
        if not self.link_terminated:
            try:
                if self._phase == "hello" and now >= self._hello_at:
                    self._hello_at = now + .5
                    self._write("HELLO")
                count = min(8192, self.port.in_waiting)
                if count:
                    self._feed(self.port.read(count), now)
                self._renew_run(now)
            except OSError:
                self.revoke(now, "SERIAL_IO")
        events, self._events = tuple(self._events), []
        if on_position is not None:
            for event in events:
                if event.kind == "state":
                    on_position(event.data)
        return events

    def _feed(self, chunk, now):
        for byte in chunk:
            if self.link_terminated:
                break
            if byte != 10:
                if not self._discard:
                    self._rx.append(byte)
                    if len(self._rx) > 256:
                        self._discard = True
                continue
            pending = self.pending
            try:
                if not self._discard:
                    line = bytes(self._rx).removesuffix(b"\r")
                    require(re.fullmatch(rb"[!-~]{1,255}", line))
                    fields = line.decode("ascii").split(",")
                    require(fields[0] == "DIAG" or all(fields))
                    self._frame(fields, now)
                    self._bad_frames = 0
                elif self.boot is not None:
                    raise ValueError(INVALID_FRAME if self.v5 else "LINE")
            except ValueError as exc:
                # Never ignore a failed readback after _accept consumed a request.
                if self.v5 and str(exc) == INVALID_FRAME and self.pending is pending:
                    self._bad_frames += 1
                    if self._bad_frames < 5:
                        continue
                self.revoke(now, str(exc))
            finally:
                self._rx.clear()
                self._discard = False
