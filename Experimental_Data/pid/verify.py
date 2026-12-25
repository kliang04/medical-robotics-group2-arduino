"""Check the supplied results from saved samples using independent calculations."""
from collections import Counter
import argparse
import csv
import math
from pathlib import Path
from statistics import fmean

if not __debug__:
    raise SystemExit("Run without -O so validation remains enabled.")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("folder", type=Path, nargs="?", default=Path(__file__).resolve().parent)
ROOT = parser.parse_args().folder


def load(name):
    with (ROOT / name).open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def close(value, expected, tolerance=1e-9):
    assert math.isclose(float(value), expected, rel_tol=0, abs_tol=tolerance), (value, expected)


data = load("measured_samples.csv")
summary = load("measured_summary.csv")
sources = load("measured_sources.csv")
assert len(data) == 2925 and len(summary) == 14 and len(sources) == 7
assert len({(s["run_id"], s["sample_n"]) for s in data}) == 2920
assert {r["window"] for r in sources} == {r["window"] for r in data}
assert {(r["window"], r["axis"]) for r in summary} == {
    (r["window"], axis) for r in sources for axis in ("A", "B")
}
for source in sources:
    window = [s for s in data if s["window"] == source["window"]]
    assert {s["run_id"] for s in window} == {source["run_id"]}
    assert [int(s["sample_n"]) for s in window] == list(range(
        int(source["sample_n_first"]), int(source["sample_n_last"]) + 1))
    assert all(int(a["board_ms"]) < int(b["board_ms"]) for a, b in zip(window, window[1:]))
for row in summary:
    samples = [s for s in data if s["window"] == row["window"]]
    axis = row["axis"].lower()
    assert len(samples) == int(row["n"])
    errors = [float(s[f"actual_{axis}_deg"]) - float(s[f"target_{axis}_deg"]) for s in samples]
    close(row["span_s"], (int(samples[-1]["board_ms"]) - int(samples[0]["board_ms"]))/1000)
    close(row["rms_deg"], math.sqrt(fmean(e*e for e in errors)))
    close(row["peak_abs_deg"], max(map(abs, errors)))
    close(row["last_error_deg"], errors[-1])

pwm = load("measured_pwm_distribution.csv")
expected_nonzero = {
    ("Square","A",78):298, ("Square","A",135):24, ("Square","B",60):52,
    ("Polyline","A",78):115, ("Polyline","A",135):5, ("Polyline","B",60):15,
    ("Polyline hold","A",78):1, ("Tracking STOP","A",78):38, ("Long polyline hold","A",78):30,
}
observed_nonzero = {(p["window"],p["axis"],int(p["magnitude_pwm"])):int(p["frames"])
                    for p in pwm if int(p["magnitude_pwm"])}
assert observed_nonzero == expected_nonzero
for window, axis in {(p["window"],p["axis"]) for p in pwm}:
    observed = {int(p["magnitude_pwm"]):int(p["frames"]) for p in pwm
                if p["window"]==window and p["axis"]==axis}
    assert observed == Counter(abs(int(s[f"pwm_{axis.lower()}"])) for s in data if s["window"]==window)

samples = load("offline_samples.csv")
summary = load("offline_summary.csv")
assert len(summary) == 6 and len(samples) == 4806
for row in summary:
    axis, variant = row["axis"], row["variant"]
    trace = [s for s in samples if (s["axis"],s["variant"]) == (axis,variant)]
    assert len(trace) == 801
    close(trace[0]["model_angle_deg"],float(row["start_deg"]))
    target = float(row["target_deg"])
    errors = [float(s["feedback_deg"])-target for s in trace]
    close(row["rms_deg"], math.sqrt(fmean(e*e for e in errors)))
    close(row["peak_abs_deg"], max(map(abs,errors)))
    close(row["overshoot_deg"], max(0.,max(errors)))
    close(row["tail_mean_deg"], fmean(errors[-101:]))
    close(row["tail_pp_deg"], max(errors[-101:])-min(errors[-101:]))
    band = 2.10 if axis=="A" else .60
    arrivals = [i for i in range(len(trace)-100) if all(abs(e)<=band+1e-10 for e in errors[i:])]
    close(row["settle_s"], float(trace[arrivals[0]]["t_s"]))
    eig = [complex(s.strip("()")) for s in row["ideal_poles"].split()]
    close(row["ideal_rho"], max(map(abs,eig)))
    assert all(abs(z)<1 for z in eig)

counts = {(r["axis"],r["variant"]):int(r["in_band_with_dwell"])
          for r in load("offline_sensitivity_summary.csv")}
assert list(counts.values()) == [54,54,54,43,42,44]
assert len(load("offline_sensitivity.csv")) == 324
assert len(load("ideal_pole_crossings.csv")) == 36
print("Verified 14 measured summaries, sampled PWM counts, six nominal responses and grid counts.")
