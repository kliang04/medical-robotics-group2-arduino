"""Persistence, validation, and wire-payload extraction for S2 travel profiles."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Any, Iterator

import commissioning_profile

try:
    import msvcrt
except ImportError:  # pragma: no cover - non-Windows fallback
    msvcrt = None  # type: ignore[assignment]

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

SCHEMA_VERSION = 1
KIND_PLOTTER_TRAVEL = "plotter-travel"
STATUS_COMPLETE = "complete"
LEGACY_MODEL_VERSION = "x2/A-/B+"
MODEL_VERSION = "x2/A+/B+"
MIN_MODEL = "x2/A+/B+/min"
JITTER = (1, 2)
COUNTS_PER_REV_A = 180
COUNTS_PER_REV_B = 1494

HARD_A_MIN = -186
HARD_A_MAX = 117
HARD_B_DEG_CAP = 14  # |MB| * 360 < 14 * 1494

NEW_FILE_REVISION = "__NEW_FILE__"

_UID_RE = re.compile(r"^[0-9A-F]{32}$")
_REVISION_ID_RE = re.compile(r"^[0-9A-F]{16}$")
_SID_RE = re.compile(r"^[0-9A-F]{16}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_VALID_TOOLS = ("BARE", "PEN")
_VALID_AXES = ("A", "B")
_VALID_DIRS = (1, -1)
_STABLE_TRIGGERS = ("STEP", "TIMER")
_MARK_KINDS = ("AMIN", "AMAX", "BMIN", "BMAX")

_TOP_LEVEL_KEYS = frozenset(
    {
        "schema",
        "kind",
        "status",
        "identity",
        "frame",
        "revision",
        "bounds",
        "paper_zero",
        "guards",
        "evidence",
        "optional_s1",
        "sha256",
    }
)
_IDENTITY_KEYS = frozenset(
    {"uid", "machine_id", "assembly_id", "tool", "mark_a", "mark_b", "wa", "wb"}
)
_FRAME_KEYS = frozenset(
    {"model_version", "counts_per_rev_a", "counts_per_rev_b", "paper_ref_id"}
)
_REVISION_KEYS = frozenset({"revision_id", "calibration_version", "created_utc"})
_BOUNDS_KEYS = frozenset({"aLo", "aHi", "bLo", "bHi", "envelope_source"})
_PAPER_ZERO_KEYS = frozenset({"zA", "zB"})
_GUARDS_KEYS = frozenset({"gAneg", "gApos", "gBneg", "gBpos", "source"})
_EVIDENCE_KEYS = frozenset({"boot", "sid", "align", "marks", "zero"})
_ALIGN_KEYS = frozenset({"sid", "epoch", "e", "wa", "wb", "ma", "mb"})
_MARKS_KEYS = frozenset(_MARK_KINDS)
_MARK_RECORD_KEYS = frozenset(
    {"sid", "epoch", "e", "ma", "mb", "arm_q", "go_q", "cell_q", "budget", "sample"}
)
_ZERO_RECORD_KEYS = frozenset(
    {"sid", "epoch", "e", "ma", "mb", "arm_q", "go_q", "cell_q", "budget", "sample"}
)
_BUDGET_KEYS = frozenset({"axis", "dir", "pwm", "ms", "step", "reserve"})
_SAMPLE_KEYS = frozenset(
    {
        "axis",
        "dir",
        "pwm",
        "ms",
        "step",
        "reserve",
        "trigger",
        "start",
        "trip",
        "off",
        "peak",
        "rebound",
        "end",
        "off_us",
        "status",
        "sid",
        "cell_q",
        "clearance_source",
        "other_axis_pos",
    }
)
_OPTIONAL_S1_KEYS = frozenset({"file_sha256", "assembly_id", "excerpt"})

_AXIS_LIMITS = {
    "A": {"pwm": (1, 80), "ms": (1, 35), "step": (1, 2), "reserve_min": 3},
    "B": {"pwm": (1, 80), "ms": (1, 45), "step": (1, 6), "reserve_min": 4},
}


class TravelProfileError(ValueError):
    """Base exception for travel profile validation and persistence errors."""


class CorruptProfileError(TravelProfileError):
    """Raised when a travel profile is malformed, corrupt, or fails integrity checks."""


class RevisionConflictError(TravelProfileError):
    """Raised when saving conflicts with an existing file's revision or content hash."""


def default_profile_path() -> Path:
    """Return the default S2 travel profile path."""
    local_appdata = os.environ.get("LOCALAPPDATA")
    base = Path(local_appdata) if local_appdata else (Path.home() / "AppData" / "Local")
    return base / "7MRI0060" / "Plotter" / "travel-profile.json"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_int(
    value: Any,
    name: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if not _is_int(value):
        raise CorruptProfileError(f"{name} must be an integer (bool not allowed)")
    if min_value is not None and value < min_value:
        raise CorruptProfileError(f"{name} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise CorruptProfileError(f"{name} must be <= {max_value}")
    return value


def _require_non_empty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CorruptProfileError(f"{name} must be a non-empty string")
    return value


def _require_dict(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CorruptProfileError(f"{name} must be a JSON object")
    return value


def _reject_unknown_keys(
    mapping: dict[str, Any], allowed: frozenset[str], name: str
) -> None:
    extra = set(mapping.keys()) - allowed
    if extra:
        raise CorruptProfileError(f"{name} contains unknown keys: {sorted(extra)}")


def _check_no_nonfinite(value: Any, path: str = "doc") -> None:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CorruptProfileError(f"{path} contains non-finite float")
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_no_nonfinite(item, f"{path}.{key}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _check_no_nonfinite(item, f"{path}[{idx}]")


def _validate_utc(value: Any, name: str) -> str:
    text = _require_non_empty_str(value, name)
    iso_text = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(iso_text)
    except ValueError as exc:
        raise CorruptProfileError(f"{name} is not valid ISO8601 UTC") from exc
    if dt.tzinfo is None or dt.utcoffset() != timezone.utc.utcoffset(dt):
        raise CorruptProfileError(f"{name} must have UTC timezone")
    return text


def _validate_hard_a(value: int, name: str) -> int:
    if not (HARD_A_MIN <= value <= HARD_A_MAX):
        raise CorruptProfileError(
            f"{name}={value} outside hard A limits [{HARD_A_MIN}, {HARD_A_MAX}]"
        )
    return value


def _validate_hard_b(value: int, name: str) -> int:
    if abs(value) * 360 >= HARD_B_DEG_CAP * COUNTS_PER_REV_B:
        raise CorruptProfileError(
            f"{name}={value} violates hard B cap |MB|*360 < {HARD_B_DEG_CAP}*{COUNTS_PER_REV_B}"
        )
    return value


def canonical_json_bytes(doc: dict[str, Any], *, exclude_sha256: bool = False) -> bytes:
    """Serialize doc into canonical UTF-8 JSON bytes."""
    payload = dict(doc)
    if exclude_sha256:
        payload.pop("sha256", None)
    _check_no_nonfinite(payload)
    text = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return text.encode("utf-8")


def compute_sha256(doc: dict[str, Any]) -> str:
    """Compute the canonical SHA-256 hex digest of doc excluding top-level sha256."""
    return hashlib.sha256(canonical_json_bytes(doc, exclude_sha256=True)).hexdigest()


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise CorruptProfileError(f"Duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def validate_sample(
    evidence: dict[str, Any],
    bounds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a single STABLE jog sample against S2/S1 physical invariants."""
    sample = _require_dict(evidence, "sample")
    _reject_unknown_keys(sample, _SAMPLE_KEYS, "sample")
    axis = _require_non_empty_str(sample.get("axis"), "sample.axis")
    if axis not in _VALID_AXES:
        raise CorruptProfileError(f"sample.axis must be one of {_VALID_AXES}")

    direction = _require_int(sample.get("dir"), "sample.dir")
    if direction not in _VALID_DIRS:
        raise CorruptProfileError("sample.dir must be 1 or -1")

    limits = _AXIS_LIMITS[axis]
    pwm = _require_int(
        sample.get("pwm"),
        "sample.pwm",
        min_value=limits["pwm"][0],
        max_value=limits["pwm"][1],
    )
    ms = _require_int(
        sample.get("ms"),
        "sample.ms",
        min_value=limits["ms"][0],
        max_value=limits["ms"][1],
    )
    step = _require_int(
        sample.get("step"),
        "sample.step",
        min_value=limits["step"][0],
        max_value=limits["step"][1],
    )
    reserve = _require_int(
        sample.get("reserve"),
        "sample.reserve",
        min_value=limits["reserve_min"],
    )

    trigger = _require_non_empty_str(sample.get("trigger"), "sample.trigger")
    if trigger not in _STABLE_TRIGGERS:
        raise CorruptProfileError(
            f"sample.trigger must be one of {_STABLE_TRIGGERS} for STABLE evidence"
        )

    status = _require_non_empty_str(sample.get("status"), "sample.status")
    if status != "STABLE":
        raise CorruptProfileError("sample.status must be 'STABLE'")

    start = _require_int(sample.get("start"), "sample.start")
    trip = _require_int(sample.get("trip"), "sample.trip")
    off = _require_int(sample.get("off"), "sample.off")
    peak = _require_int(sample.get("peak"), "sample.peak")
    rebound = _require_int(sample.get("rebound"), "sample.rebound", min_value=0)
    end = _require_int(sample.get("end"), "sample.end")
    off_us = _require_int(sample.get("off_us"), "sample.off_us", min_value=0, max_value=0xFFFFFFFF)

    sid = _require_non_empty_str(sample.get("sid"), "sample.sid")
    if not _SID_RE.match(sid):
        raise CorruptProfileError("sample.sid must be 16 uppercase hex chars")
    _require_int(sample.get("cell_q"), "sample.cell_q", min_value=0, max_value=0xFFFFFFFF)
    _require_non_empty_str(sample.get("clearance_source"), "sample.clearance_source")
    other_axis_pos = _require_int(sample.get("other_axis_pos"), "sample.other_axis_pos")

    # Physical invariants matching S1 + S2:
    # 1. No all-zero good-looking fake sample
    if start == trip == off == peak == rebound == end == 0 and off_us == 0:
        raise CorruptProfileError("sample cannot be an all-zero record")
    # 2. Directional progression: dir*(trip-start) >= 1, STEP reaches step, TIMER < step
    progress = direction * (trip - start)
    if progress < 1:
        raise CorruptProfileError("sample violates dir*(trip-start) >= 1")
    if trigger == "STEP" and progress < step:
        raise CorruptProfileError("STEP sample did not reach requested step")
    if trigger == "TIMER" and progress >= step:
        raise CorruptProfileError("TIMER sample must not reach requested step")
    if direction * (off - trip) < 0:
        raise CorruptProfileError("sample violates dir*(off-trip) >= 0")
    peak_off = direction * (peak - off)
    if peak_off < 0 or peak_off > reserve:
        raise CorruptProfileError("sample violates 0 <= dir*(peak-off) <= reserve")
    peak_start = direction * (peak - start)
    if peak_start < 1 or peak_start > step + reserve:
        raise CorruptProfileError("sample violates 1 <= dir*(peak-start) <= step + reserve")
    if direction * (peak - end) < 0:
        raise CorruptProfileError("sample violates dir*(peak-end) >= 0")
    if rebound < direction * (peak - end):
        raise CorruptProfileError("sample violates rebound >= dir*(peak-end)")

    if bounds is not None:
        a_lo = _require_int(bounds.get("aLo"), "bounds.aLo")
        a_hi = _require_int(bounds.get("aHi"), "bounds.aHi")
        b_lo = _require_int(bounds.get("bLo"), "bounds.bLo")
        b_hi = _require_int(bounds.get("bHi"), "bounds.bHi")
        lo, hi = (a_lo, a_hi) if axis == "A" else (b_lo, b_hi)
        other_lo, other_hi = (b_lo, b_hi) if axis == "A" else (a_lo, a_hi)
        for coord_name, coord in (
            ("start", start),
            ("trip", trip),
            ("off", off),
            ("peak", peak),
            ("end", end),
        ):
            if not (lo <= coord <= hi):
                raise CorruptProfileError(
                    f"sample.{coord_name}={coord} outside {axis} bounds [{lo}, {hi}]"
                )
        max_rebound = direction * (peak - (lo if direction == 1 else hi))
        if rebound > max_rebound:
            raise CorruptProfileError(
                f"sample.rebound={rebound} exceeds max retreat {max_rebound} within [{lo}, {hi}]"
            )
        if not (other_lo <= other_axis_pos <= other_hi):
            raise CorruptProfileError(
                f"sample.other_axis_pos={other_axis_pos} outside other axis bounds [{other_lo}, {other_hi}]"
            )

    return {
        "axis": axis,
        "dir": direction,
        "pwm": pwm,
        "ms": ms,
        "step": step,
        "reserve": reserve,
        "trigger": trigger,
        "start": start,
        "trip": trip,
        "off": off,
        "peak": peak,
        "rebound": rebound,
        "end": end,
        "off_us": off_us,
        "status": status,
        "sid": sid,
        "cell_q": sample["cell_q"],
        "clearance_source": sample["clearance_source"],
        "other_axis_pos": other_axis_pos,
    }


def _validate_identity(identity: Any) -> dict[str, Any]:
    ident = _require_dict(identity, "identity")
    _reject_unknown_keys(ident, _IDENTITY_KEYS, "identity")
    uid = _require_non_empty_str(ident.get("uid"), "identity.uid")
    if not _UID_RE.match(uid):
        raise CorruptProfileError("identity.uid must be 32 uppercase hex chars")
    machine_id = _require_non_empty_str(ident.get("machine_id"), "identity.machine_id")
    assembly_id = _require_non_empty_str(ident.get("assembly_id"), "identity.assembly_id")
    tool = _require_non_empty_str(ident.get("tool"), "identity.tool")
    if tool not in _VALID_TOOLS:
        raise CorruptProfileError(f"identity.tool must be one of {_VALID_TOOLS}")
    mark_a = _require_non_empty_str(ident.get("mark_a"), "identity.mark_a")
    mark_b = _require_non_empty_str(ident.get("mark_b"), "identity.mark_b")
    wa = _validate_hard_a(_require_int(ident.get("wa"), "identity.wa"), "identity.wa")
    wb = _validate_hard_b(_require_int(ident.get("wb"), "identity.wb"), "identity.wb")
    return {
        "uid": uid,
        "machine_id": machine_id,
        "assembly_id": assembly_id,
        "tool": tool,
        "mark_a": mark_a,
        "mark_b": mark_b,
        "wa": wa,
        "wb": wb,
    }


def _validate_frame(frame: Any) -> dict[str, Any]:
    frm = _require_dict(frame, "frame")
    _reject_unknown_keys(frm, _FRAME_KEYS, "frame")
    model_version = _require_non_empty_str(frm.get("model_version"), "frame.model_version")
    if model_version != LEGACY_MODEL_VERSION:
        raise CorruptProfileError(f"frame.model_version must be {LEGACY_MODEL_VERSION!r}")
    cpr_a = _require_int(frm.get("counts_per_rev_a"), "frame.counts_per_rev_a")
    cpr_b = _require_int(frm.get("counts_per_rev_b"), "frame.counts_per_rev_b")
    if cpr_a != COUNTS_PER_REV_A or cpr_b != COUNTS_PER_REV_B:
        raise CorruptProfileError(
            f"frame counts_per_rev must be ({COUNTS_PER_REV_A}, {COUNTS_PER_REV_B})"
        )
    paper_ref_id = _require_non_empty_str(frm.get("paper_ref_id"), "frame.paper_ref_id")
    return {
        "model_version": model_version,
        "counts_per_rev_a": cpr_a,
        "counts_per_rev_b": cpr_b,
        "paper_ref_id": paper_ref_id,
    }


def _validate_revision(revision: Any) -> dict[str, Any]:
    rev = _require_dict(revision, "revision")
    _reject_unknown_keys(rev, _REVISION_KEYS, "revision")
    rev_id = _require_non_empty_str(rev.get("revision_id"), "revision.revision_id")
    if not _REVISION_ID_RE.match(rev_id):
        raise CorruptProfileError("revision.revision_id must be 16 uppercase hex chars")
    cal_version = _require_int(rev.get("calibration_version"), "revision.calibration_version", min_value=1)
    created_utc = _validate_utc(rev.get("created_utc"), "revision.created_utc")
    return {
        "revision_id": rev_id,
        "calibration_version": cal_version,
        "created_utc": created_utc,
    }


def _validate_bounds_and_guards(
    bounds_raw: Any,
    paper_zero_raw: Any,
    guards_raw: Any,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    b = _require_dict(bounds_raw, "bounds")
    _reject_unknown_keys(b, _BOUNDS_KEYS, "bounds")
    a_lo = _validate_hard_a(_require_int(b.get("aLo"), "bounds.aLo"), "bounds.aLo")
    a_hi = _validate_hard_a(_require_int(b.get("aHi"), "bounds.aHi"), "bounds.aHi")
    b_lo = _validate_hard_b(_require_int(b.get("bLo"), "bounds.bLo"), "bounds.bLo")
    b_hi = _validate_hard_b(_require_int(b.get("bHi"), "bounds.bHi"), "bounds.bHi")
    if a_lo >= a_hi:
        raise CorruptProfileError("bounds.aLo must be < bounds.aHi")
    if b_lo >= b_hi:
        raise CorruptProfileError("bounds.bLo must be < bounds.bHi")
    envelope_source = _require_non_empty_str(b.get("envelope_source"), "bounds.envelope_source")

    pz = _require_dict(paper_zero_raw, "paper_zero")
    _reject_unknown_keys(pz, _PAPER_ZERO_KEYS, "paper_zero")
    z_a = _validate_hard_a(_require_int(pz.get("zA"), "paper_zero.zA"), "paper_zero.zA")
    z_b = _validate_hard_b(_require_int(pz.get("zB"), "paper_zero.zB"), "paper_zero.zB")

    g = _require_dict(guards_raw, "guards")
    _reject_unknown_keys(g, _GUARDS_KEYS, "guards")
    g_a_neg = _require_int(g.get("gAneg"), "guards.gAneg", min_value=1)
    g_a_pos = _require_int(g.get("gApos"), "guards.gApos", min_value=1)
    g_b_neg = _require_int(g.get("gBneg"), "guards.gBneg", min_value=1)
    g_b_pos = _require_int(g.get("gBpos"), "guards.gBpos", min_value=1)
    g_source = _require_non_empty_str(g.get("source"), "guards.source")

    inner_a_lo = a_lo + g_a_neg
    inner_a_hi = a_hi - g_a_pos
    inner_b_lo = b_lo + g_b_neg
    inner_b_hi = b_hi - g_b_pos
    if inner_a_lo > inner_a_hi:
        raise CorruptProfileError("A inner workspace [aLo+gAneg, aHi-gApos] is empty")
    if inner_b_lo > inner_b_hi:
        raise CorruptProfileError("B inner workspace [bLo+gBneg, bHi-gBpos] is empty")
    if not (inner_a_lo <= z_a <= inner_a_hi):
        raise CorruptProfileError(f"paper_zero.zA={z_a} outside inner A workspace [{inner_a_lo}, {inner_a_hi}]")
    if not (inner_b_lo <= z_b <= inner_b_hi):
        raise CorruptProfileError(f"paper_zero.zB={z_b} outside inner B workspace [{inner_b_lo}, {inner_b_hi}]")

    return (
        {
            "aLo": a_lo,
            "aHi": a_hi,
            "bLo": b_lo,
            "bHi": b_hi,
            "envelope_source": envelope_source,
        },
        {"zA": z_a, "zB": z_b},
        {
            "gAneg": g_a_neg,
            "gApos": g_a_pos,
            "gBneg": g_b_neg,
            "gBpos": g_b_pos,
            "source": g_source,
        },
    )


def _extract_epoch(record: dict[str, Any], name: str) -> int:
    epoch = _require_int(record.get("epoch"), f"{name}.epoch", min_value=0, max_value=0xFFFFFFFF)
    if "e" in record and record["e"] is not None:
        e_val = _require_int(record["e"], f"{name}.e", min_value=0, max_value=0xFFFFFFFF)
        if e_val != epoch:
            raise CorruptProfileError(f"{name}.e={e_val} != {name}.epoch={epoch}")
    return epoch


def _validate_budget(budget_raw: Any, name: str) -> dict[str, Any]:
    b = _require_dict(budget_raw, name)
    _reject_unknown_keys(b, _BUDGET_KEYS, name)
    axis = _require_non_empty_str(b.get("axis"), f"{name}.axis")
    if axis not in _VALID_AXES:
        raise CorruptProfileError(f"{name}.axis must be one of {_VALID_AXES}")
    direction = _require_int(b.get("dir"), f"{name}.dir")
    if direction not in _VALID_DIRS:
        raise CorruptProfileError(f"{name}.dir must be 1 or -1")
    limits = _AXIS_LIMITS[axis]
    pwm = _require_int(
        b.get("pwm"),
        f"{name}.pwm",
        min_value=limits["pwm"][0],
        max_value=limits["pwm"][1],
    )
    ms = _require_int(
        b.get("ms"),
        f"{name}.ms",
        min_value=limits["ms"][0],
        max_value=limits["ms"][1],
    )
    step = _require_int(
        b.get("step"),
        f"{name}.step",
        min_value=limits["step"][0],
        max_value=limits["step"][1],
    )
    reserve = _require_int(
        b.get("reserve"),
        f"{name}.reserve",
        min_value=limits["reserve_min"],
    )
    return {
        "axis": axis,
        "dir": direction,
        "pwm": pwm,
        "ms": ms,
        "step": step,
        "reserve": reserve,
    }


def _check_budget_matches_sample(
    budget: dict[str, Any], sample: dict[str, Any], name: str
) -> None:
    for key in ("axis", "dir", "pwm", "ms", "step", "reserve"):
        if budget[key] != sample[key]:
            raise CorruptProfileError(
                f"{name}.budget.{key}={budget[key]!r} != sample.{key}={sample[key]!r}"
            )


def _validate_evidence(
    evidence_raw: Any,
    bounds: dict[str, Any],
    paper_zero: dict[str, Any],
) -> dict[str, Any]:
    ev = _require_dict(evidence_raw, "evidence")
    _reject_unknown_keys(ev, _EVIDENCE_KEYS, "evidence")
    boot = _require_non_empty_str(ev.get("boot"), "evidence.boot")
    if not _UID_RE.match(boot):
        raise CorruptProfileError("evidence.boot must be 32 uppercase hex chars")
    ev_sid = _require_non_empty_str(ev.get("sid"), "evidence.sid")
    if not _SID_RE.match(ev_sid):
        raise CorruptProfileError("evidence.sid must be 16 uppercase hex chars")

    align = _require_dict(ev.get("align"), "evidence.align")
    _reject_unknown_keys(align, _ALIGN_KEYS, "evidence.align")
    align_sid = _require_non_empty_str(align.get("sid"), "evidence.align.sid")
    if align_sid != ev_sid:
        raise CorruptProfileError("evidence.align.sid must match evidence.sid")
    align_epoch = _extract_epoch(align, "evidence.align")
    align_wa = _require_int(align.get("wa"), "evidence.align.wa")
    align_wb = _require_int(align.get("wb"), "evidence.align.wb")
    align_ma = _require_int(align.get("ma"), "evidence.align.ma")
    align_mb = _require_int(align.get("mb"), "evidence.align.mb")
    if (align_ma, align_mb) != (align_wa, align_wb):
        raise CorruptProfileError("evidence.align coordinates must match W")
    if not (bounds["aLo"] <= align_ma <= bounds["aHi"]):
        raise CorruptProfileError("evidence.align.ma outside A bounds")
    if not (bounds["bLo"] <= align_mb <= bounds["bHi"]):
        raise CorruptProfileError("evidence.align.mb outside B bounds")

    marks_raw = _require_dict(ev.get("marks"), "evidence.marks")
    _reject_unknown_keys(marks_raw, _MARKS_KEYS, "evidence.marks")
    marks: dict[str, Any] = {}
    expected_coord = {
        "AMIN": ("A", -1, bounds["aLo"]),
        "AMAX": ("A", 1, bounds["aHi"]),
        "BMIN": ("B", -1, bounds["bLo"]),
        "BMAX": ("B", 1, bounds["bHi"]),
    }

    for kind in _MARK_KINDS:
        m_name = f"evidence.marks.{kind}"
        m = _require_dict(marks_raw.get(kind), m_name)
        _reject_unknown_keys(m, _MARK_RECORD_KEYS, m_name)
        m_sid = _require_non_empty_str(m.get("sid"), f"{m_name}.sid")
        if not _SID_RE.match(m_sid):
            raise CorruptProfileError(f"{m_name}.sid must be 16 uppercase hex chars")
        m_epoch = _extract_epoch(m, m_name)
        m_ma = _require_int(m.get("ma"), f"{m_name}.ma")
        m_mb = _require_int(m.get("mb"), f"{m_name}.mb")
        m_cell_q = _require_int(m.get("cell_q"), f"{m_name}.cell_q", min_value=1, max_value=0xFFFFFFFF)
        m_arm_q = _require_int(m.get("arm_q"), f"{m_name}.arm_q", min_value=1, max_value=0xFFFFFFFF)
        if m_arm_q <= m_cell_q:
            raise CorruptProfileError(f"{m_name}.arm_q={m_arm_q} must be > cell_q={m_cell_q}")
        m_go_q = _require_int(m.get("go_q"), f"{m_name}.go_q", min_value=1, max_value=0xFFFFFFFF)
        if m_go_q <= m_arm_q:
            raise CorruptProfileError(f"{m_name}.go_q={m_go_q} must be > arm_q={m_arm_q}")
        m_budget = _validate_budget(m.get("budget"), f"{m_name}.budget")
        sample = validate_sample(m.get("sample"), bounds=bounds)
        _check_budget_matches_sample(m_budget, sample, m_name)

        exp_axis, exp_dir, exp_val = expected_coord[kind]
        if sample["axis"] != exp_axis or sample["dir"] != exp_dir:
            raise CorruptProfileError(
                f"{m_name}.sample must have axis={exp_axis}, dir={exp_dir}"
            )
        if sample["sid"] != m_sid:
            raise CorruptProfileError(f"{m_name}.sample.sid must match mark sid")
        if sample["cell_q"] != m_cell_q:
            raise CorruptProfileError(f"{m_name}.sample.cell_q must match mark cell_q")

        actual_val = m_ma if exp_axis == "A" else m_mb
        other_val = m_mb if exp_axis == "A" else m_ma
        if actual_val != sample["end"]:
            raise CorruptProfileError(
                f"{m_name} active coordinate {actual_val} != sample.end {sample['end']}"
            )
        if actual_val != exp_val:
            raise CorruptProfileError(
                f"{m_name} coordinate {actual_val} != bounds {exp_val}"
            )
        if other_val != sample["other_axis_pos"]:
            raise CorruptProfileError(
                f"{m_name} other axis coordinate {other_val} != sample.other_axis_pos {sample['other_axis_pos']}"
            )

        marks[kind] = {
            "sid": m_sid,
            "epoch": m_epoch,
            "ma": m_ma,
            "mb": m_mb,
            "arm_q": m_arm_q,
            "go_q": m_go_q,
            "cell_q": m_cell_q,
            "budget": m_budget,
            "sample": sample,
        }

    if len({mark["sid"] for mark in marks.values()}) != 1:
        raise CorruptProfileError("evidence.marks must share one teaching sid")

    zero = _require_dict(ev.get("zero"), "evidence.zero")
    _reject_unknown_keys(zero, _ZERO_RECORD_KEYS, "evidence.zero")
    z_sid = _require_non_empty_str(zero.get("sid"), "evidence.zero.sid")
    if z_sid != ev_sid:
        raise CorruptProfileError("evidence.zero.sid must match evidence.sid")
    z_epoch = _extract_epoch(zero, "evidence.zero")
    z_ma = _require_int(zero.get("ma"), "evidence.zero.ma")
    z_mb = _require_int(zero.get("mb"), "evidence.zero.mb")
    z_go_q = _require_int(zero.get("go_q"), "evidence.zero.go_q", min_value=0, max_value=0xFFFFFFFF)
    if z_ma != paper_zero["zA"] or z_mb != paper_zero["zB"]:
        raise CorruptProfileError("evidence.zero coordinates do not match paper_zero")

    zero_out: dict[str, Any] = {
        "sid": z_sid,
        "epoch": z_epoch,
        "ma": z_ma,
        "mb": z_mb,
        "go_q": z_go_q,
    }
    if z_go_q == 0:
        for motion_field in ("arm_q", "cell_q", "budget", "sample"):
            if motion_field in zero and zero[motion_field] is not None:
                raise CorruptProfileError(
                    f"evidence.zero.{motion_field} is forbidden when go_q == 0"
                )
        if z_epoch != align_epoch:
            raise CorruptProfileError(
                "evidence.zero.epoch must match evidence.align.epoch when go_q == 0"
            )
        if z_ma != align_ma or z_mb != align_mb:
            raise CorruptProfileError(
                "evidence.zero coordinates must match evidence.align when go_q == 0"
            )
    else:
        z_cell_q = _require_int(zero.get("cell_q"), "evidence.zero.cell_q", min_value=1, max_value=0xFFFFFFFF)
        z_arm_q = _require_int(zero.get("arm_q"), "evidence.zero.arm_q", min_value=1, max_value=0xFFFFFFFF)
        if z_arm_q <= z_cell_q:
            raise CorruptProfileError(f"evidence.zero.arm_q={z_arm_q} must be > cell_q={z_cell_q}")
        if z_go_q <= z_arm_q:
            raise CorruptProfileError(f"evidence.zero.go_q={z_go_q} must be > arm_q={z_arm_q}")
        z_budget = _validate_budget(zero.get("budget"), "evidence.zero.budget")
        if zero.get("sample") is None:
            raise CorruptProfileError("evidence.zero.sample is required when go_q != 0")
        z_sample = validate_sample(zero.get("sample"), bounds=bounds)
        _check_budget_matches_sample(z_budget, z_sample, "evidence.zero")
        if z_sample["sid"] != z_sid:
            raise CorruptProfileError("evidence.zero.sample.sid must match zero sid")
        if z_sample["cell_q"] != z_cell_q:
            raise CorruptProfileError("evidence.zero.sample.cell_q must match zero cell_q")
        if z_sample["axis"] == "A":
            if z_ma != z_sample["end"] or z_mb != z_sample["other_axis_pos"]:
                raise CorruptProfileError("evidence.zero coordinates do not match A sample")
        else:
            if z_mb != z_sample["end"] or z_ma != z_sample["other_axis_pos"]:
                raise CorruptProfileError("evidence.zero coordinates do not match B sample")
        zero_out["arm_q"] = z_arm_q
        zero_out["cell_q"] = z_cell_q
        zero_out["budget"] = z_budget
        zero_out["sample"] = z_sample
    by_sid: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for kind, record in marks.items():
        by_sid.setdefault(record["sid"], []).append((f"evidence.marks.{kind}", record))
    by_sid.setdefault(z_sid, []).append(("evidence.zero", zero_out))

    for rec_sid, records in by_sid.items():
        last_cell_q = last_go_q = 0
        previous = (align_epoch, align_ma, align_mb) if rec_sid == align_sid else None
        for name, record in sorted(records, key=lambda item: item[1]["go_q"]):
            # A stationary ZERO already matches ALIGN and references no motion.
            if record["go_q"] == 0:
                continue
            cell_q, arm_q, go_q = record["cell_q"], record["arm_q"], record["go_q"]
            # Each ARM follows the preceding GO. The active CELL can be
            # reused, while any new CELL must also follow that GO.
            if arm_q <= last_go_q or (cell_q != last_cell_q and cell_q <= last_go_q):
                raise CorruptProfileError(f"{name} CELL/ARM/GO sequence conflicts in sid {rec_sid}")
            last_cell_q, last_go_q = cell_q, go_q

            epoch, ma, mb = record["epoch"], record["ma"], record["mb"]
            sample = record["sample"]
            start = (sample["start"], sample["other_axis_pos"])
            if sample["axis"] == "B":
                start = start[::-1]
            # The archive has no ARM epoch. Budget the sample's edges
            # separately from the approach to its ARM snapshot.
            net = sample["dir"] * (sample["end"] - sample["start"])
            peak = sample["dir"] * (sample["peak"] - sample["start"])
            sample_edges = max(2 * peak - net, net + 2 * sample["rebound"])
            if previous is None:
                # The historical ALIGN epoch is unknown, but its fixed
                # machine reference still bounds the approach to ARM.
                min_edges = abs(start[0] - align_wa) + abs(start[1] - align_wb) + sample_edges
                elapsed = epoch
            else:
                prev_epoch, prev_ma, prev_mb = previous
                min_edges = abs(start[0] - prev_ma) + abs(start[1] - prev_mb) + sample_edges
                elapsed = epoch - prev_epoch
                if (elapsed - min_edges) % 2:
                    raise CorruptProfileError(f"{name}.epoch parity disagrees with motion in sid {rec_sid}")
            if elapsed < min_edges:
                raise CorruptProfileError(
                    f"{name}.epoch allows {elapsed} edges for at least {min_edges} in sid {rec_sid}"
                )
            previous = epoch, ma, mb

    return {
        "boot": boot,
        "sid": ev_sid,
        "align": {
            "sid": align_sid,
            "epoch": align_epoch,
            "wa": align_wa,
            "wb": align_wb,
            "ma": align_ma,
            "mb": align_mb,
        },
        "marks": marks,
        "zero": zero_out,
    }


def _validate_optional_s1(
    optional_s1: Any, identity: dict[str, Any]
) -> dict[str, Any] | None:
    if optional_s1 is None:
        return None
    s1 = _require_dict(optional_s1, "optional_s1")
    _reject_unknown_keys(s1, _OPTIONAL_S1_KEYS, "optional_s1")
    s1_sha = _require_non_empty_str(s1.get("file_sha256"), "optional_s1.file_sha256")
    if not _SHA256_RE.match(s1_sha):
        raise CorruptProfileError("optional_s1.file_sha256 must be 64 lowercase hex chars")
    assembly_id = _require_non_empty_str(s1.get("assembly_id"), "optional_s1.assembly_id")
    if assembly_id != identity["assembly_id"]:
        raise CorruptProfileError(
            f"optional_s1.assembly_id={assembly_id!r} != identity.assembly_id={identity['assembly_id']!r}"
        )
    excerpt = _require_dict(s1.get("excerpt"), "optional_s1.excerpt")
    if not excerpt:
        raise CorruptProfileError("optional_s1.excerpt cannot be empty")
    try:
        commissioning_profile.validate(excerpt)
    except ValueError as exc:
        raise CorruptProfileError(f"optional_s1.excerpt failed S1 validation: {exc}") from exc
    if excerpt.get("assembly_id") != identity["assembly_id"]:
        raise CorruptProfileError("optional_s1.excerpt.assembly_id != identity.assembly_id")
    if excerpt.get("machine_id") != identity["machine_id"]:
        raise CorruptProfileError("optional_s1.excerpt.machine_id != identity.machine_id")
    return {
        "file_sha256": s1_sha,
        "assembly_id": assembly_id,
        "excerpt": deepcopy(excerpt),
    }


def _validate_v1(doc: dict[str, Any], *, require_sha256: bool = True) -> dict[str, Any]:
    """Validate an S2 travel profile document and return a normalized copy."""
    if not isinstance(doc, dict):
        raise CorruptProfileError("profile document must be a JSON object")
    _reject_unknown_keys(doc, _TOP_LEVEL_KEYS, "doc")
    _check_no_nonfinite(doc)

    schema = _require_int(doc.get("schema"), "schema")
    if schema != SCHEMA_VERSION:
        raise CorruptProfileError(f"unsupported schema={schema}, expected {SCHEMA_VERSION}")
    kind = _require_non_empty_str(doc.get("kind"), "kind")
    if kind != KIND_PLOTTER_TRAVEL:
        raise CorruptProfileError(f"unsupported kind={kind!r}, expected {KIND_PLOTTER_TRAVEL!r}")
    status = _require_non_empty_str(doc.get("status"), "status")
    if status != STATUS_COMPLETE:
        raise CorruptProfileError(f"unsupported status={status!r}, expected {STATUS_COMPLETE!r}")

    identity = _validate_identity(doc.get("identity"))
    frame = _validate_frame(doc.get("frame"))
    revision = _validate_revision(doc.get("revision"))
    bounds, paper_zero, guards = _validate_bounds_and_guards(
        doc.get("bounds"),
        doc.get("paper_zero"),
        doc.get("guards"),
    )
    evidence = _validate_evidence(doc.get("evidence"), bounds, paper_zero)

    if (
        evidence["align"]["wa"] != identity["wa"]
        or evidence["align"]["wb"] != identity["wb"]
    ):
        raise CorruptProfileError("evidence.align witness does not match identity wa/wb")

    out: dict[str, Any] = {
        "schema": schema,
        "kind": kind,
        "status": status,
        "identity": identity,
        "frame": frame,
        "revision": revision,
        "bounds": bounds,
        "paper_zero": paper_zero,
        "guards": guards,
        "evidence": evidence,
    }
    if "optional_s1" in doc and doc["optional_s1"] is not None:
        out["optional_s1"] = _validate_optional_s1(doc["optional_s1"], identity)

    if "sha256" in doc and doc["sha256"] is None:
        raise CorruptProfileError("sha256 cannot be null")

    computed_sha = compute_sha256(out)
    has_sha = "sha256" in doc
    if require_sha256 and not has_sha:
        raise CorruptProfileError("sha256 is required")
    if has_sha:
        declared_sha = _require_non_empty_str(doc.get("sha256"), "sha256")
        if not _SHA256_RE.match(declared_sha):
            raise CorruptProfileError("sha256 must be 64 lowercase hex chars")
        if declared_sha != computed_sha:
            raise CorruptProfileError("sha256 mismatch")
    out["sha256"] = computed_sha
    return out


def load_with_digest(path: str | Path | None = None) -> tuple[dict[str, Any], str]:
    """Load, parse (rejecting duplicate keys), and validate a travel profile, returning (doc, raw_sha256)."""
    target = Path(path) if path is not None else select_profile_path()
    try:
        raw_bytes = target.read_bytes()
        raw_text = raw_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CorruptProfileError(f"failed to read profile {target}: {exc}") from exc

    raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        parsed = json.loads(raw_text, object_pairs_hook=_reject_duplicate_keys)
    except CorruptProfileError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise CorruptProfileError(f"invalid JSON in {target}: {exc}") from exc

    if not isinstance(parsed, dict) or "sha256" not in parsed or parsed["sha256"] is None:
        raise CorruptProfileError("profile on disk must be a JSON object with non-null sha256")

    return validate(parsed, require_sha256=True), raw_sha256


def load(path: str | Path | None = None) -> dict[str, Any]:
    """Load, parse (rejecting duplicate keys), and validate a travel profile from disk."""
    doc, _ = load_with_digest(path)
    return doc


@contextmanager
def _file_mutex(lock_path: Path, timeout_s: float = 5.0) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_s
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    locked = False
    try:
        while True:
            try:
                if msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RevisionConflictError(f"timed out acquiring lock {lock_path}")
                time.sleep(0.01)
        yield
    finally:
        if locked:
            try:
                if msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def _atomic_write(target: Path, payload: bytes) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    finally:
        tmp_path.unlink(missing_ok=True)


def save(
    doc: dict[str, Any],
    path: str | Path | None = None,
    *,
    expected_revision: str = NEW_FILE_REVISION,
    expected_sha256: str | None = None,
    expected_raw_sha256: str | None = None,
) -> dict[str, Any]:
    """Atomically save a validated travel profile with lock-protected revision & hash checks."""
    validated = validate(doc, require_sha256=False)
    target = Path(path) if path is not None else select_profile_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.with_name(target.name + ".lock")

    with _file_mutex(lock_path):
        if target.exists():
            existing, existing_raw_sha = load_with_digest(target)
            existing_rev = existing["revision"]
            existing_sha = existing["sha256"]
            if expected_revision == NEW_FILE_REVISION:
                raise RevisionConflictError(
                    f"profile already exists with revision {existing_rev}"
                )
            if existing_rev != expected_revision:
                raise RevisionConflictError(
                    f"revision conflict: expected {expected_revision}, found {existing_rev}"
                )
            if expected_sha256 is not None and existing_sha != expected_sha256:
                raise RevisionConflictError(
                    f"content hash conflict: expected {expected_sha256}, found {existing_sha}"
                )
            if expected_raw_sha256 is not None and existing_raw_sha != expected_raw_sha256:
                raise RevisionConflictError(
                    f"raw file hash conflict: expected {expected_raw_sha256}, found {existing_raw_sha}"
                )
            if validated == existing:
                return validated
        else:
            if (
                expected_revision != NEW_FILE_REVISION
                or expected_sha256 is not None
                or expected_raw_sha256 is not None
            ):
                raise RevisionConflictError(
                    f"expected existing revision {expected_revision}, but {target} does not exist"
                )

        _atomic_write(target, canonical_json_bytes(validated))

    return validated

V2_KEYS = set("schema kind protocol uid revision created_utc assembly tool frame bounds zero guards sha256".split())
FRAME_KEYS = set("model cpr paper_sign scale_micro hard_at_w witness".split())
MARKS = ("AMIN", "AMAX", "BMIN", "BMAX", "ZERO")
KEATS_A_SPAN = 440
KEATS_B_SPAN = 500
V5_B_SPAN = 700
DEFAULT_GUARDS = (3, 3, 12, 12)
COAST_MARGIN = 2
GUARD_DIRECTIONS = (("A", -1), ("A", 1), ("B", -1), ("B", 1))
PAPER_B_TOLERANCE_COUNTS = 2


def validate_paper_zero(zero):
    """Require the paper B zero to stay near the permanent neutral witness."""
    if abs(zero[1]) > PAPER_B_TOLERANCE_COUNTS:
        raise TravelProfileError("B is off its neutral witness mark. Align B before setting paper zero.")


def guards_with_jog(guards, axis, direction, step, peak):
    """Return directional reserves with this successful JOG's measured peak."""
    index = GUARD_DIRECTIONS.index((axis, direction))
    step = _require_int(step, "step", min_value=1)
    peak = _require_int(peak, "peak", min_value=-2**31, max_value=2**31 - 1)
    reserves = [max(value, baseline) for value, baseline in
                zip(_vector(list(guards), "guards", 4, 0, 2**32 - 1), DEFAULT_GUARDS)]
    reserves[index] = max(reserves[index], max(0, peak - step) + COAST_MARGIN)
    return tuple(reserves)


def sdiff(raw, anchor):
    """Return the shortest signed displacement between uint32 counts."""
    for value in (raw, anchor):
        _require_int(value, "raw count", min_value=0, max_value=2**32 - 1)
    delta = (raw - anchor) % 2**32
    if delta == 2**31:
        raise TravelProfileError("ambiguous half-turn encoder difference")
    return delta if delta < 2**31 else delta - 2**32


def machine_counts(raw, anchor_raw):
    return sdiff(raw[0], anchor_raw[0]), sdiff(raw[1], anchor_raw[1])


def shaft_angles(machine, zero=(0, 0)):
    return (machine[0] - zero[0]) * 2, (machine[1] - zero[1]) * 360 / 1494


def inner_bounds(profile):
    lo_a, hi_a, lo_b, hi_b = profile["bounds"]
    an, ap, bn, bp = profile["guards"]
    return (lo_a + an, hi_a - ap), (lo_b + bn, hi_b - bp)


def corner(profile):
    return bool(profile and profile["frame"]["model"] == MIN_MODEL)


def measured(point, profile):
    """Snap only outlying encoder samples, never targets, to the taught edge."""
    if not corner(profile):
        return point
    return tuple(min(hi, max(lo, v)) if lo-j <= v <= hi+j else v
                 for v, (lo, hi), j in zip(point, inner_bounds(profile), JITTER))


def drawing_bounds(profile):
    """Machine-count limits for RUN, including the near-home arm branch."""
    a, (lo, hi) = inner_bounds(profile)
    if corner(profile):
        return a, (lo, hi)
    z = profile["zero"][1]
    cap = 55_000_000 * 1494 // (360 * profile["frame"]["scale_micro"][1])
    return a, (max(lo, max(0, z) - cap), min(hi, min(0, z) + cap))


def encoded_target(angles, profile):
    """Round exactly as on the wire, then enclose both neighboring counts."""
    from math import floor, isfinite
    encoded = []
    for angle, zero, cpr, (lo, hi) in zip(angles, profile["zero"], (180,1494), drawing_bounds(profile)):
        if not isfinite(angle):
            raise ValueError("Non-finite target angle.")
        value = floor(abs(angle)*1000 + .5) * (-1 if angle < 0 else 1)
        if corner(profile):
            if not lo*360/cpr - 1e-9 <= angle <= hi*360/cpr + 1e-9:
                raise ValueError("Target beyond the taught limits")
            value = min(value, hi*360000//cpr)
        n = zero*360000 + value*cpr
        if not lo*360000 <= n <= hi*360000:
            raise ValueError("Path outside inner bounds after command rounding.")
        encoded.append(value)
    return tuple(encoded)


def calibration(profile):
    from kinematics import ARM_MM, V5_ARM_MM, Calibration
    frame = profile["frame"]
    a, b = drawing_bounds(profile)
    za, zb = profile["zero"]
    bounds = (((a[0]-za)*2, (a[1]-za)*2), ((b[0]-zb)*360/1494, (b[1]-zb)*360/1494))
    # The two B limits are taught symmetrically about the arm's neutral position.
    base = -bounds[1][1]/2 if corner(profile) else 0.0
    return Calibration(*frame["paper_sign"], *(v / 1_000_000 for v in frame["scale_micro"]), bounds, base,
                       arm_mm=V5_ARM_MM if corner(profile) else ARM_MM,
                       arm_sign=1 if corner(profile) else -1)


def _vector(value, name, length, lo, hi):
    if not isinstance(value, list) or len(value) != length:
        raise CorruptProfileError(f"invalid {name} length")
    return [_require_int(entry, name, min_value=lo, max_value=hi) for entry in value]


def validate(doc, *, require_sha256=True):
    """Validate and return an independent v2 document with its canonical digest."""
    if not isinstance(doc, dict) or set(doc) - {"sha256"} != V2_KEYS - {"sha256"}:
        raise CorruptProfileError("invalid v2 fields; select a new path for an older profile")
    if (type(doc["schema"]) is not int or doc["schema"] != 2
            or doc["kind"] != "keats-plotter-travel" or doc["protocol"] != "KEATS2"):
        raise CorruptProfileError("unsupported travel profile; select a new path")
    for field, size in (("uid", 32), ("revision", 16)):
        value = _require_non_empty_str(doc[field], field)
        if not re.fullmatch(f"[0-9A-F]{{{size}}}", value) or not int(value, 16):
            raise CorruptProfileError(f"invalid {field}")
    _validate_utc(doc["created_utc"], "created_utc")
    _require_non_empty_str(doc["assembly"], "assembly")
    if doc["tool"] != "PEN":
        raise CorruptProfileError("invalid tool")
    frame = _require_dict(doc["frame"], "frame")
    if set(frame) != FRAME_KEYS or frame["model"] not in (MODEL_VERSION, MIN_MODEL):
        raise CorruptProfileError("invalid reference frame")
    if _vector(frame["cpr"], "cpr", 2, 1, 1494) != [180, 1494]:
        raise CorruptProfileError("invalid encoder resolution")
    if _vector(frame["paper_sign"], "paper_sign", 2, -1, 1) != [1, 1]:
        raise CorruptProfileError("invalid paper direction")
    _vector(frame["scale_micro"], "scale_micro", 2, 1, 10_000_000)
    witness = frame["witness"]
    if not isinstance(witness, list) or len(witness) != 2:
        raise CorruptProfileError("invalid witness labels")
    for label in witness:
        _require_non_empty_str(label, "witness")
    hard = frame["hard_at_w"]
    if hard != [None, None]:
        _vector(hard, "hard_at_w", 2, -117, 186)
    b_span = V5_B_SPAN if corner(doc) else KEATS_B_SPAN
    max_span = max(KEATS_A_SPAN, b_span)
    bounds = _vector(doc["bounds"], "bounds", 4, -max_span, max_span)
    zero = _vector(doc["zero"], "zero", 2, -max_span, max_span)
    validate_paper_zero(zero)
    guards = _vector(doc["guards"], "guards", 4, 0, max_span)
    if corner(doc):
        if (bounds[::2] != [0, 0] or zero != [0, 0] or any(guards)
                or frame["scale_micro"][1] != 1000000 or not 0 < bounds[3] <= b_span
                or bounds[1] <= 0):
            raise CorruptProfileError("Invalid minimum-origin travel")
    elif any(value < minimum for value, minimum in zip(guards, (3, 3, 4, 4))):
        raise CorruptProfileError("guard below course minimum")
    inset = int(doc["tool"] == "PEN")
    # A hard-referenced archive keeps its surveyed absolute envelope.
    if hard[0] is None:
        limits_by_axis = ((inset, KEATS_A_SPAN-inset), (0, b_span))
    else:
        limits_by_axis = ((-HARD_A_MAX+inset, -HARD_A_MIN-inset), (-58, 58))
    for i, (inner, limits) in enumerate(zip(inner_bounds(doc), limits_by_axis)):
        lo, hi = bounds[2*i:2*i+2]
        low_offset, high_offset = limits[0] - lo, limits[1] - hi
        if (low_offset > high_offset or
                (hard[i] is not None and not low_offset <= hard[i] <= high_offset)):
            raise CorruptProfileError("outer bounds exceed mechanical envelope")
        if not inner[0] <= min(0, zero[i]) <= max(0, zero[i]) <= inner[1] or inner[0] == inner[1]:
            raise CorruptProfileError("invalid inner bounds, witness, or paper zero")
    try:
        digest = compute_sha256(doc)
    except UnicodeEncodeError as exc:
        raise CorruptProfileError("invalid Unicode") from exc
    if (require_sha256 or "sha256" in doc) and doc.get("sha256") != digest:
        raise CorruptProfileError("sha256 mismatch")
    return dict(deepcopy(doc), sha256=digest)


def select_profile_path(path=None):
    """Resolve the default or explicit slot and reject unreadable existing files."""
    if path is not None:
        slot = Path(path)
        if slot.exists():
            load_with_digest(slot)
        return slot
    original = default_profile_path()
    new_slot = original.with_name("travel-profile.y-plus.json")
    if new_slot.exists():
        load_with_digest(new_slot)
        return new_slot
    for slot in (original.with_name("travel-profile.keats2.json"),
                 original.with_name("travel-profile.keats1.json"), original):
        if not slot.exists():
            continue
        try:
            load_with_digest(slot)
        except CorruptProfileError as error:
            # Keep older calibration bytes in place, including directional coast evidence.
            # Only a recognised, checksum-valid legacy file opens a fresh teaching slot.
            try:
                old = json.loads(slot.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys)
                if isinstance(old, dict) and old.get("schema") == 2:
                    if (old.get("kind") != "keats-plotter-travel" or
                            old.get("protocol") not in ("KEATS1", "KEATS2") or
                            not isinstance(old.get("frame"), dict) or
                            old["frame"].get("model") != LEGACY_MODEL_VERSION or
                            old.get("sha256") != compute_sha256(old)):
                        raise ValueError("unrecognised legacy profile")
                else:
                    _validate_v1(old)
            except (ValueError, OSError, TypeError, KeyError, AttributeError):
                raise error from None
            return new_slot
        return slot
    return original


def v5_path():
    return default_profile_path().with_name("travel-profile.v5-min.json")


TAUGHT_WITNESS = ("A minimum (four marks)", "B minimum (four marks)")


def measured_travel(doc):
    # Earlier GUIs also persisted the unmeasured 213/426 preview on REUSE.
    return corner(doc) and (doc["bounds"] != [0, 213, 0, 426]
                            or tuple(doc["frame"]["witness"]) == TAUGHT_WITNESS)


def centre_anchor(raw, doc):
    if not measured_travel(doc):
        raise ValueError("Recalibrate all four limits first.")
    return raw[0], (raw[1] - doc["bounds"][3] // 2) & 0xffffffff


def v5_default():
    # Safe command endpoints. The 426-count sweep is symmetric about B neutral.
    return build_profile("0"*31+"3", "V5", "PEN", (0,213,0,426), minimum_origin=True)


def bundled_profile():
    """Read and verify the calibration shipped alongside the application."""
    doc = load(Path(__file__).with_name("default-travel-profile.json"))
    if doc["sha256"] != "59d0077d86ab76dd1b69012abf3d273b5ef7334b0208380c7bae60c985bfeb8f":
        raise CorruptProfileError("Bundled calibration checksum mismatch")
    return doc


def preview_profile(path=None):
    slot = select_profile_path(path)
    if slot.exists():
        return load(slot)
    return bundled_profile() if path is None else None


def build_profile(uid, assembly, tool, bounds, *, zero=(0, 0), guards=DEFAULT_GUARDS,
                  paper_sign=(1, 1), scale_micro=(183260, 1000000),
                  hard_at_w=(None, None), witness=("A witness mark", "B witness mark"),
                  revision=None, created_utc=None, minimum_origin=False):
    from secrets import token_hex
    return validate({
        "schema": 2, "kind": "keats-plotter-travel", "protocol": "KEATS2",
        "uid": uid, "revision": revision or token_hex(8).upper(),
        "created_utc": created_utc or datetime.now(timezone.utc).isoformat(),
        "assembly": assembly, "tool": tool, "bounds": list(bounds),
        "zero": list(zero), "guards": [0]*4 if minimum_origin else list(guards),
        "frame": {"model": MIN_MODEL if minimum_origin else MODEL_VERSION, "cpr": [180, 1494],
                  "paper_sign": list(paper_sign), "scale_micro": list(scale_micro),
                  "hard_at_w": list(hard_at_w), "witness": list(witness)},
    }, require_sha256=False)


def bounds_from_marks(marks):
    """Convert a mapping of MARK names to raw count pairs into (anchor, bounds)."""
    anchor = tuple(marks["ZERO"]) if "ZERO" in marks else (marks["AMIN"][0], marks["BMIN"][1])
    points = [machine_counts(marks[name], anchor) for name in MARKS[:4]]
    return anchor, tuple(point[i // 2] for i, point in enumerate(points))


def edited_geometry(previous, anchor_raw, marks):
    """Update only board-captured coordinates relative to the existing witness."""
    bounds = list(previous["bounds"])
    zero = tuple(previous["zero"])
    for kind, raw in marks.items():
        position = machine_counts(raw, anchor_raw)
        if kind == "ZERO":
            validate_paper_zero(position)
            zero = position
        else:
            index = MARKS[:4].index(kind)
            bounds[index] = position[index // 2]
    return tuple(bounds), zero


def wire_payload(profile, anchor_raw):
    """Return the 20 fields echoed by OK,CFG, with absent offsets encoded as '-'."""
    profile = validate(profile)
    wa, wb = anchor_raw
    machine_counts((wa, wb), (wa, wb))
    frame = profile["frame"]
    return (profile["revision"], wa, wb, profile["tool"], *frame["paper_sign"],
            *frame["scale_micro"], *(v if v is not None else "-" for v in frame["hard_at_w"]),
            *profile["bounds"], *profile["zero"], *profile["guards"])
