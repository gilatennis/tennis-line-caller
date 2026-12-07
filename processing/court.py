"""Tennis court geometry shared by calibration, in/out calling and drawing.

Coordinates: X sideline-to-sideline, Z baseline-to-baseline, metres, origin at
court centre. Boundaries are line outer edges; on the line = IN.
"""
import itertools
import math

SINGLES_HALF_WIDTH = 4.115
DOUBLES_HALF_WIDTH = 5.485
HALF_LENGTH = 11.885
SERVICE_LINE_Z = 6.4
EPS = 1e-6

_S, _D, _L, _SV = SINGLES_HALF_WIDTH, DOUBLES_HALF_WIDTH, HALF_LENGTH, SERVICE_LINE_Z

LINES = {
    "baseline_near": ((-_D, _L), (_D, _L)),
    "baseline_far": ((-_D, -_L), (_D, -_L)),
    "service_near": ((-_S, _SV), (_S, _SV)),
    "service_far": ((-_S, -_SV), (_S, -_SV)),
    "centre_service": ((0.0, -_SV), (0.0, _SV)),
    "doubles_left": ((_D, -_L), (_D, _L)),
    "doubles_right": ((-_D, -_L), (-_D, _L)),
    "singles_left": ((_S, -_L), (_S, _L)),
    "singles_right": ((-_S, -_L), (-_S, _L)),
}


def _intersect(seg_a, seg_b):
    (x1, z1), (x2, z2) = seg_a
    (x3, z3), (x4, z4) = seg_b
    d1x, d1z = x2 - x1, z2 - z1
    d2x, d2z = x4 - x3, z4 - z3
    denom = d1x * d2z - d1z * d2x
    if abs(denom) < 1e-12:
        return None
    t = ((x3 - x1) * d2z - (z3 - z1) * d2x) / denom
    u = ((x3 - x1) * d1z - (z3 - z1) * d1x) / denom
    if -EPS <= t <= 1 + EPS and -EPS <= u <= 1 + EPS:
        return (round(x1 + t * d1x + 0.0, 3) + 0.0, round(z1 + t * d1z + 0.0, 3) + 0.0)
    return None


def _key_points():
    pts = {}
    for a, b in itertools.combinations(sorted(LINES), 2):
        p = _intersect(LINES[a], LINES[b])
        if p is not None:
            pts[f"{a}/{b}"] = p
    return pts


KEY_POINTS = _key_points()


MODES = ("singles", "doubles")


def half_width(mode="singles"):
    """Half-width of the in-play court for a match mode (sideline outer edge)."""
    if mode == "singles":
        return SINGLES_HALF_WIDTH
    if mode == "doubles":
        return DOUBLES_HALF_WIDTH
    raise ValueError(f"bad mode {mode!r}, expected one of {MODES}")


def is_in(x, z, mode="singles"):
    return abs(x) <= half_width(mode) + EPS and abs(z) <= HALF_LENGTH + EPS


def signed_distance(x, z, mode="singles"):
    """Distance to the in-play court boundary for the mode: negative inside, positive outside."""
    dx = abs(x) - half_width(mode)
    dz = abs(z) - HALF_LENGTH
    if dx <= 0 and dz <= 0:
        return max(dx, dz)
    return math.hypot(max(dx, 0.0), max(dz, 0.0))


def half_of_camera(camera_id):
    return "near" if camera_id < 3 else "far"
