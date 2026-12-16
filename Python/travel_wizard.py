"""KEATS2 bounded jogs, board-captured limits and profile activation."""
from datetime import datetime, timezone
from secrets import token_hex

import travel_profile as profiles
from protocol import V5_JOG_PWM, INWARD_PULSE, center_jog_pulse

LINK_WARNING = "LINK_WARNING"
MARK_LABELS = dict(AMIN="Mark A min", AMAX="Mark A max", BMIN="Mark B min",
                   BMAX="Mark B max", ZERO="Paper zero")


def error_text(error):
    """Keep platform-localized I/O messages readable on the English console."""
    message = str(error)
    if isinstance(error, OSError) and not message.isascii():
        code = getattr(error, "winerror", None) or error.errno
        return f"I/O operation failed (code {code})" if code is not None else "I/O operation failed"
    return message


class TravelWizard:
    def __init__(self, session, path=None):
        self.session = session
        self.explicit_path = path
        self.profile = self.anchor = self.original = self.digest = None
        self.path = None
        self.bundled = None
        self.message = ""
        self.connected = False
        self.marks = {}
        # Current-boot safety bounds survive STOP, but never count as new MARK evidence.
        self.edge_raw = session.edge_raw
        self.envelope = None
        self.candidate = None
        self.ack = False
        self.editing = False
        self.recalibrating = False
        self.guard_recovery = None
        self.jog_epoch = None
        self.assembly = "plotter"
        try:
            self.path = profiles.select_profile_path(path)
            if self.path.exists():
                self.original, self.digest = profiles.load_with_digest(self.path)
                self.assembly = self.original["assembly"]
            elif path is None:
                self.bundled = profiles.bundled_profile()
        except (OSError, ValueError) as error:
            self.path = None
            self.message = f"Profile unavailable. Choose a new profile path · {error_text(error)}"

    def clear(self):
        self.connected = False
        self.profile = self.anchor = self.candidate = None
        self.marks.clear()
        self.editing = False
        self.recalibrating = False
        self.jog_epoch = None

    def fresh(self, now):
        state = self.session.last_state
        return bool(self.connected and not self.session.link_terminated
                    and self.candidate is None and not self.session.pending
                    and not self.session.motion_pending and state
                    and state.mode in ("IDLE", "READY") and not (state.pa or state.pb)
                    and (self.jog_epoch is None or (state.e - self.jog_epoch) % 2**32 < 2**31)
                    and 0 <= now - state.now < .350)

    def limits(self):
        """Outer and guarded limits relative to the current raw encoder position."""
        raw = self.session.last_state.raw
        bounds = [float("-inf"), float("inf")] * 2
        guards = self.session.observed_guards
        if self.envelope:
            doc, anchor = self.envelope
            point = profiles.machine_counts(raw, anchor)
            bounds = [edge - point[i // 2] for i, edge in enumerate(doc["bounds"])]
            guards = tuple(map(max, zip(guards, doc["guards"])))
        for i, kind in enumerate(profiles.MARKS[:4]):
            if kind in self.edge_raw:
                delta = profiles.machine_counts(self.edge_raw[kind], raw)[i // 2]
                bounds[i] = min(bounds[i], delta) if i % 2 else max(bounds[i], delta)
        if self.session.v5:
            for i, distance in enumerate(bounds):
                if 0 < distance * (1 if i%2 == 0 else -1) <= profiles.JITTER[i//2]:
                    bounds[i] = 0
        return bounds, profiles.inner_bounds({"bounds": bounds, "guards": guards})

    def outside(self):
        _, inner = self.limits()
        return tuple(("AB"[i], 1 if lo > 0 else -1)
                     for i, (lo, hi) in enumerate(inner) if not lo <= 0 <= hi)

    def can_jog(self, axis, direction, now, *, preset=2):
        if (axis, direction) not in profiles.GUARD_DIRECTIONS or not self.fresh(now):
            return False
        outer, inner = self.limits()
        if any(lo >= hi for lo, hi in inner) or (not self.session.v5 and any(
                not lo <= 0 <= hi for lo, hi in zip(outer[::2], outer[1::2]))):
            return False
        lo, hi = inner["AB".index(axis)]
        pulse = INWARD_PULSE[axis] if self.outside() else center_jog_pulse(axis, direction, preset)
        if not self.session.jog_room(axis,direction,pulse[2])[0]:
            return False
        if any(not low <= 0 <= high for low, high in inner):
            step = INWARD_PULSE[axis][2]
            return (lo > 0 and direction == 1 and step <= hi
                    or hi < 0 and direction == -1 and -step >= lo)
        _, _, step = center_jog_pulse(axis, direction, preset)
        return lo <= direction * step <= hi

    def jog(self, axis, direction, now, *, preset=2):
        if self.can_jog(axis, direction, now, preset=preset):
            pulse = INWARD_PULSE[axis] if self.outside() else center_jog_pulse(axis, direction, preset)
            start = self.session.last_state
            if self.session.v5:
                pulse = (V5_JOG_PWM[axis][0], *pulse[1:])
            return self.session.jog(axis, direction, *pulse, now, epoch=start.e)

    def can_mark(self, kind, now):
        if kind not in MARK_LABELS or self.path is None or not self.fresh(now):
            return False
        outer, inner = self.limits()
        if (any(not lo <= 0 <= hi for lo, hi in zip(outer[::2], outer[1::2]))
                or any(lo >= hi for lo, hi in inner) and not self.teaching):
            return False
        if self.teaching:
            allowed = kind in self.steps if self.session.v5 else kind == self.next_mark
            return allowed and not self.missing_guard_directions()
        return bool(self.profile and self.editing and kind == "ZERO"
                    and not self.outside())

    @property
    def teaching(self):
        return self.recalibrating

    @property
    def steps(self):
        return profiles.MARKS[:4] if self.session.v5 else profiles.MARKS

    @property
    def next_mark(self):
        return next((kind for kind in self.steps if kind not in self.marks), None)

    def cancel(self, now):
        if self.candidate is None and (self.teaching or self.editing):
            self.session.stop(now)
            self.clear()
            self.message = "Calibration cancelled · Waiting for STOP"

    def can_recalibrate(self, now):
        return (self.fresh(now) and self.path is not None
                and (self.session.v5 or self.original is None or self.original["uid"] == self.session.uid)
                and not (self.recalibrating or self.editing))

    def begin_recalibration(self, now):
        if self.can_recalibrate(now):
            q = self.session.begin_calibration(now)
            self.message = "Waiting for the board to reopen calibration."
            return q

    def missing_guard_directions(self):
        if self.guard_recovery is None:
            return ()
        return tuple(direction for direction in self.guard_recovery
                     if direction not in self.session.observed_guard_directions)

    def guard_recovery_message(self):
        missing = self.missing_guard_directions()
        if missing:
            labels = ", ".join(axis + ("+" if direction > 0 else "−") for axis, direction in missing)
            return (f"Board rejected profile. Missing coast measurements: {labels}. Check clearance in both directions. "
                    "Jog once in each missing direction under supervision, then record and save all five marks.")
        if self.guard_recovery:
            return "Margins verified. Record and save all five marks."
        return "Board rejected the profile without a direction. Check clearance and coast margins, then record all five marks again."

    def mark(self, kind, now):
        if self.can_mark(kind, now):
            if self.profile and not self.teaching:
                self.editing = True  # Hold drawing until the edited reference is persisted.
            return self.session.mark(kind, now, epoch=self.session.last_state.e)

    def can_reuse(self, now):
        doc = self.original or self.bundled
        if self.session.v5 and (not self.session.supports_center or not profiles.measured_travel(self.original)):
            return False
        return (self.path is not None and self.fresh(now) and self.profile is None and doc is not None
                and not self.recalibrating and (self.session.v5 or doc["uid"] == self.session.uid)
                and (self.original is not None or not self.path.exists()))

    def reference_hint(self):
        if not self.session.supports_center:
            return "Old firmware. Upgrade to KEATS2V5CENTER before setting a reference."
        if not profiles.measured_travel(self.original):
            return "First use or unverified travel. Recalibrate assembly and save all four limits."
        return "Lift pen. Jog to A− mark and B centre (+Y), then Set Reference. Never push axes."

    def reuse(self, now, *, centre=False):
        if centre != self.session.supports_center or (self.session.v5 and not centre):
            return
        if self.can_reuse(now):
            doc = self.original or self.bundled
            guards = list(self.session.guards_for_new(doc))
            if guards != doc["guards"]:
                doc = self.revised(doc, guards=guards)
            raw = self.session.last_state.raw
            if self.session.v5 and profiles.load_with_digest(self.path) != (self.original, self.digest):
                raise ValueError("Saved profile changed. Reconnect.")
            self.configure("CENTER" if centre else "REUSE", doc,
                           profiles.centre_anchor(raw, doc) if centre else raw, now)

    def can_save(self, now):
        if not self.fresh(now) or self.path is None:
            return False
        if self.teaching:
            return self.marks.keys() == set(self.steps) and not self.missing_guard_directions()
        return bool(self.profile and (self.marks or self.session.exceeded_guard_directions)
                    and all(lo < hi for lo, hi in self.limits()[1]))

    @staticmethod
    def revised(doc, **changes):
        updated = dict(doc, protocol="KEATS2", revision=token_hex(8).upper(),
                       created_utc=datetime.now(timezone.utc).isoformat(), **changes)
        del updated["sha256"]
        return profiles.validate(updated, require_sha256=False)

    def save(self, now):
        if not self.can_save(now):
            return
        if not self.teaching:
            bounds, zero = profiles.edited_geometry(self.profile, self.anchor, self.marks)
            guards = list(self.session.guards_for_new(self.profile))
            how = ("PAPER" if self.marks.keys() == {"ZERO"} and guards == self.profile["guards"]
                   else "EDIT")
            doc = self.revised(self.profile, bounds=list(bounds), zero=list(zero), guards=guards)
            self.configure(how, doc, self.anchor, now)
        else:
            anchor, bounds = profiles.bounds_from_marks(self.marks)
            assembly = self.assembly.strip()
            previous = self.original if self.original and self.original["assembly"] == assembly else None
            guards = self.session.guards_for_new(previous_profile=previous)
            try:
                doc = profiles.build_profile(self.session.uid, assembly, "PEN", bounds, guards=guards,
                                             minimum_origin=self.session.v5,
                                             **({"witness": profiles.TAUGHT_WITNESS} if self.session.v5 else {}))
            except ValueError as error:
                reason = "Invalid travel limits" if self.session.v5 else "Marks and coast margins leave no usable workspace"
                raise ValueError(f"{reason}. Original profile retained · {error_text(error)}") from error
            self.configure("NEW", doc, anchor, now)

    def configure(self, how, doc, anchor, now):
        q = self.session.configure(how, doc, anchor, now, epoch=self.session.last_state.e)
        self.candidate = (how, doc, anchor, q)
        self.ack = False

    def guard_message(self):
        labels = ", ".join(axis + ("+" if direction > 0 else "−")
                           for axis, direction in profiles.GUARD_DIRECTIONS
                           if (axis, direction) in self.session.exceeded_guard_directions)
        if any(lo >= hi for lo, hi in self.limits()[1]):
            return f"{labels} coast margin leaves no usable workspace. Keep drives off."
        action = "Click Save & apply to update margins" if self.profile else self.reference_hint()
        return f"{labels} measured coast margin increased · {action}, then preview again"

    def clear_fault(self, now):
        if self.session.can_clear_fault(now):
            return self.session.clear_fault(now)

    def events(self, events, now):
        for event in events:
            if event.kind == "hello" and self.session.v5:
                self.path = self.explicit_path or profiles.v5_path()
                self.original = self.digest = None
                self.bundled = profiles.v5_default()
                try:
                    self.path = profiles.select_profile_path(self.path)
                    if self.path.exists():
                        self.original, self.digest = profiles.load_with_digest(self.path)
                        if not profiles.corner(self.original):
                            raise ValueError("Choose a minimum-origin V4 Final profile")
                    self.assembly = (self.original or self.bundled)["assembly"]
                except (OSError, ValueError) as error:
                    self.path = None
                    self.message = error_text(error)
            elif event.kind == "stopped":
                self.clear()
                self.envelope = None  # The STOP readback now supplies the board's current bounds.
                if event.data.mode == "FAULT":
                    self.guard_recovery = None
                    self.message = (f"STOP confirmed · {event.data.fault} · "
                                    + ("Check feedback and clearance. Once stationary, click Clear fault."
                                       if event.data.fault == "NO_FEEDBACK" else "Keep drives off. Isolate motor power and inspect."))
                    continue
                if self.guard_recovery is not None and event.reason == "CONFIG" and event.data.mode == "IDLE":
                    self.connected = True
                    self.recalibrating = True
                    self.message = self.guard_recovery_message()
                    continue
                self.recalibrating = False
                self.guard_recovery = None
                self.connected = event.reason in ("INITIAL", "OPERATOR", "VERIFY_A", "VERIFY_B")
                if event.reason in ("VERIFY_A", "VERIFY_B"):
                    self.message = f"STOP confirmed · Jog axis {event.reason[-1]} alone to verify feedback."
                    continue
                if self.connected and self.session.exceeded_guard_directions:
                    self.message = self.guard_message()
                    continue
                if self.connected:
                    doc = self.original or self.bundled
                    if self.session.v5:
                        if self.path:
                            self.message = self.reference_hint()
                        continue
                    self.message = ("Profile UID does not match the board" if doc and
                                    doc["uid"] != self.session.uid else
                                    "STOP confirmed" if event.reason == "OPERATOR" else
                                    self.reference_hint() if doc else
                                    "Click Recalibrate assembly to teach the workspace" if self.path else
                                    "Connected" if self.path else self.message)
                else:
                    self.message = f"STOP confirmed · {event.reason} · Disconnect and reconnect"
            elif event.kind == "calibration_started":
                self.profile = self.anchor = self.envelope = None
                self.marks.clear()
                self.recalibrating = True
                self.editing = False
                self.jog_epoch = None
                self.message = ("Set the four limits in any order. Set again to replace a reading."
                                if self.session.v5 else "Jog to the first limit, then confirm the mark.")
            elif event.kind == "fault_cleared":
                self.clear()
                self.guard_recovery = None
                self.connected = True
                self.message = "Fault cleared. Both drives are off. Check clearance, verify the affected axis with one jog, then align the witness marks."
            elif event.kind == "mark":
                self.marks[event.data.k] = event.data.raw
                self.message = "Recorded: " + ", ".join(MARK_LABELS[k] for k in self.marks)
                if self.editing and not self.teaching:
                    try:
                        self.save(now)
                    except ValueError as error:
                        self.message = error_text(error)
            elif event.kind == "cfg" and self.candidate and event.q == self.candidate[3]:
                self.ack = True
            elif event.kind == "jog_done":
                data = event.data
                self.jog_epoch = data.e
                self.message = f"{data.why} · peak {data.peak} counts · settled {data.final} counts"
                if data.why == "TIMER":
                    self.message += " · Time limit reached. Release and select 5 counts or fewer."
                if self.guard_recovery is not None:
                    self.message += " · " + self.guard_recovery_message()
                elif event.reason == "GUARD_EXCEEDED" or self.session.exceeded_guard_directions:
                    self.message = self.guard_message()
                if event.reason in ("GUARD_LEARNED", "GUARD_EXCEEDED"):
                    self.message += " · Coast recorded. Release and press again"
            elif event.kind in ("error", "fault"):
                if self.session.v5 and event.op == "RUN" and event.reason in ("HEARTBEAT", "TRACKING"):
                    self.clear()
                    self.message = "Run stopped · " + event.reason + " · Reference lost"
                    continue
                if self.session.v5 and event.kind == "error" and event.reason in ("LIMIT", "STALE"):
                    self.candidate = None
                    self.message = "Move stopped or outside limits" if event.reason == "LIMIT" else "Position changed. Try again."
                    continue
                if event.reason == "STALE" and (event.op == "CALBEGIN" or
                        (event.op == "CFG" and self.candidate and self.candidate[0] == "REUSE")):
                    self.candidate = None
                    self.message = "Wait for both axes to stop, then try again."
                    continue
                if (event.op == "CFG" and event.reason == "CONFIG" and self.candidate
                        and self.candidate[0] == "NEW"):
                    directions = tuple(direction for direction in profiles.GUARD_DIRECTIONS
                                       if direction not in self.session.observed_guard_directions)
                    self.guard_recovery = directions
                if self.guard_recovery is not None and event.reason == "CONFIG":
                    self.message = self.guard_recovery_message() + " Waiting for STOP confirmation."
                else:
                    hints = {"RESET_REQUIRED": "Repeated feedback loss on this axis. Isolate motor power and inspect.",
                             "VERIFY_A": "Jog A alone to verify feedback",
                             "VERIFY_B": "Jog B alone to verify feedback"}
                    self.message = hints.get(event.reason, event.reason or "Command expired. Try again.")
                if event.op not in ("JOG", "MARK") or event.reason in ("HEARTBEAT", "FAULT", "SESSION", "SEQ"):
                    self.clear()
        if self.candidate and self.ack:
            how, doc, anchor, _ = self.candidate
            state = self.session.last_state
            if state.mode == "READY" and state.id == doc["revision"] and 0 <= now - state.now < .350:
                try:
                    if how in ("CENTER", "REUSE") and self.original and profiles.load_with_digest(self.path) != (self.original, self.digest):
                        raise ValueError("Saved profile changed")
                    if how not in ("CENTER", "REUSE") or doc != self.original:
                        options = (dict(expected_revision=self.original["revision"],
                                        expected_sha256=self.original["sha256"],
                                        expected_raw_sha256=self.digest) if self.original else {})
                        profiles.save(doc, self.path, **options)
                    self.session.confirm_profile(self.path, now)
                    self.original, self.digest = profiles.load_with_digest(self.path)
                    self.profile, self.anchor = doc, anchor
                    self.envelope = doc, anchor
                    self.candidate = None
                    self.marks.clear()
                    self.editing = False
                    self.recalibrating = False
                    self.guard_recovery = None
                    self.message = ("Reference set · Drawing origin A− / B−" if self.session.v5 else f"Paper workspace active · {doc['tool']}")
                except (OSError, ValueError) as error:
                    self.session.revoke(now, "CONFIG")
                    self.clear()
                    self.message = f"Profile activation failed · {error_text(error)}"
        state = self.session.last_state
        if (self.profile and not self.candidate and state and not self.session.exceeded_guard_directions
                and not (self.recalibrating or self.editing) and state.mode in ("IDLE", "READY")
                and state.id != self.profile["revision"]):
            self.profile = self.anchor = None
            self.message = "Reference lost. " + self.reference_hint()
        if self.connected and state:
            try:
                self.outside()
            except ValueError as error:
                self.session.revoke(now, "CONFIG")
                self.clear()
                self.envelope = None
                self.message = f"Paper workspace disabled · {error_text(error)}"
