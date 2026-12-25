"""Reproduce the offline V4 IK comparison from the checksum-pinned release."""
import argparse
import csv
import hashlib
import importlib
from io import BytesIO
import json
import math
import random
import statistics
import sys
import tempfile
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile


RELEASE_SHA = "5e372c41a4e0a0ba38fbfc1a19026d0243ad40492e64ec3b8a1668b4668ac0ea"
ROOT = "Group2_Plotter_V4_Final_50mm/"
MODULES = ["kinematics", "compare_ik", "travel_profile", "commissioning_profile"]
ERROR_MM = 1e-6
JOINT_EPS_DEG = 1e-9
GEOMETRY_EPS_MM = 1e-10
ORDER_SEED = 114
REPEATS = 21
WARMUPS = 3


@dataclass(frozen=True)
class Case:
    name: str
    group: str
    profile: str
    target: tuple
    reachable: bool
    witness: tuple | None = None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def geometry(angles, bounds):
    """Independent model. Shaft degrees enter the centre-referenced sine/cosine."""
    a, b = angles
    alpha = math.radians(bounds[1][1] / 2)
    beta = math.radians(b) - alpha
    return (50 * (math.sin(beta) + math.sin(alpha)),
            0.183260 * a + 50 * (math.cos(beta) - math.cos(alpha)))


def workspace(x, bounds):
    alpha = math.radians(bounds[1][1] / 2)
    width = 100 * math.sin(alpha)
    if not -GEOMETRY_EPS_MM <= x <= width + GEOMETRY_EPS_MM:
        return None
    u = min(1, max(-1, x / 50 - math.sin(alpha)))
    floor = 50 * (math.sqrt(1 - u * u) - math.cos(alpha))
    return floor, floor + 0.183260 * bounds[0][1]


def contains(pt, bounds):
    interval = workspace(pt[0], bounds)
    return interval is not None and interval[0] - GEOMETRY_EPS_MM <= pt[1] <= interval[1] + GEOMETRY_EPS_MM


def paper_origin(bounds):
    alpha = math.radians(bounds[1][1] / 2)
    return 40 - 50 * math.sin(alpha), 50 * math.cos(alpha)


def rectangle_check(profile, bounds):
    """Analytic area under the clipped upper arc over the target rectangle."""
    ox, oy = paper_origin(bounds)
    rack = .183260 * bounds[0][1]
    xmin, xmax = max(1, ox), min(79, 80 - ox)
    threshold = 129 - rack

    def primitive(x):
        z = x - 40
        return (z * math.sqrt(2500 - z * z) + 2500 * math.asin(z / 50)) / 2

    crossing = math.sqrt(2500 - threshold ** 2) if 0 < threshold < 50 else 0
    a, b = max(xmin, 40 - crossing), min(xmax, 40 + crossing)
    area = (rack - 51) * (xmax - xmin) + primitive(xmax) - primitive(xmin)
    if b > a:
        area -= primitive(b) - primitive(a) - threshold * (b - a)
    area = min(78**2, area)
    return dict(profile=profile, gui_origin_X_mm=ox, gui_origin_Y_mm=oy,
                reference_X_mm=40, reference_Y_mm=50, a_travel_mm=rack,
                b_half_sweep_deg=bounds[1][1] / 2, x_span_mm=80 - 2 * ox,
                min_top_over_target_mm=rack + math.sqrt(2500 - 39**2),
                max_top_over_target_mm=rack + 50, target_area_mm2=78**2,
                covered_area_mm2=area, covered_percent=100 * area / 78**2)


def targets(models, kinematics, native):
    bounds = models["preview"].shaft_bounds
    cases = []
    fk_deltas = []
    for i, a in enumerate(native.linspace(bounds[0], 11)):
        for j, b in enumerate(native.linspace(bounds[1], 11)):
            q = (a, b)
            pt = geometry(q, bounds)
            fk_deltas.append(math.dist(pt, kinematics.forward(q, models["preview"])))
            cases.append(Case(f"grid_{i}_{j}", "joint_grid", "preview", pt, True, q))
    for profile in ("preview", "demo_geometry"):
        paper_bounds = models[profile].shaft_bounds
        ox, oy = paper_origin(paper_bounds)
        group = "paper_preview" if profile == "preview" else "paper_demo"
        for i in range(11):
            for j in range(11):
                pt = (1 + 78 * i / 10 - ox, 51 + 78 * j / 10 - oy)
                cases.append(Case(f"{group}_{i}_{j}", group, profile, pt, contains(pt, paper_bounds)))
    xmax = 100 * math.sin(math.radians(bounds[1][1] / 2))
    floor, ceiling = workspace(xmax / 2, bounds)
    for name, pt in {
        "demo_1_1": (1, 1), "demo_2_0": (2, 0), "demo_2_2": (2, 2),
        "demo_0_2": (0, 2), "demo_origin": (0, 0), "demo_outside": (xmax + 1, 0),
        "curved_A_min": (xmax / 2, floor), "curved_A_max": (xmax / 2, ceiling),
        "A_inside": (xmax / 2, floor + .05), "A_outside": (xmax / 2, floor - .05),
        "B_inside": (xmax - .05, 30), "B_outside": (xmax + .05, 30),
        "B_subtolerance_outside": (xmax + .5e-6, 0),
        "B_supertolerance_outside": (xmax + 2e-6, 0),
    }.items():
        cases.append(Case(name, "edge_demo", "preview", pt, contains(pt, bounds)))
    wide = models["wide_synthetic"].shaft_bounds
    for name, q, dx in [
        ("wide_left", (0., 0.), 0.), ("wide_right", (110., wide[1][1]), 0.),
        ("wide_near_right", (110., wide[1][1] - .1), 0.),
        ("wide_left_upper", (wide[0][1], 0.), 0.),
        ("wide_right_outside", (110., wide[1][1]), .05),
    ]:
        pt = geometry(q, wide)
        pt = (pt[0] + dx, pt[1])
        cases.append(Case(name, "stress", "wide_synthetic", pt, contains(pt, wide), q if dx == 0 else None))
    assert len(cases) == 382 and max(fk_deltas) < 1e-10
    assert all(c.reachable == contains(c.target, models[c.profile].shaft_bounds) for c in cases)
    return cases, max(fk_deltas)


def analyse(cases, models, native, kin, profiles):
    def solve_inverse(pt, model):
        try:
            return kin.inverse(pt, model)
        except ValueError:
            return ()

    jobs = []
    for case in cases:
        model = models[case.profile]
        jobs.extend([(case, "Analytical", solve_inverse, (case.target, model)),
                     (case, "DLS", native.dls, (case.target, model, model.shaft_bounds))])
    ids = list(range(len(cases)))
    random.Random(ORDER_SEED).shuffle(ids)
    rng = random.Random(ORDER_SEED + 1)
    latency = [[] for _ in jobs]
    for cycle in range(-WARMUPS, REPEATS):
        rng.shuffle(ids)
        for position, index in enumerate(ids):
            start_job = 2 * index
            for offset in ((0, 1) if (cycle + position) % 2 == 0 else (1, 0)):
                entry = start_job + offset
                _, _, fn, args = jobs[entry]
                before = time.perf_counter_ns()
                fn(*args)
                elapsed_ns = time.perf_counter_ns() - before
                if cycle >= 0:
                    latency[entry].append(elapsed_ns / 1000)

    rows = []
    samples = []
    for (case, method, fn, args), times in zip(jobs, latency):
        model = models[case.profile]
        bounds = model.shaft_bounds
        result = fn(*args)
        if method == "Analytical":
            released = native.analytical(case.target, model, bounds)
            q, steps, status = result, released.iterations, released.status
            assert q == released.angles
        else:
            q, steps, status = result.angles, result.iterations, result.status
        finite = bool(q) and all(math.isfinite(v) for v in q)
        within = finite and all(lo - JOINT_EPS_DEG <= v <= hi + JOINT_EPS_DEG
                                for v, (lo, hi) in zip(q, bounds))
        edge_eps = 1e-9
        terminal_bounds = " ".join(tag for angle, (lo, hi), axis in zip(q, bounds, "AB")
                                   for tag, edge in ((axis + "-", lo), (axis + "+", hi))
                                   if abs(angle - edge) <= edge_eps)
        xy = geometry(q, bounds) if finite else ("", "")
        ox, oy = paper_origin(bounds)
        error = math.dist(xy, case.target) if finite else ""
        if finite:
            assert math.dist(xy, kin.forward(q, model)) < 1e-10
        accepted = within and error <= ERROR_MM
        if case.reachable:
            outcome = "solved" if accepted else "missed"
        else:
            outcome = "false_accept" if accepted else "correct_reject"
        row = dict(case=case.name, group=case.group, profile=case.profile,
                   target_x_mm=case.target[0], target_y_mm=case.target[1],
                   target_paper_X_mm=case.target[0] + ox, target_paper_Y_mm=case.target[1] + oy,
                   reachable=int(case.reachable), method=method,
                   witness_a_deg=(case.witness or ("", ""))[0], witness_b_deg=(case.witness or ("", ""))[1],
                   a_deg=(q or ("", ""))[0], b_deg=(q or ("", ""))[1],
                   fk_x_mm=xy[0], fk_y_mm=xy[1], residual_mm=error, in_limits=int(within),
                   native_status=status, iterations=steps, terminal_bounds=terminal_bounds,
                   outcome=outcome, median_us=statistics.median(times), p95_us=quantile(times, .95))
        if not q and method == "Analytical":
            try:
                kin.inverse(case.target, model)
            except ValueError as exc:
                row["solver_detail"] = str(exc)
        else:
            row["solver_detail"] = ""
        row["command_rounding_mm"] = ""
        row["nearest_count_mm"] = ""
        if accepted:
            document = make_profile(profiles, case.profile)
            wire = tuple(v / 1000 for v in profiles.encoded_target(q, document))
            nearest = tuple(round(v / tick) * tick for v, tick in zip(q, kin.DEGREES_PER_COUNT))
            row["command_rounding_mm"] = math.dist(geometry(wire, bounds), case.target)
            row["nearest_count_mm"] = math.dist(geometry(nearest, bounds), case.target)
        rows.append(row)
        samples.extend(dict(case=case.name, method=method, repeat=i, solve_us=v)
                       for i, v in enumerate(times, 1))
    return rows, samples


def make_profile(profiles, name):
    if name == "preview":
        return profiles.v5_default()
    a, b = (282, 586) if name == "demo_geometry" else (213, 700)
    return profiles.build_profile("A" * 32, "V5", "PEN", (0, a, 0, b), minimum_origin=True)


def quantile(values, p):
    s = sorted(values)
    index = p * (len(s) - 1)
    i = int(index)
    return s[i] + (s[math.ceil(index)] - s[i]) * (index - i)


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def summarize(rows, samples):
    times = defaultdict(list)
    for entry in samples:
        times[(entry["case"], entry["method"])].append(entry["solve_us"])
    groups = defaultdict(list)
    for row in rows:
        groups[(row["group"], row["method"], row["reachable"])].append(row)
    summary = []
    for (group, method, reachable), selected in groups.items():
        counts = Counter(r["outcome"] for r in selected)
        errors = [r for r in selected if isinstance(r["residual_mm"], float)]
        solved = [r for r in selected if r["outcome"] == "solved"]
        peak = max(errors, key=lambda r: r["residual_mm"], default=None)
        solve_times = [value for r in selected for value in times[r["case"], method]]
        native_counts = Counter(r["native_status"] for r in selected)
        summary.append(dict(group=group, method=method, reachable=reachable, n=len(selected),
                            **{key: counts[key] for key in ("solved", "missed", "correct_reject", "false_accept")},
                            native_statuses=dict(sorted(native_counts.items())),
                            solved_residual_median_mm=median_or_blank([r["residual_mm"] for r in solved]),
                            solved_residual_p95_mm=quantile([r["residual_mm"] for r in solved], .95) if solved else "",
                            solved_residual_max_mm=max((r["residual_mm"] for r in solved), default=""),
                            max_returned_residual_mm=peak["residual_mm"] if peak else "",
                            max_returned_residual_case=peak["case"] if peak else "",
                            iterations_median=statistics.median(r["iterations"] for r in selected),
                            iterations_p95=quantile([r["iterations"] for r in selected], .95),
                            iterations_max=max(r["iterations"] for r in selected),
                            solve_us_median=statistics.median(solve_times), solve_us_p95=quantile(solve_times, .95)))
    return summary


def median_or_blank(values):
    return statistics.median(values) if values else ""


def main():
    if not __debug__:
        raise SystemExit("Run without -O so validation remains enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path, help="v4-final-centre release ZIP")
    parser.add_argument("--output", required=True, type=Path, help="A new directory for four CSVs")
    args = parser.parse_args()
    archive = args.release.read_bytes()
    if digest(archive) != RELEASE_SHA:
        parser.error(f"Release ZIP SHA-256 mismatch. Expected {RELEASE_SHA}")
    args.output.mkdir(parents=True, exist_ok=False)
    sys.dont_write_bytecode = True
    with tempfile.TemporaryDirectory(dir=args.output, prefix="v4-source-") as tmp:
        folder = Path(tmp).resolve()
        with ZipFile(BytesIO(archive)) as z:
            for module in MODULES:
                (folder / f"{module}.py").write_bytes(z.read(ROOT + f"Python/{module}.py"))
        sys.path.insert(0, str(folder))
        native = importlib.import_module("compare_ik")
        kin = importlib.import_module("kinematics")
        profiles = importlib.import_module("travel_profile")
        models = {name: profiles.calibration(make_profile(profiles, name))
                  for name in ("preview", "demo_geometry", "wide_synthetic")}
        count_spans = {"preview": (213, 426), "demo_geometry": (282, 586), "wide_synthetic": (213, 700)}
        for name, model in models.items():
            na, nb = count_spans[name]
            assert model.shaft_bounds[0] == (0, 2 * na)
            assert model.shaft_bounds[1][0] == 0
            assert model.arm_mm == 50 and model.arm_sign == model.a_sign == model.b_sign == 1
            assert model.mm_per_a_degree == .183260 and model.arm_degrees_per_b_degree == 1
            assert model.b_start_deg == -model.shaft_bounds[1][1] / 2
            assert native.joint_bounds(model, make_profile(profiles, name)) == model.shaft_bounds
            assert model.shaft_bounds[1][1] == nb * 360 / 1494
        assert native.TOL_MM == ERROR_MM and native.DAMPING == .05 and native.MAX_STEPS == 180
        cases, _ = targets(models, kin, native)
        rows, samples = analyse(cases, models, native, kin, profiles)
    assert len(rows) == 764 and len(samples) == len(rows) * REPEATS
    assert all(int(r["iterations"]) <= 180 for r in rows)
    summary = summarize(rows, samples)
    write_csv(args.output / "points.csv", rows)
    write_csv(args.output / "timings.csv", samples)
    write_csv(args.output / "summary.csv",
              [dict(r, native_statuses=json.dumps(r["native_statuses"])) for r in summary])
    write_csv(args.output / "coverage.csv",
              [rectangle_check(name, models[name].shaft_bounds) for name in ("preview", "demo_geometry")])


if __name__ == "__main__":
    main()
