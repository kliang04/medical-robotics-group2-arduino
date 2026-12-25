"""Run with Python 3.9+ to check the published CSVs, read-only, using the standard library."""
import csv
import math
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW, SUMMARY = ROOT / "raw", ROOT / "summary"
XY = ("plan_x_mm", "plan_y_mm", "actual_x_mm", "actual_y_mm")
PRIMARY = {"Square": "Drawing command", "Custom": "Drawing command",
           "Point": "Point move", "Return to zero": "Return to zero", "Dry run": "Dry run"}
GROUP = ("Cohort", "Config", "Type", "Experiment")
OUTCOMES = ("DONE", "STOP", "Unknown")
PLANAR, ENDPOINT = "Planar RMS (mm)", "Endpoint error (mm)"


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def require(test, label):
    if not test:
        raise ValueError(label)


def compare(actual, expected, label):
    if isinstance(actual, float):
        ok = bool(expected) and math.isclose(actual, float(expected), rel_tol=1e-11, abs_tol=1e-12)
    else:
        ok = str(actual) == expected
    require(ok, f"{label}: computed {actual!r}, CSV has {expected!r}")


def phase_for(row, plans, kind):
    # Only RUN-mode samples enter this function.
    if kind == "Return to zero":
        return kind
    plan = plans.get(row["seg_i"])
    if plan is None:
        return "Unknown segment"
    if plan["reason"]:
        return {"RETURN_TO_ZERO": "Return to zero", "APPROACH": "Approach"}.get(
            plan["reason"], "Unknown segment")
    return PRIMARY.get(kind, "Unknown segment")


def planar_rms(rows):
    errors = []
    for row in rows:
        if all(row[c] for c in XY):
            x, y, fx, fy = (float(row[c]) for c in XY)
            if all(math.isfinite(v) for v in (x, y, fx, fy)):
                errors.append((fx - x) ** 2 + (fy - y) ** 2)
    return len(errors), math.sqrt(math.fsum(errors) / len(errors)) if errors else ""


def verify_run(info, phase_table):
    uid, kind = info["run_id"], info["Type"]
    compare(uid + ".csv", info["source_file"], uid)
    rows = read(RAW / (uid + ".csv"))
    require(all(r["Config"] == info["Config"] and r["experiment"] == info["Experiment"]
                for r in rows), uid + " configuration or experiment")
    plans = {r["seg_i"]: r for r in rows if r["row_kind"] == "PLAN"}
    samples = [r for r in rows if r["row_kind"] == "SAMPLE"]
    events = [r for r in rows if r["row_kind"] == "EVENT"]
    runs = [r for r in samples if r["mode"] == "RUN"]
    terminal = [r for r in events if r["event"] in ("DONE", "STOP")]
    # A run counts once. Its last terminal event determines the outcome.
    outcome = terminal[-1]["event"] if terminal else "Unknown"
    reasons = " | ".join(dict.fromkeys(r["reason"] for r in terminal if r["reason"]))
    fields = {"PLAN rows": sum(r["row_kind"] == "PLAN" for r in rows),
              "SAMPLE rows": len(samples), "RUN rows": len(runs), "Outcome": outcome,
              "Terminal reason": reasons, "Terminal rows": len(terminal),
              "Gap events": sum(r["event"] == "GAP" for r in events),
              "Include in run counts": "Yes"}
    for name, value in fields.items():
        compare(value, info[name], f"{uid} {name}")
    require(len(rows) == len(plans) + len(samples) + len(events), uid + " row kinds or PLAN keys")
    # No missing or repeated sample indices occur within any published run.
    require(all(r["sample_n"] and r["board_ms"] for r in samples)
            and len({int(r["sample_n"]) for r in samples}) == len(samples), uid + " sample keys")
    phases = defaultdict(list)
    for r in runs:
        phases[phase_for(r, plans, kind)].append(r)
    for phase, subset in phases.items():
        record = phase_table.pop((uid, phase))
        valid, rms = planar_rms(subset)
        for name, value in (("Observed n", len(subset)), ("Valid X-Y n", valid),
                            ("Outcome", outcome), (PLANAR, rms)):
            compare(value, record[name], f"{uid} {phase} {name}")
    main = phases.get(PRIMARY[kind], [])
    compare(PRIMARY[kind] if main else "", info["Phase"], uid + " primary phase")
    rms = planar_rms(main)[1]
    compare(rms, info[PLANAR], f"{uid} {PLANAR}")
    endpoint = ""
    if outcome == "DONE" and kind in ("Point", "Return to zero") and main:
        goal, last = list(plans.values())[-1], main[-1]
        endpoint = math.hypot(float(last["actual_x_mm"]) - float(goal["plan_x_mm"]),
                              float(last["actual_y_mm"]) - float(goal["plan_y_mm"]))
    compare(endpoint, info[ENDPOINT], f"{uid} {ENDPOINT}")
    return outcome, len(rows), {PLANAR: rms, ENDPOINT: endpoint, "Observed n": len(main)}


def verify_checks(metrics, totals):
    checks = read(SUMMARY / "checks.csv")
    require(len(checks) == len({(c["run_id"], c["Metric"]) for c in checks}) == 11,
            "Expected 11 distinct checks")
    for c in checks:
        uid, name = c["run_id"], c["Metric"]
        if uid:
            actual = metrics[uid][name]
            n = metrics[uid]["Observed n"]
            compare(n, c["Observed n"], uid + " sample count")
            if c["Reference n"]:
                compare(n, c["Reference n"], uid + " reference count")
            passed = abs(actual - float(c["Reference"])) < 0.00011
        else:
            cohort, kind, status = name.split()
            require(cohort == "S4–S5", name)
            actual = totals[kind, status]
            passed = actual == int(c["Reference"])
        compare(actual, c["Recomputed"], f"{uid} {name}")
        require(passed and c["Check"] == "PASS", f"{uid} {name} reference")
        print(f"PASS {uid or 'total'} {name} = {actual:.8g}")


def main():
    inventory = read(SUMMARY / "run_inventory.csv")
    ids = [f"R{i:03d}" for i in range(1, 94)]
    require([r["run_id"] for r in inventory] == ids, "Run inventory IDs")
    require(sorted(p.stem for p in RAW.glob("*.csv")) == ids, "Raw file IDs")
    phases = read(SUMMARY / "phase_metrics.csv")
    remaining = {(p["run_id"], p["Phase"]): p for p in phases}
    require(len(remaining) == len(phases), "Duplicate phase")
    grouped, totals, outcomes = defaultdict(Counter), Counter(), Counter()
    metrics, row_count = {}, 0
    for info in inventory:
        outcome, count, values = verify_run(info, remaining)
        row_count += count
        metrics[info["run_id"]] = values
        outcomes[outcome] += 1
        grouped[tuple(info[c] for c in GROUP)][outcome] += 1
        if info["Cohort"] in ("S4", "S5"):
            totals[info["Type"], outcome] += 1
    require(not remaining, "Unused phase rows")
    groups = read(SUMMARY / "grouped_counts.csv")
    for row in groups:
        key = tuple(row[c] for c in GROUP)
        counts = grouped.pop(key)
        for outcome in OUTCOMES:
            compare(counts[outcome], row[outcome], f"{key} {outcome}")
        compare(sum(counts.values()), row["Total"], f"{key} Total")
    require(not grouped, "Missing grouped counts")
    verify_checks(metrics, totals)
    print(f"Verified {len(ids)} runs ({outcomes['DONE']} DONE, {outcomes['STOP']} STOP), "
          f"{row_count} raw rows, {len(groups)} groups and {len(phases)} phase rows.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, csv.Error) as error:
        raise SystemExit(f"Verification failed: {error}")
