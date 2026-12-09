"""Persistence and validation for midspan commissioning evidence."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Any

SCHEMA_VERSION = 1
KIND_MIDSPAN_EVIDENCE = "midspan-evidence"
STATUS_DRAFT = "draft"

_SID_RE = re.compile(r"^[0-9A-F]{8}$")
_VALID_AXES = ("A", "B")
_VALID_DIRS = (1, -1)
_VALID_TRIGGERS = ("STEP", "TIMER", "STOP", "FAULT", "LINK")
_STABLE_TRIGGERS = ("STEP", "TIMER")
_VALID_STATUSES = ("STABLE", "TRUNCATED")
_BOUNDS_LIMITS = (-8, 8, -18, 18)  # (alo_min, ahi_max, blo_min, bhi_max)
_AXIS_LIMITS = {
    "A": {"pwm": (1, 80), "ms": (1, 35), "step": (1, 2), "reserve_min": 3},
    "B": {"pwm": (1, 80), "ms": (1, 45), "step": (1, 6), "reserve_min": 4},
}
_REQUIRED_TOP_KEYS = (
    "schema",
    "kind",
    "status",
    "machine_id",
    "assembly_id",
    "datum_a",
    "datum_b",
    "sessions",
)
_REQUIRED_SESSION_KEYS = ("sid", "utc", "bounds", "alignment", "samples")
_REQUIRED_SAMPLE_KEYS = (
    "n",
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
)
_SAMPLE_TELEMETRY_KEYS = ("start", "trip", "off", "peak", "rebound", "end", "off_us")


def default_profile_path() -> Path:
    """Return the default S1 commissioning profile path."""
    local_appdata = os.environ.get("LOCALAPPDATA")
    base = Path(local_appdata) if local_appdata else (Path.home() / "AppData" / "Local")
    return base / "7MRI0060" / "Plotter" / "commissioning.json"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_non_empty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _require_int(value: Any, name: str, *, min_value: int | None = None) -> int:
    if not _is_int(value):
        raise ValueError(f"{name} must be an integer")
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}")
    return value


def _check_no_nonfinite(value: Any, path: str = "doc") -> None:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{path} contains non-finite float")
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_no_nonfinite(item, f"{path}.{key}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _check_no_nonfinite(item, f"{path}[{idx}]")


def _validate_utc(value: Any, prefix: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{prefix}.utc must be a non-empty ISO8601 UTC string")
    iso_text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(iso_text)
    except ValueError as exc:
        raise ValueError(f"{prefix}.utc is not valid ISO8601") from exc
    if dt.tzinfo is None or dt.utcoffset() != timezone.utc.utcoffset(dt):
        raise ValueError(f"{prefix}.utc must have UTC timezone")


def _validate_bounds(bounds: Any, prefix: str) -> tuple[int, int, int, int]:
    if not isinstance(bounds, list) or len(bounds) != 4:
        raise ValueError(f"{prefix}.bounds must be a 4-integer list")
    alo, ahi, blo, bhi = (
        _require_int(bounds[0], f"{prefix}.bounds[0]"),
        _require_int(bounds[1], f"{prefix}.bounds[1]"),
        _require_int(bounds[2], f"{prefix}.bounds[2]"),
        _require_int(bounds[3], f"{prefix}.bounds[3]"),
    )
    alo_min, ahi_max, blo_min, bhi_max = _BOUNDS_LIMITS
    if not (alo <= 0 <= ahi):
        raise ValueError(f"{prefix}.bounds A range must be ordered and include 0")
    if not (alo_min <= alo and ahi <= ahi_max):
        raise ValueError(f"{prefix}.bounds A range must be within [{alo_min}, {ahi_max}]")
    if not (blo <= 0 <= bhi):
        raise ValueError(f"{prefix}.bounds B range must be ordered and include 0")
    if not (blo_min <= blo and bhi <= bhi_max):
        raise ValueError(f"{prefix}.bounds B range must be within [{blo_min}, {bhi_max}]")
    return alo, ahi, blo, bhi


def _validate_alignment(
    alignment: Any, prefix: str, bounds: tuple[int, int, int, int]
) -> None:
    if alignment is None:
        return
    if not isinstance(alignment, list) or len(alignment) != 2:
        raise ValueError(f"{prefix}.alignment must be null or a 2-integer list")
    la = _require_int(alignment[0], f"{prefix}.alignment[0]")
    lb = _require_int(alignment[1], f"{prefix}.alignment[1]")
    alo, ahi, blo, bhi = bounds
    if not (alo <= la <= ahi):
        raise ValueError(f"{prefix}.alignment[0]={la} must be within A bounds [{alo}, {ahi}]")
    if not (blo <= lb <= bhi):
        raise ValueError(f"{prefix}.alignment[1]={lb} must be within B bounds [{blo}, {bhi}]")


def _validate_sample(
    sample: Any,
    prefix: str,
    sid: str,
    bounds: tuple[int, int, int, int],
    seen_n: set[int],
    seen_sid_n: set[tuple[str, int]],
) -> None:
    if not isinstance(sample, dict):
        raise ValueError(f"{prefix} must be an object")
    for key in _REQUIRED_SAMPLE_KEYS:
        if key not in sample:
            raise ValueError(f"{prefix}.{key} is required")

    n = _require_int(sample["n"], f"{prefix}.n", min_value=1)
    if n in seen_n:
        raise ValueError(f"{prefix}.n={n} is duplicated")
    if (sid, n) in seen_sid_n:
        raise ValueError(f"{prefix} (sid={sid}, n={n}) is duplicated across sessions")
    seen_n.add(n)
    seen_sid_n.add((sid, n))

    axis = sample["axis"]
    if axis not in _VALID_AXES:
        raise ValueError(f"{prefix}.axis must be 'A' or 'B'")
    direction = sample["dir"]
    if not _is_int(direction) or direction not in _VALID_DIRS:
        raise ValueError(f"{prefix}.dir must be 1 or -1")

    limits = _AXIS_LIMITS[axis]
    pwm = _require_int(sample["pwm"], f"{prefix}.pwm", min_value=limits["pwm"][0])
    if pwm > limits["pwm"][1]:
        raise ValueError(f"{prefix}.pwm={pwm} exceeds {axis} limit {limits['pwm'][1]}")
    ms = _require_int(sample["ms"], f"{prefix}.ms", min_value=limits["ms"][0])
    if ms > limits["ms"][1]:
        raise ValueError(f"{prefix}.ms={ms} exceeds {axis} limit {limits['ms'][1]}")
    step = _require_int(sample["step"], f"{prefix}.step", min_value=limits["step"][0])
    if step > limits["step"][1]:
        raise ValueError(f"{prefix}.step={step} exceeds {axis} limit {limits['step'][1]}")
    reserve = _require_int(
        sample["reserve"], f"{prefix}.reserve", min_value=limits["reserve_min"]
    )

    alo, ahi, blo, bhi = bounds
    axis_lo, axis_hi = (alo, ahi) if axis == "A" else (blo, bhi)
    if step + reserve > axis_hi - axis_lo:
        raise ValueError(
            f"{prefix} step+reserve ({step + reserve}) exceeds {axis} window span [{axis_lo}, {axis_hi}]"
        )

    trigger = sample["trigger"]
    if trigger not in _VALID_TRIGGERS:
        raise ValueError(f"{prefix}.trigger is invalid")
    status = sample["status"]
    if status not in _VALID_STATUSES:
        raise ValueError(f"{prefix}.status must be 'STABLE' or 'TRUNCATED'")
    if status == "STABLE" and trigger not in _STABLE_TRIGGERS:
        raise ValueError(
            f"{prefix}.trigger={trigger!r} is not allowed when status is 'STABLE'"
        )

    allow_null = status == "TRUNCATED"
    telemetry: dict[str, int | None] = {}
    for key in _SAMPLE_TELEMETRY_KEYS:
        val = sample[key]
        if val is None:
            if not allow_null:
                raise ValueError(f"{prefix}.{key} cannot be null when status is STABLE")
            telemetry[key] = None
            continue
        min_val = 0 if key in ("rebound", "off_us") else None
        telemetry[key] = _require_int(val, f"{prefix}.{key}", min_value=min_val)

    for pos_key in ("start", "trip", "off", "peak", "end"):
        pos_val = telemetry[pos_key]
        if pos_val is not None and not (axis_lo <= pos_val <= axis_hi):
            raise ValueError(
                f"{prefix}.{pos_key}={pos_val} must be within {axis} bounds [{axis_lo}, {axis_hi}]"
            )

    start = telemetry["start"]
    trip = telemetry["trip"]
    off = telemetry["off"]
    peak = telemetry["peak"]
    rebound = telemetry["rebound"]
    end = telemetry["end"]

    if start is not None and trip is not None and direction * (trip - start) < 0:
        raise ValueError(f"{prefix} trip={trip} moves opposite to dir={direction} from start={start}")
    if trigger == "STEP" and start is not None and trip is not None and direction * (trip - start) < step:
        raise ValueError(
            f"{prefix} STEP-triggered sample requires dir*(trip-start)>={step} (got {direction * (trip - start)})"
        )
    if start is not None and off is not None and direction * (off - start) < 0:
        raise ValueError(f"{prefix} off={off} moves opposite to dir={direction} from start={start}")
    if off is not None and peak is not None and direction * (peak - off) < 0:
        raise ValueError(f"{prefix} peak={peak} moves opposite to dir={direction} from off={off}")
    if peak is not None and end is not None:
        if direction * (peak - end) < 0:
            raise ValueError(
                f"{prefix} end={end} exceeds peak={peak} in dir={direction}"
            )
        if rebound is not None:
            min_rebound = direction * (peak - end)
            if rebound < min_rebound:
                raise ValueError(
                    f"{prefix} rebound={rebound} is less than dir*(peak-end)={min_rebound}"
                )

    if status == "STABLE":
        if direction * (trip - start) < 1:
            raise ValueError(
                f"{prefix} STABLE sample requires positive forward trip from start={start} (trip={trip}, dir={direction})"
            )
        if direction * (peak - start) < 1:
            raise ValueError(
                f"{prefix} STABLE sample requires positive forward peak from start={start} (peak={peak}, dir={direction})"
            )
        if direction * (off - trip) < 0:
            raise ValueError(
                f"{prefix} STABLE sample requires off={off} not behind trip={trip} in dir={direction}"
            )


def _validate_session(
    session: Any,
    idx: int,
    seen_sids: set[str],
    seen_sid_n: set[tuple[str, int]],
) -> None:
    prefix = f"sessions[{idx}]"
    if not isinstance(session, dict):
        raise ValueError(f"{prefix} must be an object")
    for key in _REQUIRED_SESSION_KEYS:
        if key not in session:
            raise ValueError(f"{prefix}.{key} is required")

    sid = session["sid"]
    if not isinstance(sid, str) or not _SID_RE.fullmatch(sid):
        raise ValueError(f"{prefix}.sid must be an 8-character uppercase hex string")
    if sid in seen_sids:
        raise ValueError(f"{prefix}.sid={sid} is duplicated across sessions")
    seen_sids.add(sid)

    _validate_utc(session["utc"], prefix)
    bounds = _validate_bounds(session["bounds"], prefix)
    _validate_alignment(session["alignment"], prefix, bounds)

    samples = session["samples"]
    if not isinstance(samples, list):
        raise ValueError(f"{prefix}.samples must be a list")
    seen_n: set[int] = set()
    for s_idx, sample in enumerate(samples):
        _validate_sample(sample, f"{prefix}.samples[{s_idx}]", sid, bounds, seen_n, seen_sid_n)


def validate(doc: dict[str, Any]) -> None:
    """Validate a midspan commissioning evidence document; raise ValueError if invalid."""
    if not isinstance(doc, dict):
        raise ValueError("document must be a dict")
    _check_no_nonfinite(doc)

    for key in _REQUIRED_TOP_KEYS:
        if key not in doc:
            raise ValueError(f"{key} is required")

    schema = _require_int(doc["schema"], "schema")
    if schema != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema version: {schema}")
    if doc["kind"] != KIND_MIDSPAN_EVIDENCE:
        raise ValueError(f"kind must be {KIND_MIDSPAN_EVIDENCE!r}")
    if doc["status"] != STATUS_DRAFT:
        raise ValueError(f"status must be {STATUS_DRAFT!r}")

    _require_non_empty_str(doc["machine_id"], "machine_id")
    _require_non_empty_str(doc["assembly_id"], "assembly_id")
    _require_non_empty_str(doc["datum_a"], "datum_a")
    _require_non_empty_str(doc["datum_b"], "datum_b")

    sessions = doc["sessions"]
    if not isinstance(sessions, list):
        raise ValueError("sessions must be a list")
    seen_sids: set[str] = set()
    seen_sid_n: set[tuple[str, int]] = set()
    for idx, session in enumerate(sessions):
        _validate_session(session, idx, seen_sids, seen_sid_n)


def _reject_nonfinite_constant(constant: str) -> Any:
    raise ValueError(f"non-finite JSON constant {constant!r} is not allowed")


def load(path: str | os.PathLike[str] | None = None) -> dict[str, Any] | None:
    """Load and validate a commissioning profile; return None if the file does not exist."""
    target = Path(path) if path is not None else default_profile_path()
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    doc = json.loads(raw, parse_constant=_reject_nonfinite_constant)
    validate(doc)
    return doc


def save(doc: dict[str, Any], path: str | os.PathLike[str] | None = None) -> None:
    """Validate and atomically write a commissioning profile as UTF-8 JSON."""
    validate(doc)
    payload = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    target = Path(path) if path is not None else default_profile_path()
    if target.exists():
        load(target)
    target.parent.mkdir(parents=True, exist_ok=True)

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=".commissioning_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = handle.name
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
