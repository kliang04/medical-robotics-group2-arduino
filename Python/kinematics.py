"""V4 prismatic-rotary kinematics and bounded Cartesian path planning."""

from dataclasses import dataclass
from math import acos, atan2, ceil, cos, degrees, floor, hypot, isfinite, pi, radians, sin

ARM_MM = 50.0  # Legacy models
V5_ARM_MM = 50.0
A_MM_PER_DEG = 10.5 * pi / 180.0
TRAVEL_MM = 12.0
ARM_LIMIT_DEG = 12.0
SHAFT_LIMITS = (65.49, 12.0)
COUNTS_PER_REVOLUTION = (180, 1494)
DEGREES_PER_COUNT = tuple(360.0 / count for count in COUNTS_PER_REVOLUTION)
SETTLE_TOLERANCES_DEG = (1.0, 0.6)
MAX_SEGMENTS = 120
MAX_JOB_MS = 300_000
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

    b_start_deg: float = 0.0
    arm_mm: float = ARM_MM
    arm_sign: int = -1  # Direction from pivot to tip along A at neutral.

    @property
    def theta0(self):
        """Physical angle in radians CCW from +X at the taught tip origin."""
        return radians(90.0 - self.b_start_deg)

    def theta(self, arm_degrees):
        """The GUI and stored profiles count positive arm motion clockwise."""
        return self.theta0 - radians(arm_degrees)

    @property
    def x_offset(self):
        return self.arm_mm * sin(radians(self.b_start_deg))

    @property
    def sin_theta0(self):
        # Evaluate the complement directly from the profile. Even one ulp at
        # the workspace edge can change ceil(length / step) in the planner.
        return cos(radians(self.b_start_deg))

    def __post_init__(self):
        if self.arm_sign not in (-1, 1):
            raise ValueError("Arm direction must be +1 or -1.")
        if self.a_sign not in (-1, 1) or self.b_sign not in (-1, 1):
            raise ValueError("Installed A and B coordinate signs must each be +1 or -1.")
        for scale in (self.mm_per_a_degree, self.arm_degrees_per_b_degree, self.arm_mm):
            if not isfinite(scale) or scale <= 0:
                raise ValueError("Calibration scales must be positive and finite.")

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
    approach: bool = False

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


def paper_position(d, theta, r):
    """Ava's paper frame (mm), with the rack at x=40 and theta in radians."""
    return 40.0 + r * cos(theta), d + r * sin(theta)


def forward(angles, calibration):
    """Subtract paper_position(0, theta0, r) before rounding either position."""
    travel, arm_degrees = calibration.joints(angles)
    if arm_degrees == 0:
        return 0.0, travel
    if arm_degrees == -2 * calibration.b_start_deg:
        return -2 * calibration.x_offset, travel
    theta = calibration.theta(arm_degrees)
    base = calibration.theta0
    # The 40 mm translation cancels. Older centre-zero profiles reflect Y.
    # At centre zero evaluate cos(pi/2 - phi) directly as sin(phi).
    dx = cos(theta) - cos(base) if calibration.b_start_deg else sin(radians(arm_degrees))
    return (calibration.arm_mm * dx,
            travel + calibration.arm_sign * calibration.arm_mm * (sin(theta) - calibration.sin_theta0))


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
    if calibration.b_start_deg and x == -2 * calibration.x_offset:
        return calibration.shafts(y, -2 * calibration.b_start_deg)
    # acos selects the upper semicircle.
    ratio = (x + calibration.x_offset) / calibration.arm_mm
    theta = acos(max(-1.0, min(1.0, ratio)))
    # Both taught endpoints have the same height.
    dy = 0.0 if x == 0 else sin(theta) - calibration.sin_theta0
    travel = y - calibration.arm_sign * calibration.arm_mm * dy
    # Recover 90° - theta without cancellation at the centre of the sweep.
    gui_deg = degrees(atan2(ratio, sin(theta)))
    return calibration.shafts(travel, gui_deg - calibration.b_start_deg)


def inverse(point, calibration):
    """Use the near-home branch of the analytical inverse kinematics."""
    x, y = point
    for axis, value in (("X", x), ("Y", y)):
        if not isfinite(value):
            raise ValueError(f"{axis} must be finite.")
    max_x = calibration.arm_mm * sin(radians(55 if calibration.shaft_bounds is not None else ARM_LIMIT_DEG))
    if calibration.b_start_deg:
        span = -2 * calibration.x_offset
        if not -EPSILON <= x <= span + EPSILON:
            raise ValueError(f"X outside the workspace (0 to {span:.2f} mm).")
        angles = _inverse((min(span, max(0, x)), y), calibration)
        check_angles(angles, calibration)
        return angles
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


def plan_path(start_angles, waypoints, calibration, *, approach=False):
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
    waypoints = tuple(waypoints)
    spacing = 0.0
    if measured and 0 < len(waypoints) < MAX_SEGMENTS:
        # Reserve one rounded-up piece per leg.
        points = (current, *waypoints)
        total = sum(hypot(x-u, y-v) for (x,y),(u,v) in zip(points, points[1:]))
        spacing = total / (MAX_SEGMENTS - len(waypoints))
    for index, target in enumerate(waypoints):
        try:
            target_angles = inverse(target, calibration)
            travel = bool(approach and calibration.b_start_deg and index == 0)
            if travel and all(abs(u-v) <= tol + EPSILON for u, v, tol in
                              zip(start_angles, target_angles, SETTLE_TOLERANCES_DEG)):
                continue
            dx, dy = target[0] - current[0], target[1] - current[1]
            length = hypot(dx, dy)
            if length <= EPSILON:
                continue
            step_mm = LONG_LEG_STEP_MM if length > LONG_LEG_MM else SEGMENT_STEP_MM
            if measured and length > LONG_LEG_MM:
                step_mm = 1.5  # A 40 mm square fits the 120-slot board queue at the original speeds.
            pieces = ceil(length / max(step_mm, spacing))
            if len(segments) + pieces > MAX_SEGMENTS:
                raise ValueError("The path exceeds 120 segments. Run it in shorter sections.")
            # Check the interior travel minimum (+A arm) or maximum (-A arm).
            # Return with the pen raised along a monotone line in shaft space.
            home = calibration.b_start_deg != 0 and index == 0 and target == (0, 0)
            joint_move = home
            if dx and not home:
                slope = dy / dx
                stationary_x = -calibration.arm_sign * calibration.arm_mm * slope / hypot(1.0, slope) - calibration.x_offset
                fraction = (stationary_x - current[0]) / dx
                if 0 < fraction < 1:
                    angles = _inverse((stationary_x, current[1] + fraction * dy), calibration)
                    if travel:
                        # A chord crossing the crescent needs a pen-up detour.
                        # The joint limits form a convex rectangle.
                        joint_move = any(v < lo-EPSILON or v > hi+EPSILON
                                         for v, (lo, hi) in zip(angles, calibration.shaft_bounds))
                    elif measured:
                        check_angles(angles, calibration)
                    else:
                        _check_leg_angles(angles, target_limits, last_angles)
            # Stop at the first point even when the drawing continues straight.
            checkpoint = True
            if calibration.b_start_deg and index > 0:
                for x, y in waypoints[index+1:]:
                    ux, uy = x-target[0], y-target[1]
                    if hypot(ux, uy) > EPSILON:
                        checkpoint = (dx*ux + dy*uy <= 0 or
                                      abs(dx*uy - dy*ux) > EPSILON*length*hypot(ux,uy))
                        break
            for piece in range(1, pieces + 1):
                fraction = piece / pieces
                point = current[0] + fraction * dx, current[1] + fraction * dy
                endpoint = piece == pieces
                if joint_move:
                    angles = tuple((1-fraction)*u + fraction*v
                                   for u,v in zip(start_angles, target_angles))
                else:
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
                segments.append(Segment(angles, duration, endpoint and checkpoint, travel))
                last_angles = angles
            current = target
        except ValueError as error:
            raise WaypointError(index, str(error)) from error
    return segments
