"""KEATS2 run recording, CSV validation and timed trajectory replay."""
import csv
from datetime import datetime, timezone
from math import isfinite
import os
from pathlib import Path
import tempfile
import time
from tkinter import filedialog

from kinematics import forward
import travel_profile as profiles


CSV_COLUMNS = ("row_kind,host_utc,host_mono_s,board_ms,sample_n,boot,gen,job,op_q,seg_i,"
               "experiment,mode,cfg_id,epoch,raw_a,raw_b,m_a_count,m_b_count,target_a_deg,"
               "target_b_deg,actual_a_deg,actual_b_deg,pwm_a,pwm_b,plan_x_mm,plan_y_mm,"
               "actual_x_mm,actual_y_mm,event,reason").split(",")


def unwrap(value, reference):
    if reference is None:
        return value
    return reference + ((value - reference + 2**31) % 2**32 - 2**31)


def degrees(mdeg):
    return None if mdeg is None else mdeg / 1000


class SaveCsvDialog(filedialog.SaveFileDialog):
    def get_selection(self):
        name = super().get_selection()
        if name and not os.path.isdir(name) and not Path(name).suffix:
            return name + ".csv"
        return name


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
        returning = start != (0, 0) and (not profiles.corner(profile) or experiment == "Return to Origin")
        approach = bool(segments and segments[0].approach)
        for i, angles in enumerate([start, *(segment.angles for segment in segments)], -1):
            x, y = forward(angles, self.calibration)
            self.add("PLAN", now, seg_i=i if i >= 0 else None,
                     target_a_deg=angles[0], target_b_deg=angles[1], plan_x_mm=x, plan_y_mm=y,
                     reason="RETURN_TO_ZERO" if returning else ("APPROACH" if approach else ""))
            if approach and not returning and i >= 0 and segments[i].endpoint:
                approach = False
            if angles == (0, 0):
                returning = False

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
            raise ValueError("CSV header does not match v1")
        rows = list(reader)
    for row in rows:
        if None in row or None in row.values() or row["row_kind"] not in ("PLAN", "EVENT", "SAMPLE"):
            raise ValueError("Invalid CSV row")
        for field in ("host_mono_s", "actual_x_mm", "actual_y_mm", "plan_x_mm", "plan_y_mm"):
            if row[field] and not isfinite(float(row[field])):
                raise ValueError("CSV contains a non-finite value")
        if row["row_kind"] == "SAMPLE":
            if (not 0 <= int(row["sample_n"]) < 2**32
                    or row["board_ms"] and int(row["board_ms"]) < 0):
                raise ValueError("Invalid CSV sample number")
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
