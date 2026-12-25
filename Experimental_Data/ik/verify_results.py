"""Independently check the packaged CSV evidence without loading the release."""
import argparse
import csv
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median


def read(folder, name):
    with (folder / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def main():
    if not __debug__:
        raise SystemExit("Run without -O so validation remains enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    points = read(args.folder, "points.csv")
    timings = read(args.folder, "timings.csv")
    summaries = read(args.folder, "summary.csv")
    coverages = read(args.folder, "coverage.csv")
    keys = Counter((r["case"], r["method"]) for r in points)
    assert len(keys) == len(points) == 764 and set(keys.values()) == {1}
    assert len(timings) == 16044
    assert len(summaries) == 16 and len(coverages) == 2
    assert {(t["case"], t["method"], int(t["repeat"])) for t in timings} == {
        (case, method, repeat) for case, method in keys for repeat in range(1, 22)
    }
    times = defaultdict(list)
    for t in timings:
        times[t["case"], t["method"]].append(float(t["solve_us"]))
    assert set(times) == set(keys)
    assert all(len(group) == 21 and min(group) > 0 for group in times.values())
    checks = Counter()
    models = {"preview": (213, 426), "demo_geometry": (282, 586), "wide_synthetic": (213, 700)}
    for p in points:
        na, nb = models[p["profile"]]
        alpha = nb * math.pi / 1494
        x, y = float(p["target_paper_X_mm"]), float(p["target_paper_Y_mm"])
        direction_x = (x - 40) / 50
        reachable = abs(direction_x) <= math.sin(alpha) + 2e-12
        if reachable:
            rack = y - 50 * math.sqrt(1 - direction_x**2)
            reachable = -1e-10 <= rack <= .366520 * na + 1e-10
        assert reachable == bool(int(p["reachable"]))
        accepted = False
        if p["a_deg"]:
            a, b = float(p["a_deg"]), float(p["b_deg"])
            theta = math.pi / 2 + alpha - math.radians(b)
            tip = 40 + 50 * math.cos(theta), .183260 * a + 50 * math.sin(theta)
            error = math.dist((x, y), tip)
            assert abs(error - float(p["residual_mm"])) < 1e-10
            allowed = -1e-9 <= a <= na * 2 + 1e-9 and -1e-9 <= b <= nb * 360 / 1494 + 1e-9
            assert allowed == bool(int(p["in_limits"]))
            accepted = allowed and error <= 1e-6
        if reachable:
            expected = "solved" if accepted else "missed"
        else:
            expected = "false_accept" if accepted else "correct_reject"
        assert expected == p["outcome"]
        assert median(times[p["case"], p["method"]]) == float(p["median_us"])
        assert sorted(times[p["case"], p["method"]])[19] == float(p["p95_us"])
        checks[p["group"], p["method"], p["reachable"], expected] += 1

    assert {(s["group"], s["method"], s["reachable"]) for s in summaries} == {
        key[:3] for key in checks
    }
    for summary in summaries:
        group = summary["group"], summary["method"], summary["reachable"]
        assert int(summary["n"]) == sum(n for k, n in checks.items() if k[:3] == group)
        for outcome in ("solved", "missed", "correct_reject", "false_accept"):
            assert int(summary[outcome]) == checks[group + (outcome,)]
    assert {r["profile"] for r in coverages} == {"preview", "demo_geometry"}
    for row in coverages:
        height = float(row["a_travel_mm"])
        half_width = float(row["x_span_mm"]) / 2
        bins = 30000
        dx = 78 / bins
        overlap = 0.0
        for i in range(bins):
            x = 1 + (i + .5) * dx
            if abs(x - 40) <= half_width:
                y = math.sqrt(2500 - (x - 40)**2)
                overlap += max(0, min(129, y + height) - max(51, y)) * dx
        assert abs(overlap - float(row["covered_area_mm2"])) < 1e-4
    print("Validated 764 point rows, 16,044 timing records and both coverage areas.")
    print("Solved by method", Counter(p["method"] for p in points if p["outcome"] == "solved"))
    print("Correct rejects by method:", Counter(p["method"] for p in points if p["outcome"] == "correct_reject"))
    print("Outside target accepted:", [p["case"] for p in points if p["outcome"] == "false_accept"])
    grid_in_paper = sum(p["group"] == "joint_grid" and p["method"] == "DLS" and
                        1 <= float(p["target_paper_X_mm"]) <= 79 and
                        51 <= float(p["target_paper_Y_mm"]) <= 129 for p in points)
    print("Original joint-grid points lying in the 78 mm target rectangle:", grid_in_paper)
    for method in ("Analytical", "DLS"):
        group = [p for p in points if p["method"] == method and p["outcome"] == "solved"]
        extrema = {col: max((float(p[col]), p["case"]) for p in group)
                   for col in ("residual_mm", "command_rounding_mm", "nearest_count_mm")}
        print(method, extrema)


if __name__ == "__main__":
    main()
