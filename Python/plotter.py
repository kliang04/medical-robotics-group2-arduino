"""KEATS2 Plotter control, teaching, and experiment replay."""
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from math import hypot, isfinite
import os
from pathlib import Path
import tempfile
import time
import tkinter as tk
from tkinter import filedialog, ttk

import serial
from serial.tools import list_ports

from kinematics import ARM_MM, forward, inverse, plan_path
from protocol import JOG_PULSES, INWARD_PULSE, JogDone, Session, center_jog_pulse
import travel_profile as profiles
from travel_wizard import LINK_WARNING, MARK_LABELS, TravelWizard

CSV_COLUMNS = ("row_kind,host_utc,host_mono_s,board_ms,sample_n,boot,gen,job,op_q,seg_i,"
               "experiment,mode,cfg_id,epoch,raw_a,raw_b,m_a_count,m_b_count,target_a_deg,"
               "target_b_deg,actual_a_deg,actual_b_deg,pwm_a,pwm_b,plan_x_mm,plan_y_mm,"
               "actual_x_mm,actual_y_mm,event,reason").split(",")
EXPERIMENTS = {
    "实验 1 单点 (1,1) mm": ((1, 1),),
    "实验 2 方形 2 mm": ((0, 0), (2, 0), (2, 2), (0, 2), (0, 0)),
}
JOG_KEYS = dict(Left=("A", -1), Right=("A", 1), Down=("B", -1), Up=("B", 1))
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


BLUE = "#2165ba"
ORANGE = "#d46510"


def unwrap(value, reference):
    if reference is None:
        return value
    return reference + ((value - reference + 2**31) % 2**32 - 2**31)


def degrees(mdeg):
    return None if mdeg is None else mdeg / 1000


def check_inner_path(start, points, model, doc):
    limits = profiles.inner_bounds(doc)
    previous = forward(start, model)
    for point in points:
        dx, dy = point[0] - previous[0], point[1] - previous[1]
        checks = [point]
        if dx:
            slope = dy / dx
            x = ARM_MM * slope / hypot(1, slope)
            fraction = (x - previous[0]) / dx
            if 0 < fraction < 1:
                checks.append((x, previous[1] + fraction * dy))
        for check in checks:
            a, b = inverse(check, model)
            targets = (doc["zero"][0] - a / 2, doc["zero"][1] + b * 1494 / 360)
            if any(not lo - 1e-9 <= value <= hi + 1e-9 for value, (lo, hi) in zip(targets, limits)):
                raise ValueError("预览路径超出内框，请试用镜像")
        previous = point


class RunRecord:
    def __init__(self, state, experiment, start, segments, profile, anchor, now):
        self.identity = dict(boot=state.b, gen=state.g, cfg_id=state.id, experiment=experiment)
        self.job = self.op = None
        self.profile = profile
        self.anchor = anchor
        self.calibration = profiles.calibration(profile)
        self.rows = []
        self.samples = {}
        self.high_n = None
        self.stream = self.writer = self.temp = None
        self.failed = False
        self.utc_offset = time.time() - now
        for i, angles in enumerate([start, *(segment.angles for segment in segments)], -1):
            x, y = forward(angles, self.calibration)
            self.add("PLAN", now, seg_i=i if i >= 0 else None,
                     target_a_deg=angles[0], target_b_deg=angles[1], plan_x_mm=x, plan_y_mm=y)

    def utc(self, now):
        return datetime.fromtimestamp(self.utc_offset + now, timezone.utc).isoformat()

    def add(self, kind, now, **fields):
        row = dict(self.identity, row_kind=kind, host_utc=self.utc(now),
                   host_mono_s=now, job=self.job, op_q=self.op)
        row.update(fields)
        self.rows.append(row)
        if self.writer:
            self.writer.writerow(row)
            self.stream.flush()
        return row

    def sample(self, state, board_ms):
        if (state.b, state.g) != (self.identity["boot"], self.identity["gen"]):
            return
        if state.id != self.identity["cfg_id"] and not (state.mode == "FAULT" and state.id is None):
            return
        if state.job not in (0, self.job):
            return
        index = unwrap(state.n, self.high_n)
        if index in self.samples:
            return
        if self.high_n is None or index > self.high_n:
            self.high_n = index
        try:
            a, b = profiles.machine_counts(state.raw, self.anchor)
            x, y = forward(profiles.shaft_angles((a, b), self.profile["zero"]), self.calibration)
        except ValueError:
            a = b = x = y = None
        ta, tb = degrees(state.ta), degrees(state.tb)
        px, py = forward((ta, tb), self.calibration) if None not in (ta, tb) else (None, None)
        try:
            self.add("SAMPLE", state.now, board_ms=board_ms, sample_n=state.n,
                     job=state.job, op_q=state.op, seg_i=state.seg, mode=state.mode,
                     cfg_id=state.id,
                     epoch=state.e, raw_a=state.rA, raw_b=state.rB, m_a_count=a, m_b_count=b,
                     target_a_deg=ta, target_b_deg=tb, actual_a_deg=degrees(state.aa),
                     actual_b_deg=degrees(state.ab), pwm_a=state.pa, pwm_b=state.pb,
                     actual_x_mm=x, actual_y_mm=y, plan_x_mm=px, plan_y_mm=py)
        finally:
            self.samples[index] = self.rows[-1]

    def open(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                                  prefix=".plotter-", suffix=".csv.tmp",
                                                  dir=directory, delete=False)
        self.temp = Path(self.stream.name)
        self.writer = csv.DictWriter(self.stream, CSV_COLUMNS)
        self.writer.writeheader()
        self.writer.writerows(self.rows)
        self.stream.flush()
        os.fsync(self.stream.fileno())

    def identify_plan(self, job):
        self.job = job
        for row in self.rows:
            row["job"] = job
        self.stream.seek(0)
        self.writer.writeheader()
        self.writer.writerows(self.rows)
        self.stream.truncate()
        self.stream.flush()

    def gaps(self, now):
        indices = sorted(self.samples)
        for a, b in zip(indices, indices[1:]):
            if b != a + 1:
                self.add("EVENT", now, event="GAP", sample_n=(a + 1) % 2**32,
                         reason=f"{b - a - 1} missing samples")

    def finish(self, now):
        self.gaps(now)
        if self.stream:
            self.stream.flush()
            os.fsync(self.stream.fileno())
            self.abandon_stream()
            stamp = datetime.fromtimestamp(self.utc_offset + now, timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            identity = self.identity
            final = self.temp.with_name(f'{stamp}-{identity["boot"]}-{identity["gen"]}-{self.job}.csv')
            # Publishing a hard link is atomic and fails if the name already exists.
            if os.name == "nt":
                # On Windows rename fails if the destination already exists.
                self.temp.rename(final)
            else:
                os.link(self.temp, final)
                self.temp.unlink()
            return final

    def abandon_stream(self):
        stream, self.stream, self.writer = self.stream, None, None
        if stream is not None:
            stream.close()


def read_record(path):
    with open(path, encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != CSV_COLUMNS:
            raise ValueError("CSV 表头与 v1 不符")
        rows = list(reader)
    for row in rows:
        if None in row or None in row.values() or row["row_kind"] not in ("PLAN", "EVENT", "SAMPLE"):
            raise ValueError("CSV 行无效")
        for field in ("host_mono_s", "actual_x_mm", "actual_y_mm", "plan_x_mm", "plan_y_mm"):
            if row[field] and not isfinite(float(row[field])):
                raise ValueError("CSV 含非有限数据")
        if row["row_kind"] == "SAMPLE":
            if (not 0 <= int(row["sample_n"]) < 2**32
                    or row["board_ms"] and int(row["board_ms"]) < 0):
                raise ValueError("CSV 采样序号无效")
    return rows


def replay_times(rows):
    """Retain the spacing of board samples received together in one host poll."""
    clocks = {}
    for row in rows:
        if row["row_kind"] == "SAMPLE" and row["board_ms"] and row["host_mono_s"]:
            key = row["boot"], row["gen"]
            board, host = int(row["board_ms"]), float(row["host_mono_s"])
            offset = host - board / 1000
            clocks[key] = min(offset, clocks.get(key, offset))
    return [
        clocks[row["boot"], row["gen"]] + int(row["board_ms"]) / 1000
        if row["row_kind"] == "SAMPLE" and row["board_ms"] and (row["boot"], row["gen"]) in clocks
        else float(row["host_mono_s"] or 0)
        for row in rows
    ]


def trajectory(rows):
    runs = []
    samples = {}
    high = None
    identity = None

    def flush():
        previous = None
        for index, row in sorted(samples.items()):
            if previous is None or index != previous + 1 or row["mode"] == "FAULT":
                runs.append([])
            runs[-1].append((float(row["actual_x_mm"]), float(row["actual_y_mm"])))
            previous = index if row["mode"] != "FAULT" else None
        samples.clear()

    for row in rows:
        if row.get("event") in ("STOP", "FAULT", "LINK_WARNING", "EXPORT_ERROR"):
            flush()
            high = identity = None
        if row["row_kind"] != "SAMPLE" or any(row.get(k) in ("", None)
                                             for k in ("actual_x_mm", "actual_y_mm")):
            continue
        key = tuple(row.get(k) for k in ("boot", "gen", "cfg_id"))
        if identity != key:
            flush()
            identity, high = key, None
        index = unwrap(int(row["sample_n"]), high)
        high = index if high is None else max(high, index)
        samples.setdefault(index, row)
    flush()
    return runs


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
        self.experiment = next(iter(EXPERIMENTS))
        self.mirror = [1, 1]
        self.status = tk.StringVar(root, "未连接")
        self.position = tk.StringVar(root, "等待实时编码器")
        self.diagnostic = tk.StringVar(root)
        self.port = tk.StringVar(root)
        self.tool = tk.StringVar(root, "PEN")
        self.assembly = tk.StringVar(root, "plotter")
        for value in (self.assembly, self.tool):
            value.trace_add("write", self.assembly_changed)
        self.signs = [tk.IntVar(root, 1), tk.IntVar(root, 1)]
        root.title("Plotter · KEATS2")
        root.minsize(740, 540)

        connection = ttk.Frame(root, padding=8)
        connection.pack(fill="x")
        self.port_selector = ttk.Combobox(connection, textvariable=self.port, state="readonly", width=18)
        self.port_selector.pack(side="left")
        self.button(connection, "刷新端口", self.refresh_ports)
        self.connect_button = self.button(connection, "连接", self.toggle_connection)
        self.stop_button = self.button(connection, "STOP", self.stop)
        self.clear_fault_button = self.button(connection, "清错", lambda: self.wizard_action("clear_fault"))
        ttk.Label(root, textvariable=self.status, wraplength=700, padding=(8, 0)).pack(anchor="w")
        ttk.Label(root, textvariable=self.position, padding=(8, 4)).pack(anchor="w")
        ttk.Label(root, textvariable=self.diagnostic, padding=(8, 0)).pack(anchor="w")

        controls = ttk.Frame(root, padding=(8, 0))
        controls.pack(fill="x")
        self.jog_buttons, self.count_selectors = {}, {}
        for axis, options in JOG_PULSES.items():
            row = ttk.Frame(controls)
            row.pack(anchor="w")
            ttk.Label(row, text=f"{axis} 轴 · {options[2][0]} PWM").pack(side="left")
            for direction in (-1, 1):
                if direction == 1:
                    selector = ttk.Combobox(row, values=tuple(options), state="readonly", width=4)
                    self.count_selectors[axis] = selector
                    selector.current(0)
                    selector.pack(side="left")
                    ttk.Label(row,text="格").pack(side="left")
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

        teach = ttk.Frame(root, padding=(8, 4))
        teach.pack(fill="x")
        self.mark_buttons = {key: self.button(teach, label, lambda key=key: self.mark(key))
                             for key, label in MARK_LABELS.items()}
        self.save_button = self.button(teach, "保存并生效", self.save_profile)
        binding = ttk.Frame(root, padding=(8, 0))
        binding.pack(fill="x")
        self.reuse_button = self.button(binding, "在刻线处沿用", lambda: self.wizard_action("reuse"))
        self.paper_button = self.button(binding, "只换纸，更新纸零", lambda: self.wizard_action("begin_paper"))
        self.recalibrate_button = self.button(binding, "新装配，重测全部",
                                              lambda: self.wizard_action("begin_recalibration"))
        self.assembly_frame = ttk.Frame(root, padding=(8, 4))
        ttk.Label(self.assembly_frame, text="装配标签").pack(side="left", padx=(0, 4))
        self.assembly_entry = ttk.Entry(self.assembly_frame, textvariable=self.assembly, width=22)
        self.assembly_entry.pack(side="left")
        self.setup = ttk.Frame(root, padding=(8, 4))
        self.setup.pack(fill="x")
        ttk.Label(self.setup, text="纸面 ↑ A (Y)   → B (X)").pack(side="left", padx=4)
        self.setup_widgets = []
        for axis, variable in zip("AB", self.signs):
            for sign, label in ((1, "同向"), (-1, "反向")):
                widget = ttk.Radiobutton(self.setup, text=f"{axis} 与实机{label}", variable=variable, value=sign)
                widget.pack(side="left")
                self.setup_widgets.append(widget)
        for tool, label in (("PEN", "装笔"), ("BARE", "空笔环")):
            widget = ttk.Radiobutton(self.setup, text=label, variable=self.tool, value=tool)
            widget.pack(side="left")
            self.setup_widgets.append(widget)

        experiments = ttk.Frame(root, padding=(8, 4))
        experiments.pack(fill="x")
        for name in EXPERIMENTS:
            # Selecting or mirroring a preset only previews; Run is the sole start action.
            self.button(experiments, name, lambda name=name: self.select_experiment(name))
        self.button(experiments, "镜像 X", lambda: self.flip(0))
        self.button(experiments, "镜像 Y", lambda: self.flip(1))
        self.button(experiments, "预览", self.preview_path)
        self.run_button = self.button(experiments, "运行", self.run_path)
        exports = ttk.Frame(root, padding=(8, 0))
        exports.pack(fill="x")
        self.button(exports, "导出 CSV", self.export_csv)
        self.button(exports, "加载 CSV 回放", self.load_csv)
        ttk.Label(exports, text="蓝色 · 计划     橙色 · 编码器推算").pack(side="left", padx=12)
        self.canvas = tk.Canvas(root, background="white", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=8, pady=8)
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
            self.status.set(str(error))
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
                self.status.set("正在断开 · 等待 STOP 确认")
            return
        if not self.port.get():
            self.status.set("请选择端口")
            return
        try:
            self.attach(serial.Serial(self.port.get(), 115200, timeout=0, write_timeout=.1))
        except OSError as error:
            self.status.set(str(error))

    def attach(self, port):
        self.cancel_mark()
        self.held_jog = None
        self.ser = port
        self.session = Session(port, self.clock())
        self.wizard = TravelWizard(self.session, self.profile_path)
        self.assembly.set(self.wizard.assembly)
        self.tool.set(self.wizard.tool)
        for variable, sign in zip(self.signs, self.wizard.paper_sign):
            variable.set(sign)
        self.board_boot = self.board_ms = None
        self.preview = self.replay = None
        self.last_click.clear()
        self.jog_rows.clear()
        self.display_probe = self.diag_deadline = None
        self.reset_counts()
        self.diagnostic.set("")
        self.status.set("正在确认 KEATS2 和 STOP")
        self.update_controls(self.clock())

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
        self.position.set("等待实时编码器")
        self.status.set("已主动断开" if confirmed else "已主动断开 · STOP 未确认")
        self.update_controls(self.clock())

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
            self.status.set("STOP 已请求")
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
                self.status.set('按住点动中 · 松开停止续发')
            else:
                self.status.set('本次只走一步 · 保护区向内回退')
        return "break"

    def release_jog(self, source):
        if self.held_jog and self.held_jog.source == source:
            self.held_jog = None
            self.session.segment = None
            self.status.set('已停止续发点动')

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
                        self.status.set("编码器位移与回执不符 · 已停止续发")
                    elif event.reason or event.data.peak - step > hold.reserve_before:
                        self.status.set("滑行已记录，请松开重按 · 已停止续发")
                    else:
                        self.status.set(self.wizard.message)
                    return
                if self.session.observed_guards[index] > hold.reserve_before:
                    self.held_jog = None
                    self.status.set("滑行已记录，请松开重按 · 已上调保护余量")
                    return
                hold.acknowledged = event.data
            elif (hold.acknowledged and event.kind == "state" and
                  event.data.g == hold.generation and event.data is self.session.last_state):
                ack = hold.acknowledged
                if event.data.e != ack.e or event.data.raw != (ack.rA, ack.rB):
                    self.held_jog = None
                    self.status.set("点动回执与当前位置不一致 · 已停止续发")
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
            self.status.set('已停止续发 · 请检查边界、保护余量或点动权限')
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
            label = f"{axis} 轴 · {pwm} PWM / {limit_ms} ms · {step} 格"
            self.display_probe = self.session.generation, q, label
            self.diagnostic.set(f"{label} · 等待本次诊断")
            self.diag_deadline = now + 3
            return q

    def wizard_action(self, action, *args, **options):
        if self.wizard is None:
            return
        now = self.clock()
        message = self.wizard.message
        try:
            result = getattr(self.wizard, action)(*args, now, **options)
        except (OSError, ValueError) as error:
            self.status.set(str(error))
            return
        self.preview = None
        if self.wizard.message != message:
            self.status.set(self.wizard.message)
        self.update_controls(now)
        self.draw()
        return result

    def teaching_options(self):
        if self.wizard:
            self.wizard.paper_sign = tuple(v.get() for v in self.signs)
            self.wizard.tool = self.tool.get()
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
        ttk.Label(dialog, padding=10, text=f"当前 A {a} 格，B {b} 格。确认将此位置{MARK_LABELS[kind]}？"
                  "\n本次开机内该端点只能向内收紧。").pack()
        def confirm():
            self.cancel_mark()
            state = self.session.last_state if self.session else None
            if (self.wizard is not wizard or not state or not wizard.can_mark(kind, self.clock()) or
                    (state.b, state.g, state.e, state.raw, state.id) != (start.b, start.g, start.e, start.raw, start.id)):
                self.status.set("位置或参考已改变，请重新确认端点")
                return
            self.teaching_options()
            self.wizard_action("mark", kind)
        self.button(dialog, "取消", self.cancel_mark).focus_set()
        self.button(dialog, "确认记录", confirm)
        dialog.protocol("WM_DELETE_WINDOW", self.cancel_mark)
        dialog.bind("<Escape>", lambda _: self.cancel_mark())
        self.update_controls(self.clock())

    def cancel_mark(self):
        if self.mark_dialog:
            self.mark_dialog.destroy()
            self.mark_dialog = None
            self.update_controls(self.clock())

    def save_profile(self):
        self.teaching_options()
        self.wizard_action("save")

    def select_experiment(self, name):
        self.experiment = name
        self.mirror = [1, 1]
        self.preview_path()

    def flip(self, axis):
        self.mirror[axis] *= -1
        self.preview_path()

    def snapshot(self):
        state = self.session.last_state
        return state.b, state.g, state.id, state.e, state.raw

    def preview_path(self):
        if self.active_run:
            return
        self.replay = None
        self.preview = None
        now = self.clock()
        points = tuple((x * self.mirror[0], y * self.mirror[1])
                       for x, y in EXPERIMENTS[self.experiment])
        try:
            if self.wizard and (self.wizard.recalibrating or self.wizard.editing
                                or self.session.exceeded_guard_directions):
                raise ValueError(self.wizard.message)
            if self.session and self.wizard and self.wizard.profile and self.session.ready(now):
                doc = self.wizard.profile
                raw = self.session.last_state.raw
                start = profiles.shaft_angles(profiles.machine_counts(raw, self.wizard.anchor), doc["zero"])
                model = profiles.calibration(doc)
                segments = plan_path(start, points, model)
                check_inner_path(start, points, model, doc)
                self.preview = (self.snapshot(), start, segments,
                                [forward(start, model), *(forward(s.angles, model) for s in segments)])
                self.status.set("已预览 · 点击运行开始" if segments else "已在目标点")
            else:
                self.preview = (None, None, (), [(0, 0), *points])
                self.status.set("坐标预览 · 生效后重新预览接近段")
        except ValueError as error:
            self.status.set(str(error))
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
            self.status.set(self.wizard.message if self.wizard and self.wizard.recalibrating
                            else "预览已过期，请重新预览")
            return
        _, start, segments, _ = self.preview
        record = RunRecord(self.session.last_state, self.experiment, start, segments,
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
            self.finish("STOP", str(error), now)
            self.status.set(str(error))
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
        record.add("EVENT", now, event="EXPORT_ERROR", reason=str(error))
        if self.session:
            self.session.revoke(now, "EXPORT_ERROR")
            self.wizard.clear()
        self.status.set(f"写盘失败 · 请手动另存 · {error}")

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
            edge = ("未见编码器沿" if data.first_us == -1 else
                    f"{'停驱后' if data.first_us > data.off_us else '脉冲内'}首沿 {data.first_us} µs")
            window = bool(data.fault or data.first_us < 0 or data.first_us > data.off_us)
            if self.display_probe and self.display_probe[:2] == (event.gen, event.q):
                self.diag_deadline = None
                tail = "观察窗末" if window else "已停稳"
                cut = f" · {data.fault}/{data.cut} · trip {data.trip:+d} / off {data.off:+d}" if data.fault else ""
                self.diagnostic.set(f"{self.display_probe[2]} · {edge} · 停驱 {data.off_us} µs{cut} · "
                                    f"峰值 {data.peak_delta:+d} / {tail} {data.final_delta:+d} counts")
            self.jog_rows.append(dict(
                row_kind="EVENT", event="DIAG", boot=event.boot, gen=event.gen, op_q=event.q,
                host_utc=datetime.now(timezone.utc).isoformat(), host_mono_s=event.now,
                reason=(f"axis={data.axis} first_us={data.first_us} off_us={data.off_us} "
                        f"peak_delta={data.peak_delta} final_delta={data.final_delta} "
                        f"fault={data.fault} cut={data.cut} trip={data.trip} off={data.off} "
                        f"sample={'window_end' if window else 'settled'}"),
            ))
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
                self.status.set("运行中")
            elif event.kind == "done":
                if event.data.sample:
                    record.sample(event.data.sample, unwrap(event.data.sample.t, self.board_ms))
                self.finish("DONE", "" if event.data.sample else "末样本缺失", event.now,
                            sample_n=event.data.n, board_ms=unwrap(event.data.t, self.board_ms))
                if not record.failed:
                    self.status.set("运行完成" if event.data.sample else "收到 DONE · 末样本缺失")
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
        if self.session:
            events = self.session.poll(now)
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
                self.status.set(f"{LINK_WARNING} · STOP 未确认，请拔下 12 V 电源插头后排查连接")
            elif (self.wizard.message != previous_message or any(e.kind == "stopped" for e in events)) and not (
                self.record and self.record.failed and self.active_run
            ):
                self.status.set(self.wizard.message)
            self.continue_jog(events, now)
            if self.held_jog:
                self.status.set('按住点动中 · 松开停止续发')
            self.show_position()
        if self.diag_deadline is not None and now >= self.diag_deadline:
            self.diag_deadline = None
            gen, q, label = self.display_probe
            self.diagnostic.set(f"{label} · 未收到本次诊断")
            self.jog_rows.append(dict(row_kind="EVENT", event="DIAG_MISSING", op_q=q, gen=gen,
                                      boot=self.board_boot, host_mono_s=now,
                                      host_utc=datetime.now(timezone.utc).isoformat(),
                                      reason="diagnostic frame not received"))
        self.update_controls(now)
        if self.replay or self.active_run or self.record or prior_preview is not self.preview:
            self.draw()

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
            ref = f"纸零工作区 · {doc['tool']}" if anchored else "未校准 / 相对本次开机"
            if self.wizard.connected and self.wizard.outside():
                for axis, sign in self.wizard.outside():
                    pwm, ms, step = INWARD_PULSE[axis]
                    ref += f" · 单击 {axis}{'+' if sign > 0 else '−'} 向内回退（PWM {pwm}，{ms} ms，{step} 格）"
            self.position.set(f"A {counts[0]} counts / raw {state.rA} / {a:.2f}°   "
                              f"B {counts[1]} counts / raw {state.rB} / {b:.2f}°   {ref}")
        except ValueError as error:
            self.position.set(f"位置不可用 · {error}")

    def update_controls(self, now):
        wizard = self.wizard
        self.port_selector.configure(state="disabled" if self.ser else "readonly")
        self.connect_button.configure(text="断开中…" if self.disconnect_pending else "断开" if self.ser else "连接")
        ready = bool(wizard and not self.active_run and not self.mark_dialog)
        for selector in self.count_selectors.values():
            selector.configure(state="readonly" if ready and wizard.fresh(now) else "disabled")
        if wizard and wizard.recalibrating and not self.assembly_frame.winfo_manager():
            self.assembly_frame.pack(fill="x", before=self.setup)
        elif not (wizard and wizard.recalibrating):
            self.assembly_frame.pack_forget()
        flags = [(self.stop_button, self.session and not self.session.link_terminated),
                 (self.clear_fault_button, ready and self.session.can_clear_fault(now)),
                 (self.run_button, ready and self.preview_valid(now)),
                 (self.save_button, ready and wizard.can_save(now)),
                 (self.reuse_button, ready and wizard.can_reuse(now)),
                 (self.recalibrate_button, ready and wizard.can_recalibrate(now)),
                 (self.assembly_entry, ready and wizard.recalibrating and wizard.fresh(now)),
                 (self.paper_button, ready and wizard.profile and wizard.fresh(now)
                  and not (wizard.editing or wizard.recalibrating) and not wizard.outside())]
        hint = "点动前目视前方净空 · 松开停止续发"
        if ready and wizard.fresh(now) and self.counts("B") == 20 and not wizard.outside():
            neg, pos = (self.session.jog_distance("B", direction, 20) for direction in (-1, 1))
            hint = f"B20 目视所需净空 · B− 至少 {neg} 格 · B+ 至少 {pos} 格 · 松开停止续发"
        self.jog_hint.configure(text=hint)
        for (ax,sgn), button in self.jog_buttons.items():
            inward = wizard and wizard.fresh(now) and (ax,sgn) in wizard.outside()
            suffix = f" · 回退 {INWARD_PULSE[ax][2]} 格" if inward else ""
            button.configure(text=ax + ("−" if sgn < 0 else "+") + suffix)
        flags.extend((button, ready and wizard.can_jog(*key, now, preset=self.counts(key[0])))
                     for key, button in self.jog_buttons.items())
        flags.extend((button, ready and wizard.can_mark(key, now))
                     for key, button in self.mark_buttons.items())
        flags.extend((widget, ready and wizard.teaching and wizard.candidate is None)
                     for widget in self.setup_widgets)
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
            self.status.set("没有实验记录")
            return
        path = path or filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if path:
            try:
                with open(path, "w", encoding="utf-8", newline="") as stream:
                    writer = csv.DictWriter(stream, CSV_COLUMNS)
                    writer.writeheader()
                    writer.writerows(rows)
                self.status.set(f"已导出 · {path}")
            except OSError as error:
                self.status.set(str(error))

    def load_csv(self, path=None):
        if self.ser:
            self.status.set("请先断开，进入离线回放")
            return
        path = path or filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
        if path:
            try:
                rows = read_record(path)
                times = replay_times(rows)
                origin = min(times, default=0)
                self.replay = (self.clock() - origin, rows, times)
                self.preview = None
                self.status.set(f"离线回放 · {Path(path).name}")
                self.draw()
            except (OSError, ValueError, csv.Error) as error:
                self.status.set(str(error))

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
        ox, oy = width / 2, height / 2
        extent = max((abs(c) for path in (plan, *trajectory(all_rows)) for p in path for c in p),
                     default=1)
        scale = max(1, min(width, height) - 45) / (2 * max(1, extent))
        canvas.delete("all")
        canvas.create_line(12, oy, width - 12, oy, fill="#aab4c1")
        canvas.create_line(ox, 12, ox, height - 12, fill="#aab4c1")
        canvas.create_text(width - 12, oy + 12, text="X mm", anchor="e")
        canvas.create_text(ox + 22, 12, text="Y mm")
        for color, tag, lines in ((BLUE, "plan", [plan]), (ORANGE, "actual", paths)):
            for line in lines:
                coords = [v for x, y in line for v in (ox + x * scale, oy - y * scale)]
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
