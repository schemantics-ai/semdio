"""Dimensioned schematic fallbacks. Geometry only, in local CAD coordinates."""

from math import cos, isfinite, pi, radians, sin


def _half(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or value <= 0
    ):
        raise ValueError("Expected a finite positive symbol dimension")
    return value / 2


def _sump(shape, x, y, thickness):
    # Cap hatch density even for very thin walls.
    t = min(thickness, x * 0.9, y)
    shape.polygon(
        (-x, y),
        (-x, -y),
        (x, -y),
        (x, y),
        (x - t, y),
        (x - t, t - y),
        (t - x, t - y),
        (t - x, y),
    )
    for a, b in ((-x, t - x), (x - t, x)):
        count = min(128, max(1, round((2 * y - t) / max(t, y / 64))))
        for i in range(count):
            h = -y + (2 * y - t) * i / count
            shape.line((a, h), (b, h + t))
    count = min(128, max(1, round((2 * x - t) / max(t, x / 64))))
    for i in range(count):
        w = -x + (2 * x - t) * (i + 1) / (count + 1)
        shape.line((w, -y), (w + t, t - y))
    return shape


def family(part):
    """Build a fresh approximate symbol for a part with an optional display shape."""
    from semdio_render import Shape

    group = part.get("group", "")
    name = (part.get("shape") or part.get("kind") or group).lower().replace("-", "_")
    width, height = {
        "equipment": (36, 36),
        "actuator": (24, 12),
        "valve": (16, 10),
        "instrument": (16, 16),
        "boundary": (16, 8),
        "junction": (2, 2),
        "nozzle": (4, 4),
    }.get(group, (12, 12))
    if name == "flange":
        width, height = 4, 12
    x, y = _half(part.get("width", width)), _half(part.get("height", height))
    r = min(x, y)
    origin = (0, 0)
    shape = Shape()

    def box():
        return shape.polygon((-x, -y), (x, -y), (x, y), (-x, y))

    def diamond():
        return shape.polygon((-x, 0), (0, y), (x, 0), (0, -y))

    if group == "nozzle" and "mountOffset" in part:
        u, v = part["mountOffset"]
        a, b = part["offset"]
        return shape.line((u - a, b - v), origin)

    if group == "actuator" and name == "actuator":
        # Transform the valve center into the block's local CAD frame.
        dx, dy = part["offset"]
        angle = radians(part.get("angle", 0))
        u = -dx * cos(angle) - dy * sin(angle)
        v = -dx * sin(angle) + dy * cos(angle)
        scale = max(abs(u) / x, abs(v) / y)
        if scale > 1:
            shape.line((u / scale, v / scale), (u, v))
        return box()

    if name in ("open_sump", "sump"):
        return _sump(shape, x, y, 2 * _half(part.get("wallThickness", r / 8)))
    if name in ("open_basin", "open_tank", "basin"):
        return (
            shape.line((-x, y), (-x, -y)).line((-x, -y), (x, -y)).line((x, -y), (x, y))
        )
    if name == "diaphragm_pump":
        h = _half(part.get("bodyHeight", y))
        radius = _half(part.get("diaphragmDiameter", r))
        return shape.polygon((-x, -h), (x, -h), (x, h), (-x, h)).circle(origin, radius)
    if "manway" in name:
        if "rect" in name:
            box()
            for u in (-0.8 * x, 0.8 * x):
                for v in (-0.8 * y, 0.8 * y):
                    shape.circle((u, v), r * 0.06)
        else:
            shape.circle(origin, r).circle(origin, r * 0.7)
            for i in range(8):
                angle = i * pi / 4
                shape.circle((0.85 * r * cos(angle), 0.85 * r * sin(angle)), 0.055 * r)
        return shape
    if "thermowell" in name:
        return (
            shape.line((-x, y), (x, y))
            .line((-0.5 * x, y), (-0.25 * x, -y))
            .line((-0.25 * x, -y), (0.25 * x, -y))
            .line((0.25 * x, -y), (0.5 * x, y))
        )
    if "venturi" in name:
        for v in (-y, y):
            shape.line((-x, v), (-x * 0.4, v * 0.4)).line(
                (-x * 0.4, v * 0.4), (0, v * 0.4)
            ).line((0, v * 0.4), (x, v))
        return shape
    if "expansion_joint" in name:
        for sign in (-1, 1):
            shape.line((sign * x, -y), (sign * x, y))
            for i in range(6):
                a = -x + x * i / 3
                shape.line(
                    (a, sign * y * (1 if i % 2 else 0.5)),
                    (a + x / 3, sign * y * (0.5 if i % 2 else 1)),
                )
        return shape
    if "spectacle_blind" in name:
        radius = min(x, y / 2)
        return (
            shape.circle((0, radius), radius)
            .circle((0, -radius), radius)
            .line((-radius, -radius), (radius, -radius))
        )
    if "flanged_stub" in name or "vent_flange" in name:
        return shape.line((-x, 0), (x, 0)).line((x, -y), (x, y))
    if name in ("hexagon", "hex"):
        return shape.polygon(
            (-x, 0), (-x / 2, y), (x / 2, y), (x, 0), (x / 2, -y), (-x / 2, -y)
        )
    if name == "square_cross":
        return box().line((-x, y), (x, -y)).line((-x, -y), (x, y))
    if name == "double_circle":
        return shape.circle(origin, r).circle(origin, 0.8 * r)
    if name in ("circle", "bubble", "round"):
        return shape.circle(origin, r)
    if name in ("square", "rectangle", "box"):
        return box()
    if name == "diamond":
        return diamond()
    if name in ("square_circle", "panel_circle"):
        return box().circle(origin, r).line((-r, 0), (r, 0))
    if name in ("square_diamond", "panel_diamond"):
        box().line((-x, 0), (x, 0))
        return diamond()
    if group == "instrument":
        shape.circle(origin, r)
        if "panel" in name or "split" in name or "line" in name:
            shape.line((-r, 0), (r, 0))
        return shape
    if group == "junction" or name in ("tee", "junction", "dot"):
        return shape.circle(origin, min(r, 1))
    if group == "nozzle" or name in ("nozzle", "connection_point", "open_end"):
        return shape.line((-min(x, 2), 0), (min(x, 2), 0))
    if name == "pressure_vacuum_relief":
        shape.polygon((-x, y / 2), (x, -y / 2), (x, y / 2), (-x, -y / 2))
        shape.polygon((-x / 2, -y), (0, 0), (x / 2, -y))
        return shape.line((0, y / 2), (0, y)).line((-x * 0.4, y * 0.6), (x * 0.4, y))
    if name == "float":
        return shape.polygon((-x, y), (x, y), (x, -y / 2), (0, -y), (-x, -y / 2))
    if name == "break":
        return (
            shape.line((-x, 0), (-x * 0.2, 0))
            .line((-x * 0.2, 0), (0, -y))
            .line((0, -y), (0, y))
            .line((0, y), (x * 0.2, 0))
            .line((x * 0.2, 0), (x, 0))
        )
    if name == "arrow":
        return shape.polygon(
            (-x, -y / 2), (0, -y / 2), (0, -y), (x, 0), (0, y), (0, y / 2), (-x, y / 2)
        )
    if name == "hook":
        return shape.arc(origin, 4 * r, -90, 90)
    if name == "vent":
        return shape.line((-x, -y), (-x, y)).line((x, -y), (x, y))
    if group == "boundary" or "arrow" in name or "off_page" in name:
        tip = x - min(x, y)
        if "dividerOffset" in part:
            offset = -abs(part["dividerOffset"])
            if not isfinite(offset):
                raise ValueError("Expected finite divider offset")
            shape.line((offset, -y), (offset, y))
        return shape.polygon((-x, -y), (-x, y), (tip, y), (x, 0), (tip, -y))
    if group == "valve" or "valve" in name:
        if "check" in name or "non_return" in name:
            return shape.polygon((-x, -y), (-x, y), (x, -y), (x, y)).line(
                (0, -y), (0, y)
            )
        if "butterfly" in name:
            return shape.line((-x, -y), (x, y)).circle(origin, r * 0.25)
        shape.polygon((-x, -y), (-x, y), (x, -y), (x, y))
        if "ball" in name or "globe" in name:
            shape.circle(origin, r * 0.7)
        if not part.get("mounted") and any(
            word in name for word in ("control", "actuat", "pneumatic")
        ):
            a = min(x * 0.6, y)
            shape.line(origin, (0, y)).line((-a, y), (a, y)).arc((0, y), a, 0, 180)
        return shape
    if "flange" in name:
        return shape.line((-x, -y), (-x, y)).line((x, -y), (x, y))
    if "reducer" in name or "expander" in name:
        a, b = (y, y / 2) if "reducer" in name else (y / 2, y)
        return shape.polygon((-x, a), (x, b), (x, -b), (-x, -a))
    if "filter" in name or "strainer" in name:
        return diamond().line((-x / 2, -y / 2), (x / 2, y / 2))
    if "pump" in name or "compressor" in name:
        return shape.circle(origin, r).polygon(
            (-r * 0.6, r * 0.8), (r, 0), (-r * 0.6, -r * 0.8)
        )
    if "exchanger" in name:
        return (
            shape.circle(origin, r).line((-r, 0), (0, r / 2)).line((0, r / 2), (r, 0))
        )
    if group == "equipment" or name in ("tank", "vessel"):
        return box()
    return shape.line((-x, 0), (x, 0))
