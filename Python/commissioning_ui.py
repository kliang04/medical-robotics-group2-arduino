"""Standalone, manually commissioned midspan evidence collection."""

from copy import deepcopy
from datetime import datetime, timezone
import secrets
import time
import tkinter as tk
from tkinter import ttk

import commissioning_profile as profile
from commissioning_protocol import CommissionSession


IDENTITY = ("machine_id", "assembly_id", "datum_a", "datum_b")
DIRECTIONS = (("A", -1), ("A", 1), ("B", -1), ("B", 1))
TELEMETRY = ("start", "trip", "off", "peak", "rebound", "end", "off_us")


class Commissioning:
    """UI-independent permission and evidence handling around CommissionSession."""

    def __init__(self, path=None):
        self.path = path
        self.protocol = None
        self.phase = "OFFLINE"
        self.verified = False
        self.document = None
        self.disk = None
        self.profile_ok = False
        self.prepared = {}
        self.requests = {}
        self.current = None
        self.next_n = 1
        self.pending = None
        self.sids = set()

    def reload(self):
        if self.protocol or self.document != self.disk:
            raise ValueError("Disconnect and save collected evidence before reloading.")
        self.profile_ok = False
        self.disk = profile.load(self.path)
        self.document = deepcopy(self.disk)
        self.profile_ok = True

    def save(self):
        if self.phase not in ("OFFLINE", "LOCKED", "READY") or self.pending:
            raise ValueError("Wait until the operation completes before saving.")
        if not self.profile_ok or self.document is None:
            raise ValueError("A valid evidence draft is required.")
        try:
            profile.validate(self.document)
        except ValueError:
            self.reject_evidence()
            if self.protocol is not None:
                self.protocol.stop(time.monotonic())
            raise
        try:
            if profile.load(self.path) != self.disk:
                raise ValueError("The draft on disk changed.")
            profile.save(self.document, self.path)
        except (ValueError, OSError):
            self.profile_ok = False
            self.reject_evidence()
            self.stop(time.monotonic())
            raise
        self.disk = deepcopy(self.document)

    def connect(self, port, now):
        if self.protocol is not None:
            raise ValueError("Disconnect the current port first.")
        self.protocol = CommissionSession(port, now)
        self.phase = "HELLO"
        self.protocol.hello(now)

    def revoke(self, phase):
        self.phase = phase
        self.prepared.clear()
        self.current = None
        self.pending = None

    def disconnect(self):
        protocol, self.protocol = self.protocol, None
        self.verified = False
        self.revoke("OFFLINE")
        self.requests.clear()
        if protocol:
            protocol.close()

    def stop(self, now):
        if self.protocol is None:
            return
        self.revoke("FAULT" if self.phase == "FAULT" else "STOPPING")
        self.protocol.stop(now)

    def open(self, identity, bounds, source, confirmed, now):
        if not self.profile_ok or self.phase != "LOCKED" or not self.verified:
            raise ValueError("Read a valid draft and confirm MC 1 and STOP.")
        if not confirmed or not source.strip():
            raise ValueError("Confirm the assembly, midspan, directions and measured window.")
        if not all(identity.get(key, "").strip() for key in IDENTITY):
            raise ValueError("Enter the machine, assembly and both mark identifiers.")
        if self.document and any(self.document[key] != identity[key] for key in IDENTITY):
            raise ValueError("Machine, assembly and marks must match the loaded draft.")
        sid = secrets.token_hex(4).upper()
        used = self.sids | {s["sid"] for s in (self.document or {}).get("sessions", [])}
        while sid in used:
            sid = secrets.token_hex(4).upper()
        self.sids.add(sid)
        self.protocol.open(sid, bounds, now)
        self.pending = dict(sid=sid, bounds=list(bounds), alignment=None, samples=[],
                            window_source=source, utc=datetime.now(timezone.utc).isoformat())
        if self.document is None:
            self.document = dict(schema=1, kind="midspan-evidence", status="draft",
                                 sessions=[], **identity)
        self.phase = "OPENING"

    def align(self, confirmed, now):
        if not self.ready or not confirmed:
            raise ValueError("Confirm both marks are aligned and both axes are still.")
        self.protocol.align(now)
        self.phase = "ALIGNING"

    @property
    def ready(self):
        return self.profile_ok and self.phase == "READY"

    def prepare(self, axis, direction, budget, source, confirmed):
        if not self.ready or not confirmed or not source.strip():
            raise ValueError("Confirm independent reserve evidence for this direction.")
        pwm, ms, step, reserve = budget
        max_ms, max_step, min_reserve = (35, 2, 3) if axis == "A" else (45, 6, 4)
        if ((axis, direction) not in DIRECTIONS
                or any(type(value) is not int for value in budget)
                or not (1 <= pwm <= 80 and 1 <= ms <= max_ms
                        and 1 <= step <= max_step and reserve >= min_reserve)):
            raise ValueError("The pulse budget must fit the board limits.")
        self.prepared[axis, direction] = (budget, source)

    def can_step(self, axis, direction):
        approved = self.prepared.get((axis, direction))
        if not self.ready or not approved or self.protocol.position is None:
            return False
        index = "AB".index(axis)
        limit = self.current["bounds"][2 * index + (direction == 1)]
        _, _, step, reserve = approved[0]
        return direction * (limit - self.protocol.position[index]) >= step + reserve

    def step(self, axis, direction, now):
        if not self.can_step(axis, direction):
            raise ValueError("Confirm a pulse budget and sufficient clearance in this direction.")
        budget, source = self.prepared[axis, direction]
        self.protocol.step(axis, direction, *budget, now)
        pwm, ms, step, reserve = budget
        n = self.next_n
        self.requests[self.current["sid"], n] = (
            self.current, dict(n=n, axis=axis, dir=direction, pwm=pwm, ms=ms,
                               step=step, reserve=reserve, reserve_source=source))
        self.next_n += 1
        self.phase = "BUSY"

    def poll(self, now):
        if self.protocol is None:
            return []
        try:
            events = self.protocol.poll(now)
        except OSError:
            try:
                self.disconnect()
            except OSError:
                pass
            raise
        reported = []
        for event in events:
            tag = event[0]
            if event == ("HELLO", "MC", "1"):
                self.verified = True
                self.phase = "MATCHED"
            elif event == ("OK", "STOP"):
                if self.phase != "FAULT":
                    self.phase = "FAULT" if self.protocol.mode == "FAULT" else "LOCKED"
            elif tag == "STATE" and self.phase == "OPENING":
                if event[1] == "IDLE" and self.protocol.sid == self.pending["sid"]:
                    self.current, self.pending = self.pending, None
                    self.document["sessions"].append(self.current)
                    self.next_n = 1
                    self.phase = "READY"
            elif tag == "ALIGNED" and self.phase == "ALIGNING":
                self.current["alignment"] = list(map(int, event[2:]))
                self.phase = "READY"
            elif tag == "SAMPLE":
                try:
                    self.record(event)
                except ValueError:
                    self.protocol.stop(now)
                    event = ("ERR", "SAMPLE", "INVALID_EVIDENCE")
            elif tag in ("ERR", "FAULT"):
                if (tag == "FAULT" or self.protocol.mode == "FAULT"
                        or event == ("ERR", "SAMPLE", "INVALID_EVIDENCE")):
                    self.reject_evidence()
                elif self.phase != "FAULT":
                    self.revoke("ERROR")
            reported.append(event)
        if self.current and self.protocol.sid != self.current["sid"]:
            self.revoke("FAULT" if self.protocol.mode == "FAULT" else "STOPPING")
        elif self.phase == "OPENING" and any(e[0] == "STATE" for e in events):
            self.revoke("FAULT" if self.protocol.mode == "FAULT" else "STOPPING")
        return reported

    def reject_evidence(self):
        self.requests.clear()
        self.revoke("FAULT")

    def record(self, event):
        try:
            self._record_sample(event)
        except ValueError:
            self.reject_evidence()
            raise

    def _record_sample(self, event):
        key = (event[1], int(event[2]))
        request = self.requests.get(key)
        if request is None:
            return
        session, sample = request
        if (event[3], int(event[4])) != (sample["axis"], sample["dir"]):
            return
        axis_index = 2 * "AB".index(sample["axis"])
        expected = (key[0], str(key[1]), sample["axis"], str(sample["dir"]), None,
                    session["bounds"][axis_index:axis_index + 2],
                    sample["step"], sample["reserve"])
        if not self.protocol._valid_sample(tuple(event), expected):
            raise ValueError("Sample violates the motion evidence constraints.")
        sample = sample.copy()
        sample.update(zip(TELEMETRY, (None if value == "?" else int(value)
                                     for value in event[6:13])))
        sample.update(trigger=event[5], status=event[13])
        candidate = dict(session, samples=[*session["samples"], sample])
        profile.validate(dict(self.document, sessions=[
            candidate if saved is session else saved for saved in self.document["sessions"]
        ]))
        del self.requests[key]
        session["samples"].append(sample)
        if session is self.current and self.phase == "BUSY" and event[13] == "STABLE":
            self.phase = "READY"


class Wizard:
    def __init__(self, root):
        self.root = root
        self.model = Commissioning()
        root.title("Midspan commissioning")
        self.status = tk.StringVar(value="Offline. Select an MC firmware port.")
        self.position = tk.StringVar()
        self.port = tk.StringVar()
        self.inputs = {}
        self.buttons = {}
        self.form = ttk.Frame(root, padding=12)
        self.form.pack(fill="both", expand=True)

        def section(title):
            frame = ttk.LabelFrame(self.form, text=title, padding=6)
            frame.pack(fill="x", pady=3)
            return frame

        connection = section("1. Connect and confirm STOP")
        self.ports = ttk.Combobox(connection, textvariable=self.port, state="readonly", width=14)
        self.ports.grid(row=0, column=0)
        self.button(connection, "Refresh ports", self.refresh_ports, 0, 1)
        self.button(connection, "Connect / HELLO", self.connect, 0, 2)
        self.button(connection, "STOP", self.stop, 0, 3)
        self.button(connection, "Disconnect", self.disconnect, 0, 4)

        window = section("2. Verify the assembly and local window (L counts)")
        for row, (key, label) in enumerate(zip(IDENTITY, (
                "Machine", "Assembly", "A frame mark", "B frame mark"))):
            self.entry(window, key, label, row // 2, 2 * (row % 2))
        for col, label in enumerate(("A low", "A high", "B low", "B high")):
            self.entry(window, label, label, 2 + col // 2, 2 * (col % 2), width=10)
        self.entry(window, "window_source", "Measured clearance source", 4, 0)
        self.window_ok = self.check(window, "Assembly and both marks checked. Both axes at midspan.\n"
                                    "Physical L directions and entered clearances verified.", 5)
        self.button(window, "OPEN window", self.open, 6, 0)

        pulse = section("3. Verify a directional pulse, then click its arrow once")
        self.direction = tk.StringVar(value="A -")
        choices = ttk.Combobox(pulse, textvariable=self.direction, state="readonly", width=8,
                               values=("A -", "A +", "B -", "B +"))
        choices.grid(row=0, column=0)
        for col, label in enumerate(("PWM", "ms", "step", "reserve")):
            self.entry(pulse, label, label, 1 + col // 2, 2 * (col % 2), width=10)
        self.entry(pulse, "reserve_source", "Independent reserve source", 3, 0)
        self.pulse_ok = self.check(pulse, "I verified this direction, pulse budget and reserve in counts.", 4)
        self.button(pulse, "Confirm selected budget", self.prepare, 5, 0, span=2)
        for col, (axis, direction) in enumerate(DIRECTIONS):
            label = self.arrow(axis, direction)
            self.button(pulse, label, lambda a=axis, d=direction: self.step(a, d), 6, col)
            arrow = self.buttons[label]
            arrow.configure(takefocus=False)
            arrow.bind("<KeyPress-space>", lambda _event: "break")
            arrow.bind("<KeyRelease-space>", lambda _event: "break")
        self.budget_summary = tk.StringVar()
        ttk.Label(pulse, textvariable=self.budget_summary, wraplength=650).grid(
            row=7, column=0, columnspan=4, sticky="w")

        evidence = section("4. Record evidence")
        self.align_ok = self.check(evidence, "Both marks visually aligned. Both axes still, outputs off.", 0)
        self.button(evidence, "Capture ALIGN", self.align, 1, 0)
        self.button(evidence, "Save draft", self.save, 1, 1)
        self.button(evidence, "Reload draft", self.reload, 1, 2)
        ttk.Label(evidence, text="Draft evidence only. Four ends unmeasured. Drawing disabled.").grid(
            row=2, column=0, columnspan=4, sticky="w")
        ttk.Label(self.form, textvariable=self.position).pack(anchor="w")
        ttk.Label(self.form, textvariable=self.status, wraplength=650).pack(anchor="w")
        log = ttk.Frame(self.form)
        log.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(log)
        scroll.pack(side="right", fill="y")
        self.history = tk.Text(log, height=7, width=80, state="disabled", wrap="word",
                               yscrollcommand=scroll.set)
        self.history.pack(side="left", fill="both", expand=True)
        scroll.configure(command=self.history.yview)
        for key, value in self.inputs.items():
            flag = self.pulse_ok if key in ("PWM", "ms", "step", "reserve", "reserve_source") else self.window_ok
            value.trace_add("write", lambda *_args, target=flag: target.set(False))
        self.direction.trace_add("write", lambda *_: self.pulse_ok.set(False))
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.invoke(self.reload)
        self.root.after(25, self.tick)

    @staticmethod
    def arrow(axis, direction):
        return axis + (" ←" if direction < 0 else " →")

    def entry(self, frame, key, label, row, col, width=21):
        value = self.inputs[key] = tk.StringVar()
        ttk.Label(frame, text=label).grid(row=row, column=col, sticky="w", padx=3)
        ttk.Entry(frame, textvariable=value, width=width).grid(row=row, column=col + 1, sticky="w")

    def check(self, frame, label, row):
        value = tk.BooleanVar()
        ttk.Checkbutton(frame, text=label, variable=value).grid(
            row=row, column=0, columnspan=5, sticky="w")
        return value

    def button(self, frame, label, action, row, col, span=1):
        widget = ttk.Button(frame, text=label, command=lambda: self.invoke(action))
        widget.grid(row=row, column=col, columnspan=span, sticky="w", padx=2, pady=2)
        self.buttons[label] = widget

    def invoke(self, action):
        try:
            action()
        except OSError as exc:
            self.status.set(str(exc))
            if action not in (self.save, self.reload):
                try:
                    self.disconnect()
                except OSError:
                    pass
        except ValueError as exc:
            self.status.set(str(exc))
        self.render()

    def refresh_ports(self):
        try:
            from serial.tools import list_ports
        except ImportError as exc:
            raise ValueError("The Plotter environment needs its existing pyserial installation.") from exc
        self.port.set("")
        self.ports["values"] = [port.device for port in list_ports.comports()]

    def connect(self):
        if not self.port.get():
            raise ValueError("Refresh the port list and explicitly select the MC port.")
        from serial import Serial
        port = Serial(self.port.get(), baudrate=115200, timeout=0, write_timeout=0.05)
        self.clear_checks()
        self.model.connect(port, time.monotonic())
        self.status.set("Waiting for HELLO,MC,1.")

    def clear_checks(self):
        for flag in (self.window_ok, self.pulse_ok, self.align_ok):
            flag.set(False)

    def stop(self):
        self.clear_checks()
        self.model.stop(time.monotonic())
        if self.model.phase != "FAULT":
            self.status.set("Waiting for STOP acknowledgement.")

    def disconnect(self):
        self.clear_checks()
        self.model.disconnect()

    def open(self):
        self.model.open({key: self.inputs[key].get() for key in IDENTITY},
                        tuple(int(self.inputs[key].get()) for key in
                              ("A low", "A high", "B low", "B high")),
                        self.inputs["window_source"].get(), self.window_ok.get(), time.monotonic())
        self.clear_checks()

    def prepare(self):
        axis, sign = self.direction.get().split()
        self.model.prepare(axis, 1 if sign == "+" else -1,
                           tuple(int(self.inputs[key].get()) for key in ("PWM", "ms", "step", "reserve")),
                           self.inputs["reserve_source"].get(), self.pulse_ok.get())
        self.pulse_ok.set(False)

    def step(self, axis, direction):
        self.align_ok.set(False)
        self.model.step(axis, direction, time.monotonic())

    def align(self):
        self.model.align(self.align_ok.get(), time.monotonic())
        self.align_ok.set(False)

    def save(self):
        self.model.save()
        self.status.set("Evidence draft saved.")

    def reload(self):
        self.clear_checks()
        self.model.reload()
        doc = self.model.document
        if doc:
            for key in IDENTITY:
                self.inputs[key].set(doc[key])
            if doc["sessions"]:
                for key, value in zip(("A low", "A high", "B low", "B high"),
                                      doc["sessions"][-1]["bounds"]):
                    self.inputs[key].set(str(value))
        self.status.set("Draft loaded for manual review." if doc else "No draft on disk.")

    def tick(self):
        try:
            events = self.model.poll(time.monotonic())
            for event in events:
                if event[0] in ("ERR", "FAULT"):
                    self.clear_checks()
                    self.status.set(" / ".join(event))
                elif event == ("HELLO", "MC", "1"):
                    self.status.set("MC 1 matched. Click STOP before opening a window.")
                elif event == ("OK", "STOP"):
                    if self.model.phase != "FAULT":
                        self.status.set("STOP acknowledged.")
                elif event[0] == "ALIGNED":
                    self.status.set(f"Mark snapshot A {event[2]}, B {event[3]} counts.")
                elif event[0] == "SAMPLE":
                    self.align_ok.set(False)
                elif event[0] == "STATE":
                    self.status.set("Board state / " + " / ".join(event[1:]))
        except OSError as exc:
            self.clear_checks()
            self.status.set(str(exc))
            self.render()
        else:
            if events:
                self.render()
        self.root.after(25, self.tick)

    def render(self):
        model = self.model
        phase = model.phase
        position = model.protocol.position if model.protocol else None
        text = f"{phase}  |  A {position[0]}  B {position[1]} counts (L)" if position else phase
        if position and model.current and model.current["alignment"] is not None:
            a, b = (value - zero for value, zero in zip(position, model.current["alignment"]))
            text += f"  |  Mark offsets A {a}, B {b} counts"
        self.position.set(text)
        if phase != "READY":
            self.align_ok.set(False)
        enabled = {
            "Connect / HELLO": phase == "OFFLINE",
            "Disconnect": phase != "OFFLINE",
            "STOP": phase != "OFFLINE",
            "OPEN window": phase == "LOCKED" and model.verified and model.profile_ok,
            "Confirm selected budget": model.ready,
            "Capture ALIGN": model.ready,
            "Reload draft": phase == "OFFLINE",
            "Save draft": phase in ("OFFLINE", "LOCKED", "READY") and model.profile_ok
                          and model.document is not None,
        }
        for direction in DIRECTIONS:
            enabled[self.arrow(*direction)] = model.can_step(*direction)
        for label, active in enabled.items():
            self.buttons[label].state(["!disabled" if active else "disabled"])
        self.budget_summary.set("\n".join(
            f"{self.arrow(*direction)}  PWM {pwm}, {ms} ms, step {step}, reserve {reserve} counts"
            f"  |  {source}"
            for direction, ((pwm, ms, step, reserve), source) in model.prepared.items()))
        sessions = model.document["sessions"] if model.document else []
        history = []
        for session in sessions:
            history.append(f"{session['sid']}  {session['utc']}  Window {session['bounds']} counts"
                           f"  |  ALIGN {session['alignment']}  |  {session.get('window_source', '')}")
            for s in session["samples"]:
                values = {key: "?" if s[key] is None else s[key] for key in TELEMETRY}
                history.append(f"  {s['n']}  {self.arrow(s['axis'], s['dir'])}  {s['status']}"
                               f" / {s['trigger']}  |  PWM {s['pwm']}, {s['ms']} ms"
                               f", step {s['step']}, reserve {s['reserve']} counts\n"
                               f"  Start {values['start']}, trip {values['trip']}, off {values['off']}"
                               f", peak {values['peak']}, rebound {values['rebound']}"
                               f", end {values['end']} counts  |  Off {values['off_us']} µs")
        content = "\n".join(history)
        if content != getattr(self, "history_content", None):
            self.history_content = content
            self.history.configure(state="normal")
            self.history.delete("1.0", "end")
            self.history.insert("1.0", content)
            self.history.see("end")
            self.history.configure(state="disabled")

    def quit(self):
        try:
            self.disconnect()
        finally:
            self.root.destroy()


def main():
    root = tk.Tk()
    Wizard(root)
    root.mainloop()


if __name__ == "__main__":
    main()
