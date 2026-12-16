"""Compare analytical and damped least-squares IK for the plotter, entirely offline."""
import argparse
import csv
from dataclasses import dataclass
from math import cos, degrees, dist, hypot, sin
from pathlib import Path
from time import perf_counter_ns

from kinematics import ARM_LIMIT_DEG, SHAFT_LIMITS, TRAVEL_MM, Calibration, forward, inverse
import travel_profile as profiles


@dataclass(frozen=True)
class Result:
    angles: tuple
    iterations: int
    error_mm: float
    status: str


TOL_MM = 1e-6
MAX_STEPS = 180  # Full V5 sweep and rack travel at 2 mm per iteration.
DAMPING = 0.05


def joint_bounds(calibration, profile=None):
    """Return continuous shaft-angle bounds in degrees, relative to the paper zero."""
    if profile is not None:
        return profiles.calibration(profile).shaft_bounds
    if calibration.shaft_bounds is not None:
        return calibration.shaft_bounds
    bounds = [(-limit, limit) for limit in SHAFT_LIMITS]
    for axis, limit in enumerate((TRAVEL_MM / calibration.mm_per_a_degree,
                                  ARM_LIMIT_DEG / calibration.arm_degrees_per_b_degree)):
        bounds[axis] = (max(bounds[axis][0], -limit), min(bounds[axis][1], limit))
    return tuple(bounds)


def clip(value, bounds):
    return min(bounds[1], max(bounds[0], value))


def dls(target, calibration, bounds):
    """Use (rack mm, arm arc-length mm) so both columns of the Jacobian are dimensionless."""
    angles = (0.0, 0.0)
    for step in range(MAX_STEPS + 1):
        x, y = forward(angles, calibration)
        ex, ey = target[0] - x, target[1] - y
        error = hypot(ex, ey)
        if error <= TOL_MM:
            return Result(angles, step, error, "ok")
        if step == MAX_STEPS:
            break
        s, phi = calibration.joints(angles)
        theta = calibration.theta(phi)
        # J(d, theta) = [[0, -r*sin(theta)], [1, r*cos(theta)]].
        # Divide column two by r for arc length and reflect legacy Y offsets.
        cross = calibration.arm_sign * cos(theta)
        diag = 1 + DAMPING ** 2
        det = diag * diag - cross * cross
        rhs2 = -sin(theta) * ex + cross * ey
        ds = (diag * ey - cross * rhs2) / det
        darc = (diag * rhs2 - cross * ey) / det
        scale = max(1.0, hypot(ds, darc) / 2.0)
        # A positive CCW arc decreases the clockwise GUI angle.
        trial = calibration.shafts(s + ds / scale, phi - degrees(darc / scale / calibration.arm_mm))
        next_angles = tuple(clip(a, bound) for a, bound in zip(trial, bounds))
        if dist(next_angles, angles) <= 1e-12:
            return Result(angles, step + 1, error, "limited")
        angles = next_angles
    return Result(angles, MAX_STEPS, error, "iteration_limit")


def analytical(target, calibration, bounds):
    try:
        angles = inverse(target, calibration)
    except ValueError:
        return Result((), 0, float("nan"), "unreachable")
    if any(abs(a - clip(a, bound)) > 1e-9 for a, bound in zip(angles, bounds)):
        return Result((), 0, float("nan"), "outside_limits")
    return Result(angles, 0, dist(forward(angles, calibration), target), "ok")


def linspace(bounds, count):
    lo, hi = bounds
    return [lo + (hi - lo) * i / (count - 1) for i in range(count)]


def compare(calibration, bounds):
    cases = [(f"grid_{i}_{j}", forward((a, b), calibration))
             for i, a in enumerate(linspace(bounds[0], 11))
             for j, b in enumerate(linspace(bounds[1], 11))]
    cases.extend([("single", (1, 1)), ("square_1", (2, 0)), ("square_2", (2, 2)),
                  ("square_3", (0, 2)), ("origin", (0, 0)), ("unreachable", (calibration.arm_mm - calibration.x_offset + 1, 0))])
    rows = []
    for label, target in cases:
        for method in (analytical, dls):
            start = perf_counter_ns()
            result = method(target, calibration, bounds)
            elapsed = (perf_counter_ns() - start) / 1000
            a, b = result.angles or ("", "")
            rows.append(dict(case=label, x_mm=target[0], y_mm=target[1], method=method.__name__,
                             status=result.status, a_deg=a, b_deg=b, iterations=result.iterations,
                             fk_residual_mm=result.error_mm if result.angles else "",
                             runtime_us=elapsed))
    return rows


def draw(rows, calibration, bounds, destination, domain):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    fig = Figure(figsize=(9, 4.7), layout="constrained")
    FigureCanvasAgg(fig)
    workspace, accuracy = fig.subplots(1, 2)
    for b in linspace(bounds[1], 25):
        points = [forward((a, b), calibration) for a in linspace(bounds[0], 35)]
        workspace.plot(*zip(*points), color="#90aabc", linewidth=0.7)
    for a in linspace(bounds[0], 25):
        points = [forward((a, b), calibration) for b in linspace(bounds[1], 45)]
        workspace.plot(*zip(*points), color="#90aabc", linewidth=0.7)
    examples = [r for r in rows if r["method"] == "analytical" and r["status"] == "ok"
                and not r["case"].startswith("grid")]
    workspace.scatter([r["x_mm"] for r in examples], [r["y_mm"] for r in examples],
                      label="Reachable demo targets", color="#9e4500", s=20)
    workspace.set(xlabel="Paper X (mm)", ylabel="Paper Y (mm)", title=f"Workspace · {domain}", aspect="equal")
    workspace.legend(fontsize=8)
    for method, color in (("analytical", "#205880"), ("dls", "#a54c10")):
        selected = [r for r in rows if r["case"].startswith("grid") and r["method"] == method]
        accuracy.scatter([i for i, r in enumerate(selected) if r["status"] == "ok"],
                         [r["fk_residual_mm"] for r in selected if r["status"] == "ok"],
                         s=10, label=f"{method} ({sum(r['status'] == 'ok' for r in selected)}/{len(selected)})",
                         color=color)
    accuracy.axhline(TOL_MM, color="gray", linestyle=":", label="Solver tolerance")
    accuracy.set(xlabel="Target index", ylabel="FK residual (mm)", title="Reachable target grid")
    accuracy.legend(fontsize=8)
    fig.savefig(destination, dpi=180)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--travel-profile", type=Path, help="Use this validated v2 profile and its guarded work area.")
    parser.add_argument("--output", type=Path, required=True, help="Directory for comparison.csv and workspace.png.")
    parser.add_argument("--csv-only", action="store_true", help="Run without Matplotlib.")
    args = parser.parse_args()
    profile = profiles.load(args.travel_profile) if args.travel_profile else None
    if profile is not None and profile.get("schema") != 2:
        parser.error("A KEATS v2 travel profile is required.")
    calibration = profiles.calibration(profile) if profile else Calibration(1, 1)
    bounds = joint_bounds(calibration, profile)
    rows = compare(calibration, bounds)
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "comparison.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    if not args.csv_only:
        try:
            draw(rows, calibration, bounds, args.output / "workspace.png", "site profile" if profile else "nominal")
        except ModuleNotFoundError as exc:
            if exc.name == "matplotlib":
                parser.exit(1, "CSV saved. Install matplotlib for plots, or request --csv-only.\n")
            raise
    for method in ("analytical", "dls"):
        grid = [r for r in rows if r["method"] == method and r["case"].startswith("grid")]
        solved = [r for r in grid if r["status"] == "ok"]
        errors = [r["fk_residual_mm"] for r in solved]
        print(f"{method}: reachable grid {len(solved)}/{len(grid)}, "
              f"maximum solved FK residual {max(errors, default=float('nan')):.5g} mm")


if __name__ == "__main__":
    main()
