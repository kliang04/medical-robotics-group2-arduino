"""KEATS2 bounded jogs, board-captured limits and profile activation."""
from datetime import datetime, timezone
from secrets import token_hex

import travel_profile as profiles
from protocol import INWARD_PULSE, center_jog_pulse

LINK_WARNING = "LINK_WARNING"
MARK_LABELS = dict(AMIN="记 A 最小", AMAX="记 A 最大", BMIN="记 B 最小",
                   BMAX="记 B 最大", ZERO="这里是纸零")


class TravelWizard:
    def __init__(self, session, path=None):
        self.session = session
        self.profile = self.anchor = self.original = self.digest = None
        self.path = None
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
        self.tool = "PEN"
        self.paper_sign = (1, 1)
        try:
            self.path = profiles.select_profile_path(path)
            if self.path.exists():
                self.original, self.digest = profiles.load_with_digest(self.path)
                self.assembly = self.original["assembly"]
                self.tool = self.original["tool"]
                self.paper_sign = tuple(self.original["frame"]["paper_sign"])
        except (OSError, ValueError) as error:
            self.path = None
            self.message = f"档案不可用，请指定新档案路径 · {error}"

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
        return bounds, profiles.inner_bounds({"bounds": bounds, "guards": guards})

    def outside(self):
        _, inner = self.limits()
        return tuple(("AB"[i], 1 if lo > 0 else -1)
                     for i, (lo, hi) in enumerate(inner) if not lo <= 0 <= hi)

    def can_jog(self, axis, direction, now, *, preset=2):
        if (axis, direction) not in profiles.GUARD_DIRECTIONS or not self.fresh(now):
            return False
        outer, inner = self.limits()
        if any(lo >= hi for lo, hi in inner) or any(
                not lo <= 0 <= hi for lo, hi in zip(outer[::2], outer[1::2])):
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
            return self.session.jog(axis, direction, *pulse, now, epoch=start.e)

    def can_mark(self, kind, now):
        if kind not in MARK_LABELS or self.path is None or not self.fresh(now):
            return False
        outer, inner = self.limits()
        if (any(not lo <= 0 <= hi for lo, hi in zip(outer[::2], outer[1::2]))
                or any(lo >= hi for lo, hi in inner) and not self.teaching):
            return False
        if self.teaching:
            return not self.missing_guard_directions()
        return self.profile is not None and (kind != "ZERO" or not self.outside())

    @property
    def teaching(self):
        return self.recalibrating or (self.profile is None and self.original is None)

    def can_recalibrate(self, now):
        return (self.fresh(now) and self.original is not None
                and self.original["uid"] == self.session.uid
                and not self.recalibrating and not self.editing)

    def begin_recalibration(self, now):
        if self.can_recalibrate(now):
            self.recalibrating = True
            self.marks.clear()
            self.message = "新装配 · 任意顺序记录四个限位与刻线处的纸零。"

    def missing_guard_directions(self):
        if self.guard_recovery is None:
            return ()
        return tuple(direction for direction in self.guard_recovery
                     if direction not in self.session.observed_guard_directions)

    def guard_recovery_message(self):
        missing = self.missing_guard_directions()
        if missing:
            labels = "、".join(axis + ("+" if direction > 0 else "−") for axis, direction in missing)
            return (f"板端拒绝新档，缺少实测余量方向：{labels}。确认双向净空后，"
                    "用四键对每个缺失方向各做一次受监护点动，再重记五点保存。")
        if self.guard_recovery:
            return "余量复测完成，请重记五点保存。"
        return "板端拒绝新档，无法从回执定位具体方向。请确认双向净空，复核滑行余量并重记五点。"

    def mark(self, kind, now):
        if self.can_mark(kind, now):
            if self.profile and not self.teaching:
                self.editing = True  # Hold drawing until the edited reference is persisted.
            return self.session.mark(kind, now, epoch=self.session.last_state.e)

    def can_reuse(self, now):
        return (self.fresh(now) and self.profile is None and self.original is not None
                and not self.recalibrating
                and self.original["uid"] == self.session.uid)

    def reuse(self, now):
        if self.can_reuse(now):
            doc = self.original
            guards = list(self.session.guards_for_new(doc))
            if guards != doc["guards"]:
                doc = self.revised(doc, guards=guards)
            self.configure("REUSE", doc, self.session.last_state.raw, now)

    def begin_paper(self, now):
        if self.profile and self.fresh(now) and not self.outside() and not self.recalibrating:
            self.editing = True
            self.message = "移至新纸零后点击「这里是纸零」"

    def can_save(self, now):
        if not self.fresh(now) or self.path is None:
            return False
        if self.teaching:
            return self.marks.keys() == MARK_LABELS.keys() and not self.missing_guard_directions()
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
                doc = profiles.build_profile(self.session.uid, assembly, self.tool, bounds,
                                             paper_sign=self.paper_sign, guards=guards)
            except ValueError as error:
                raise ValueError(f"五点或滑行余量无法形成合格内框，原档保留 · {error}") from error
            self.configure("NEW", doc, anchor, now)

    def configure(self, how, doc, anchor, now):
        q = self.session.configure(how, doc, anchor, now, epoch=self.session.last_state.e)
        self.candidate = (how, doc, anchor, q)
        self.ack = False

    def guard_message(self):
        labels = "、".join(axis + ("+" if direction > 0 else "−")
                           for axis, direction in profiles.GUARD_DIRECTIONS
                           if (axis, direction) in self.session.exceeded_guard_directions)
        if any(lo >= hi for lo, hi in self.limits()[1]):
            return f"{labels} 滑行余量收紧后内框为空，请保持停用"
        action = "点击「保存并生效」更新余量" if self.profile else "对准实体刻线后点击「在刻线处沿用」"
        return f"{labels} 实测滑行余量已增大 · {action}，然后重新预览"

    def clear_fault(self, now):
        if self.session.can_clear_fault(now):
            return self.session.clear_fault(now)

    def events(self, events, now):
        auto_save = False
        for event in events:
            if event.kind == "stopped":
                self.clear()
                if event.data.mode == "FAULT":
                    self.guard_recovery = None
                    self.message = (f"STOP 已确认 · {event.data.fault} · "
                                    + ("检查反馈与净空，停稳后可点击「清错」"
                                       if event.data.fault == "NO_FEEDBACK" else "保持停用，请断电排查"))
                    continue
                if self.guard_recovery is not None and event.reason == "CONFIG" and event.data.mode == "IDLE":
                    self.connected = True
                    self.recalibrating = self.original is not None
                    self.message = self.guard_recovery_message()
                    continue
                self.recalibrating = False
                self.guard_recovery = None
                self.connected = event.reason in ("INITIAL", "OPERATOR", "VERIFY_A", "VERIFY_B")
                if event.reason in ("VERIFY_A", "VERIFY_B"):
                    self.message = f"STOP 已确认 · 请先单独点动验证 {event.reason[-1]} 轴反馈"
                    continue
                if self.connected and self.session.exceeded_guard_directions:
                    self.message = self.guard_message()
                    continue
                if self.connected:
                    self.message = ("档案 UID 与设备不符" if self.original and
                                    self.original["uid"] != self.session.uid else
                                    "STOP 已确认" if event.reason == "OPERATOR" else
                                    "已连接" if self.path else self.message)
                else:
                    self.message = f"STOP 已确认 · {event.reason} · 请断开并重新连接"
            elif event.kind == "fault_cleared":
                self.clear()
                self.guard_recovery = None
                self.connected = True
                self.message = "已清错，双轴停驱 · 检查净空，单独点动验证故障轴反馈，再对准实体刻线"
            elif event.kind == "mark":
                self.marks[event.data.k] = event.data.raw
                self.message = "已记录 " + "、".join(MARK_LABELS[k] for k in self.marks)
                auto_save = True
            elif event.kind == "cfg" and self.candidate and event.q == self.candidate[3]:
                self.ack = True
            elif event.kind == "jog_done":
                data = event.data
                self.jog_epoch = data.e
                self.message = f"{data.why} · 峰值 {data.peak} counts · 停稳 {data.final} counts"
                if data.why == "TIMER":
                    self.message += " · 到时已停，松开后改用五格或更小步长"
                if self.guard_recovery is not None:
                    self.message += " · " + self.guard_recovery_message()
                elif event.reason == "GUARD_EXCEEDED" or self.session.exceeded_guard_directions:
                    self.message = self.guard_message()
                if event.reason in ("GUARD_LEARNED", "GUARD_EXCEEDED"):
                    self.message += " · 滑行已记录，请松开重按"
            elif event.kind in ("error", "fault"):
                if (event.op == "CFG" and event.reason == "CONFIG" and self.candidate
                        and self.candidate[0] == "NEW"):
                    directions = tuple(direction for direction in profiles.GUARD_DIRECTIONS
                                       if direction not in self.session.observed_guard_directions)
                    self.guard_recovery = directions
                if self.guard_recovery is not None and event.reason == "CONFIG":
                    self.message = self.guard_recovery_message() + " 等待 STOP 确认。"
                else:
                    hints = {"RESET_REQUIRED": "同一轴再次无反馈，请断开电机电源并排查",
                             "VERIFY_A": "请先单独点动，确认 A 轴有反馈",
                             "VERIFY_B": "请先单独点动，确认 B 轴有反馈"}
                    self.message = hints.get(event.reason, event.reason or "命令失效，请重试")
                if event.op not in ("JOG", "MARK") or event.reason in ("HEARTBEAT", "FAULT", "SESSION", "SEQ"):
                    self.clear()
        if self.candidate and self.ack:
            how, doc, anchor, _ = self.candidate
            state = self.session.last_state
            if state.mode == "READY" and state.id == doc["revision"] and 0 <= now - state.now < .350:
                try:
                    if how == "REUSE" and profiles.load_with_digest(self.path) != (self.original, self.digest):
                        raise ValueError("沿用档案已被修改")
                    if how != "REUSE" or doc != self.original:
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
                    self.message = f"纸零工作区已生效 · {doc['tool']}"
                except (OSError, ValueError) as error:
                    self.session.revoke(now, "CONFIG")
                    self.clear()
                    self.message = f"档案生效失败 · {error}"
        if auto_save:
            try:
                self.save(now)
            except ValueError as error:
                self.message = f"请复核记录 · {error}"
        state = self.session.last_state
        if (self.profile and not self.candidate and state and not self.session.exceeded_guard_directions
                and not (self.recalibrating or self.editing) and state.mode in ("IDLE", "READY")
                and state.id != self.profile["revision"]):
            self.profile = self.anchor = None
            self.message = "参考已失效，请对准实体刻线后沿用档案"
        if self.connected and state:
            try:
                self.outside()
            except ValueError as error:
                self.session.revoke(now, "CONFIG")
                self.clear()
                self.envelope = None
                self.message = f"已撤销纸零工作区 · {error}"
