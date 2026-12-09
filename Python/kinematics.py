"""Redone V3 kinematics and bounded Cartesian path planning."""

from dataclasses import dataclass
from math import asin, ceil, cos, degrees, floor, hypot, isfinite, pi, radians, sin

ARM_MM = 50.0
A_MM_PER_DEG = 10.5 * pi / 180.0
TRAVEL_MM = 12.0
ARM_LIMIT_DEG = 12.0
SHAFT_LIMITS = (65.49, 12.0)
COUNTS_PER_REVOLUTION = (180, 1494)
DEGREES_PER_COUNT = tuple(360.0 / count for count in COUNTS_PER_REVOLUTION)
SETTLE_TOLERANCES_DEG = (1.0, 0.6)
MAX_SEGMENTS = 120
MAX_JOB_MS = 120_000
MAX_SEGMENT_MS = 10_000
SEGMENT_STEP_MM = 0.75
# The larger square and its approach fit the controller queue at this spacing.
LONG_LEG_MM = 10.0
LONG_LEG_STEP_MM = 0.8
# Timing used by the host's ideal estimate. See PlotterController.ino.
CONTROL_TICK_MS = 5
CHECKPOINT_SETTLE_MS = 150
EPSILON = 1e-9


@dataclass(frozen=True)
class Calibration:
    a_sign: int
    b_sign: int
    mm_per_a_degree: float = A_MM_PER_DEG
    arm_degrees_per_b_degree: float = 1.0
    shaft_bounds: tuple[tuple[float, float], tuple[float, float]] | None = None

    def __post_init__(self):
        if self.a_sign not in (-1, 1) or self.b_sign not in (-1, 1):
            raise ValueError("Installed A and B coordinate signs must each be +1 or -1.")
        for scale in (self.mm_per_a_degree, self.arm_degrees_per_b_degree):
            if not isfinite(scale) or scale <= 0:
                raise ValueError("Both calibration scales must be positive and finite.")

    def joints(self, angles):
        a, b = angles
        return (self.a_sign * a * self.mm_per_a_degree,
                self.b_sign * b * self.arm_degrees_per_b_degree)

    def shafts(self, travel, arm_degrees):
        return (self.a_sign * travel / self.mm_per_a_degree,
                self.b_sign * arm_degrees / self.arm_degrees_per_b_degree)


@dataclass(frozen=True)
class Segment:
    angles: tuple[float, float]
    duration_ms: int
    endpoint: bool = True

    def command(self):
        a, b = self.angles
        return f"ADD,{a:.6f},{b:.6f},{self.duration_ms},{int(self.endpoint)}"


def angles_from_counts(counts):
    """Convert x2 encoder counts relative to manual zero to shaft degrees."""
    return tuple(count * step for count, step in zip(counts, DEGREES_PER_COUNT))


def measured_start_limit(axis, target_limit):
    """Include encoder readings that can settle at the target boundary."""
    step = DEGREES_PER_COUNT[axis]
    boundary_count = floor((target_limit + SETTLE_TOLERANCES_DEG[axis] + EPSILON) / step)
    return max(target_limit, boundary_count * step)


def forward(angles, calibration):
    """Estimate paper X and Y in mm, with the manually referenced tip at (0, 0)."""
    travel, arm_degrees = calibration.joints(angles)
    theta = radians(arm_degrees)
    return ARM_MM * sin(theta), travel + ARM_MM * (1 - cos(theta))


def check_angles(angles, calibration):
    if calibration.shaft_bounds is not None:
        for angle, (lo, hi) in zip(angles, calibration.shaft_bounds):
            if not isfinite(angle) or not lo - EPSILON <= angle <= hi + EPSILON:
                raise ValueError("Path outside inner bounds of the measured workspace.")
        return
    a, b = angles
    if not isfinite(b) or abs(b) > SHAFT_LIMITS[1] + EPSILON:
        raise ValueError(f"X requires a B shaft angle outside ±{SHAFT_LIMITS[1]:g}°.")
    if not isfinite(a) or abs(a) > SHAFT_LIMITS[0] + EPSILON:
        raise ValueError(f"Y requires an A shaft angle outside ±{SHAFT_LIMITS[0]:g}°.")
    travel, arm = calibration.joints(angles)
    if abs(arm) > ARM_LIMIT_DEG + EPSILON:
        raise ValueError(f"X requires arm rotation outside ±{ARM_LIMIT_DEG:g}°.")
    if abs(travel) > TRAVEL_MM + EPSILON:
        raise ValueError(f"Y requires rack travel outside ±{TRAVEL_MM:g} mm.")


def _inverse(point, calibration):
    x, y = point
    theta = asin(x / ARM_MM)
    travel = y - ARM_MM * (1 - cos(theta))
    return calibration.shafts(travel, degrees(theta))


def inverse(point, calibration):
    """Use the near-home branch of the analytical inverse kinematics."""
    x, y = point
    for axis, value in (("X", x), ("Y", y)):
        if not isfinite(value):
            raise ValueError(f"{axis} must be finite.")
    max_x = ARM_MM * sin(radians(55 if calibration.shaft_bounds is not None else ARM_LIMIT_DEG))
    if abs(x) > max_x + EPSILON:
        raise ValueError(f"X is outside the model workspace (±{max_x:.2f} mm).")
    angles = _inverse((min(max(x, -max_x), max_x), y), calibration)
    check_angles(angles, calibration)
    return angles


def _check_leg_angles(angles, target_limits, previous_angles):
    for angle, limit, previous in zip(angles, target_limits, previous_angles):
        if angle < min(-limit, previous) - EPSILON or angle > max(limit, previous) + EPSILON:
            raise ValueError("A straight leg exceeds the travel envelope. "
                             "At a measured boundary, first move inward.")


class WaypointError(ValueError):
    """Planning failed on the leg ending at the indexed target."""

    def __init__(self, index, reason):
        super().__init__(reason)
        self.index = index


def plan_path(start_angles, waypoints, calibration):
    """Validate straight XY legs before any serial commands are sent."""
    measured = calibration.shaft_bounds is not None
    if measured:
        check_angles(start_angles, calibration)
    else:
        joint_limits = (TRAVEL_MM / calibration.mm_per_a_degree,
                        ARM_LIMIT_DEG / calibration.arm_degrees_per_b_degree)
        target_limits = tuple(min(joint, shaft) for joint, shaft in zip(joint_limits, SHAFT_LIMITS))
        for axis, (angle, limit) in enumerate(zip(start_angles, target_limits)):
            if not isfinite(angle) or abs(angle) > measured_start_limit(axis, limit) + EPSILON:
                raise ValueError("A measured shaft angle exceeds the reachable boundary.")
    current = forward(start_angles, calibration)
    last_angles = start_angles
    segments = []
    elapsed = 0
    for index, target in enumerate(waypoints):
        try:
            target_angles = inverse(target, calibration)
            dx, dy = target[0] - current[0], target[1] - current[1]
            length = hypot(dx, dy)
            if length <= EPSILON:
                continue
            step_mm = LONG_LEG_STEP_MM if length > LONG_LEG_MM else SEGMENT_STEP_MM
            if measured and length > LONG_LEG_MM:
                step_mm = 1.5  # A 40 mm square fits the 120-slot board queue at the original speeds.
            pieces = ceil(length / step_mm)
            if len(segments) + pieces > MAX_SEGMENTS:
                raise ValueError("The path exceeds 120 segments. Run it in shorter sections.")
            # For the near-home branch, travel along an XY leg is concave. Check
            # its interior maximum as well as the sampled endpoint positions.
            if dx:
                slope = dy / dx
                stationary_x = ARM_MM * slope / hypot(1.0, slope)
                fraction = (stationary_x - current[0]) / dx
                if 0 < fraction < 1:
                    angles = _inverse((stationary_x, current[1] + fraction * dy), calibration)
                    if measured:
                        check_angles(angles, calibration)
                    else:
                        _check_leg_angles(angles, target_limits, last_angles)
            for piece in range(1, pieces + 1):
                fraction = piece / pieces
                point = current[0] + fraction * dx, current[1] + fraction * dy
                endpoint = piece == pieces
                angles = target_angles if endpoint else _inverse(point, calibration)
                if measured:
                    check_angles(angles, calibration)
                else:
                    _check_leg_angles(angles, target_limits, last_angles)
                a, b = (abs(goal - previous) for goal, previous in zip(angles, last_angles))
                # Commanded speeds in this initial profile, pending bench tuning.
                duration = ceil(1000 * max(0.1, length / pieces / 2, a / 8, b / 4))
                elapsed += duration
                if duration > MAX_SEGMENT_MS or elapsed > MAX_JOB_MS:
                    raise ValueError("The path exceeds the controller timing limits.")
                segments.append(Segment(angles, duration, endpoint))
                last_angles = angles
            current = target
        except ValueError as error:
            raise WaypointError(index, str(error)) from error
    return segments
