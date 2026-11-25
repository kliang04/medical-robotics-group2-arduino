"""Redone V3 kinematics and bounded Cartesian path planning."""

from dataclasses import dataclass
from math import asin, ceil, cos, degrees, hypot, isfinite, pi, radians, sin

ARM_MM = 50.0
A_MM_PER_DEG = 10.5 * pi / 180.0
TRAVEL_MM = 5.0
ARM_LIMIT_DEG = 5.0
SHAFT_LIMITS = (27.29, 5.0)
MAX_SEGMENTS = 120
MAX_JOB_MS = 120_000
MAX_SEGMENT_MS = 10_000
EPSILON = 1e-9


@dataclass(frozen=True)
class Calibration:
    a_sign: int
    b_sign: int
    mm_per_a_degree: float = A_MM_PER_DEG
    arm_degrees_per_b_degree: float = 1.0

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

    def command(self):
        a, b = self.angles
        return f"ADD,{a:.6f},{b:.6f},{self.duration_ms}"


def forward(angles, calibration):
    """Estimate paper X and Y in mm, with the manually referenced tip at (0, 0)."""
    travel, arm_degrees = calibration.joints(angles)
    theta = radians(arm_degrees)
    return ARM_MM * sin(theta), travel + ARM_MM * (1 - cos(theta))


def check_angles(angles, calibration):
    for angle, limit in zip(angles, SHAFT_LIMITS):
        if not isfinite(angle) or abs(angle) > limit + EPSILON:
            raise ValueError("A required shaft angle exceeds the firmware target limit.")
    travel, arm = calibration.joints(angles)
    if abs(travel) > TRAVEL_MM + EPSILON or abs(arm) > ARM_LIMIT_DEG + EPSILON:
        raise ValueError("A point requires more than ±5 mm travel or ±5° arm rotation.")


def inverse(point, calibration):
    """Use the near-home branch of the analytical inverse kinematics."""
    x, y = point
    max_x = ARM_MM * sin(radians(ARM_LIMIT_DEG))
    if not isfinite(x) or not isfinite(y) or abs(x) > max_x + EPSILON:
        raise ValueError("X is outside the initial workspace (±4.36 mm).")
    x = min(max(x, -max_x), max_x)
    theta = asin(x / ARM_MM)
    travel = y - ARM_MM * (1 - cos(theta))
    angles = calibration.shafts(travel, degrees(theta))
    check_angles(angles, calibration)
    return angles


def plan_path(start_angles, waypoints, calibration):
    """Validate straight XY legs before any serial commands are sent."""
    check_angles(start_angles, calibration)
    current = forward(start_angles, calibration)
    last_angles = start_angles
    segments = []
    elapsed = 0
    for target in waypoints:
        inverse(target, calibration)
        dx, dy = target[0] - current[0], target[1] - current[1]
        length = hypot(dx, dy)
        if length <= EPSILON:
            continue
        pieces = ceil(length / 0.75)
        if len(segments) + pieces > MAX_SEGMENTS:
            raise ValueError("The path exceeds 120 segments. Run it in shorter sections.")
        # For the near-home branch, travel along an XY leg is concave. Check
        # its interior maximum as well as the sampled endpoint positions.
        if dx:
            slope = dy / dx
            stationary_x = ARM_MM * slope / hypot(1.0, slope)
            fraction = (stationary_x - current[0]) / dx
            if 0 < fraction < 1:
                inverse((stationary_x, current[1] + fraction * dy), calibration)
        for piece in range(1, pieces + 1):
            fraction = piece / pieces
            point = current[0] + fraction * dx, current[1] + fraction * dy
            angles = inverse(point, calibration)
            a, b = (abs(goal - previous) for goal, previous in zip(angles, last_angles))
            # Commanded speeds in this initial profile, pending bench tuning.
            duration = ceil(1000 * max(0.1, length / pieces / 2, a / 8, b / 4))
            elapsed += duration
            if duration > MAX_SEGMENT_MS or elapsed > MAX_JOB_MS:
                raise ValueError("The path exceeds the controller timing limits.")
            segments.append(Segment(angles, duration))
            last_angles = angles
        current = target
    return segments
