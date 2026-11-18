"""Group 2 CAD kinematics in the continuous branch near the v8 manual zero."""

import math

TIP_OFFSET_X_MM = 0.3
SLIDE_OFFSET_Y_MM = 6.797774795
PEN_ARM_MM = 50.0
PINION_RADIUS_MM = 10.5
SLIDE_LIMIT_MM = 5.0
PEN_ARM_LIMIT_DEG = 5.0


def forward_kinematics_group2(slide_mm, arm_deg):
    theta = math.radians(arm_deg)
    return (
        TIP_OFFSET_X_MM + PEN_ARM_MM * math.sin(theta),
        SLIDE_OFFSET_Y_MM + slide_mm - PEN_ARM_MM * math.cos(theta),
    )


def inverse_kinematics_group2(x_mm, y_mm):
    """Solve within the CAD initial-test rectangle, with no live I/O."""
    if not math.isfinite(x_mm) or not math.isfinite(y_mm):
        raise ValueError("Target coordinates must be finite.")
    sine_theta = (x_mm - TIP_OFFSET_X_MM) / PEN_ARM_MM
    tolerance = 1e-10
    allowable_sine = math.sin(math.radians(PEN_ARM_LIMIT_DEG))
    if abs(sine_theta) > allowable_sine + tolerance:
        raise ValueError("Target is outside the CAD initial-test angle range.")
    theta = math.asin(sine_theta)
    slide = y_mm - SLIDE_OFFSET_Y_MM + PEN_ARM_MM * math.cos(theta)
    if abs(slide) > SLIDE_LIMIT_MM + tolerance:
        raise ValueError("Target is outside the CAD initial-test slide range.")
    return slide, math.degrees(theta)


def nominal_shaft_angles(slide_mm, arm_deg):
    """Use positive-sign CAD assumptions for simulated angle transport only."""
    return math.degrees(slide_mm / PINION_RADIUS_MM), arm_deg


def nominal_actuator_feedback(shaft_a_deg, shaft_b_deg):
    """Convert mock angles using the same geometric assumption."""
    return PINION_RADIUS_MM * math.radians(shaft_a_deg), shaft_b_deg
