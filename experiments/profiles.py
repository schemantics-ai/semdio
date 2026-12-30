"""Reusable local CAD artwork. Geometry uses Y up and sheet offsets use Y down."""

from math import atan, degrees, sqrt
from sys import float_info


def _finite(value):
    return type(value) in (int, float) and abs(value) <= float_info.max


def _halves(w, h):
    if not (_finite(w) and _finite(h) and w / 2 > 0 and h / 2 > 0):
        raise ValueError("Expected positive finite profile dimensions")
    return w / 2, h / 2


def _cap(a, b, head):
    # a = chord half-width, b = vessel half-height, s = cap sagitta.
    s = min(a, b) / 2 if head is None else head
    if not (_finite(s) and 0 < s <= min(a, b)):
        raise ValueError(
            "Head rise must be positive and at most half the width and height"
        )
    radius = a * (a / s / 2) + s / 2
    angle = degrees(2 * atan(s / a))
    if not _finite(radius) or radius <= 0 or 270 + angle == 270 or b - s == b:
        raise ValueError("Unrepresentable head geometry")
    return s, radius, angle


def vessel_offset(w, h, head, x, side):
    """Return an [x, y] contact on the circular cap, relative to sheet center of the vessel."""
    a, b = _halves(w, h)
    s, r, _ = _cap(a, b, head)
    if side not in ("top", "bottom") or not _finite(x) or abs(x) > a:
        raise ValueError("Expected top or bottom and an x on the cap")
    # R - sqrt(R² - x²), rationalized to avoid cancellation near the crown.
    t = abs(x) / r
    drop = s if abs(x) == a else abs(x) * t / (1 + sqrt((1 - t) * (1 + t)))
    y = b - drop
    return [x, -y if side == "top" else y]


def geometry(profile, w, h, head=None):
    """Return fresh JSON primitives centered at the origin. Only vessel accepts head."""
    a, b = _halves(w, h)
    if profile == "vessel":
        s, r, angle = _cap(a, b, head)
        shoulder = b - s
        result = [
            ["arc", [0, b - r], r, 90 - angle, 90 + angle],
            ["arc", [0, r - b], r, 270 - angle, 270 + angle],
        ]
        if shoulder:
            result.extend(["line", [x, -shoulder], [x, shoulder]] for x in (-a, a))
        return result
    if head is not None:
        raise ValueError("Only vessel uses head")
    if profile == "circle":
        if a != b:
            raise ValueError("Circle requires equal width and height")
        return [["circle", [0, 0], a]]
    if profile == "capsule":
        if a < b:
            raise ValueError("Horizontal capsule width must be at least its height")
        divider = ["line", [-a, 0], [a, 0]]
        if a == b:
            return [["circle", [0, 0], b], divider]
        x = a - b
        return [
            ["arc", [-x, 0], b, 90, 270],
            ["arc", [x, 0], b, -90, 90],
            ["line", [-x, b], [x, b]],
            ["line", [-x, -b], [x, -b]],
            divider,
        ]
    if profile in ("box", "venturi"):
        body = ["polygon", [-a, -b], [a, -b], [a, b], [-a, b]]
        if profile == "box":
            return [body]
        # Horizontal flow element with a short contraction and a longer diffuser.
        return [
            body,
            ["polyline", [-a, b], [-a / 2, b / 2], [a, b]],
            ["polyline", [-a, -b], [-a / 2, -b / 2], [a, -b]],
        ]
    if profile == "bowtie":
        return [["polygon", [-a, -b], [-a, b], [a, -b], [a, b]]]
    if profile == "flange":
        if a > b:
            return [["line", [-a, y], [a, y]] for y in (-b, b)]
        return [["line", [x, -b], [x, b]] for x in (-a, a)]
    raise ValueError(f"Unknown profile {profile!r}")
