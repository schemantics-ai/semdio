"""Check the side and midpoint conventions used by Sheet after core validation."""

from itertools import pairwise
from math import hypot


def _on_outline(primitives, offset):
    """Check a single closed CAD contour in local Y-up coordinates."""
    x, y = offset[0], -offset[1]
    geometry = [p for p in primitives if p[0] != "text"]
    if len(geometry) != 1:
        raise ValueError("Specify a single closed equipment outline for nozzle checks")
    op, *points = geometry[0]
    if op == "circle":
        (cx, cy), radius = points
        return abs(hypot(x - cx, y - cy) - radius) <= 1e-9
    if op == "polygon":
        points.append(points[0])
    elif op != "polyline" or points[-1] != points[0] or len(points) < 4:
        raise ValueError(
            "Expected a closed polygon, polyline, or circle for nozzle checks"
        )
    for (a, b), (c, d) in pairwise(points):
        dx, dy = c - a, d - b
        span = hypot(dx, dy)
        if not span:
            continue
        along = (x - a) * (dx / span) + (y - b) * (dy / span)
        if (
            -1e-9 <= along <= span + 1e-9
            and abs((x - a) * (dy / span) - (y - b) * (dx / span)) <= 1e-9
        ):
            return True
    return False


def _midpoints(part):
    w, h = part.get("width"), part.get("height")
    if not w or not h:
        raise ValueError("Missing symbol dimensions for side contact")
    return {
        "left": [-w / 2, 0],
        "right": [w / 2, 0],
        "top": [0, -h / 2],
        "bottom": [0, h / 2],
    }


def _departure(vertices, start):
    """Use the first actual segment away from the tee, including generated bends."""
    x, y = vertices[0 if start else -1]
    u, v = vertices[1 if start else -2]
    if abs(u - x) >= abs(v - y):
        return "right" if u > x else "left"
    return "bottom" if v > y else "top"


def validate_mount_contour(part, primitives):
    """Return the verified convex shell; decorations cannot become contacts."""
    from symbol_json import parse_shapes

    if (
        type(part.get("mountContour")) is not int
        or part["mountContour"] != 0
        or part["group"] != "equipment"
        or not isinstance(part.get("shape"), str)
        or part.get("angle")
        or any(k in part for k in ("profile", "outline", "head"))
    ):
        raise ValueError("Expected mountContour 0 on unrotated custom equipment")
    parse_shapes({part["shape"]: primitives})
    if not part.get("width") or not part.get("height"):
        raise ValueError("Missing mount contour dimensions")
    w, h = part["width"] / 2, part["height"] / 2
    op, *points = primitives[0]
    if op == "circle" and points == [[0, 0], w] and w == h:
        profile = "circle"
    else:
        if points[0] == points[-1]:
            points.pop()
        elif op == "polyline":
            raise ValueError("Open mount contour")
        # Check corner order as well as the vertex set to exclude bow ties.
        if (
            op not in ("polygon", "polyline")
            or len(points) != 4
            or {(x, y) for x, y in points} != {(x, y) for x in (-w, w) for y in (-h, h)}
            or any(a != c and b != d for (a, b), (c, d) in pairwise(points))
        ):
            raise ValueError(
                "Mount contour must match the centered circle or rectangle"
            )
        profile = "box"
    for op, *points in primitives[1:]:
        if op == "text":
            continue
        if op not in ("line", "polyline") or points[0] == points[-1]:
            raise ValueError("Expected open decorative strokes after mount contour")
        # Convexity guarantees the entire stroke is inside if its vertices are.
        for x, y in points:
            if abs(x) > w or abs(y) > h or (profile == "circle" and hypot(x, y) > w):
                raise ValueError("Decorative stroke outside mount contour")
    return profile


def _validate_stem(owner, part, kind, contour):
    # Core coordinates always locate the process port. Only known convex
    # profiles support an explicit axial extension from the shell.
    from semdio.editable import _point

    mount = part["mountOffset"]
    profile = contour or owner.get("profile")
    if (
        not _point(mount)
        or owner.get("angle")
        or ("shape" in owner and not contour)
        or owner.get("outline")
        or part.get("angle")
        or part.get("shape")
        or part.get("outline")
        or "profile" in part
        or not (
            profile in ("circle", "box")
            or (profile is None and kind in ("pump", "tank", "centrifugal_pump"))
        )
    ):
        raise ValueError("Expected an axial nozzle on a circle or box")
    box = profile == "box" or (profile is None and kind == "tank")
    for i, (start, end) in enumerate(zip(mount, part["offset"])):
        if start == end:
            continue
        radius = (
            owner[("width", "height")[i]] / 2
            if box
            else min(owner["width"], owner["height"]) / 2
        )
        if (
            abs(start) == radius
            and abs(end) > radius
            and (start > 0) == (end > 0)
            and mount[1 - i] == part["offset"][1 - i]
            and (
                abs(mount[1 - i]) < owner[("height", "width")[i]] / 2
                if box
                else mount[1 - i] == 0
            )
        ):
            return
    raise ValueError("Nozzle port must extend outwards from the shell")


def check_contacts(drawing):
    """Keep generated nozzles on their owner and tee legs on distinct rays."""
    symbols = drawing.plant.get("symbols", {})
    contours = {
        uid: validate_mount_contour(
            part,
            symbols.get(part["shape"]) if isinstance(part.get("shape"), str) else None,
        )
        for uid, part in drawing.parts.items()
        if "mountContour" in part
    }
    sockets = set()
    # Only facade-declared contacts encode inlet direction in their mount.
    # Legacy imported mounts can express ownership without flow direction.
    pipe_ends = {}
    for uid, part in drawing.parts.items():
        if "mountOffset" in part and not part.get("observedContact"):
            raise ValueError(f"Missing nozzle mount evidence on {uid}")
        if "observedContact" in part and (
            part["observedContact"] is not True
            or part["group"] != "nozzle"
            or part.get("generated")
        ):
            raise ValueError(f"Invalid observed nozzle {uid}")
        if part["group"] != "nozzle":
            continue
        if "mountOffset" in part:
            _validate_stem(
                drawing.parts[part["owner"]],
                part,
                drawing.plant["objects"][part["owner"]]["kind"],
                contours.get(part["owner"]),
            )
        mount = part.get("mountOffset", part["offset"])
        socket = (part["owner"], *mount)
        if socket in sockets:
            raise ValueError(f"Duplicate nozzle contact {uid}")
        sockets.add(socket)
        if not (
            part.get("observedContact")
            or part.get("generated")
            or part["owner"] in contours
        ):
            continue

        owner = drawing.parts[part["owner"]]
        midpoints = _midpoints(owner)
        x, y = map(abs, mount)
        w, h = owner["width"] / 2, owner["height"] / 2
        if part.get("generated") and midpoints.get(part["name"]) != part["offset"]:
            raise ValueError(f"Detached generated nozzle {uid}")
        if "shape" in owner:
            from symbol_json import parse_shapes

            name = owner["shape"]
            primitives = drawing.plant.get("symbols", {}).get(name)
            parse_shapes({name: primitives})
            if part["owner"] in contours:
                primitives = primitives[:1]
            if owner.get("angle") or not _on_outline(primitives, mount):
                raise ValueError(f"Off-outline observed nozzle {uid}")
        elif owner.get("profile") == "capsule":
            if abs(hypot(max(0, x - (w - h)), y) - h) > 1e-9:
                raise ValueError(f"Off-capsule observed nozzle {uid}")
        elif owner.get("profile") not in (None, "box", "vessel", "circle"):
            raise ValueError(f"Unsupported equipment contour for nozzle {uid}")
        elif owner.get("profile") == "circle":
            if abs(hypot(x, y) - w) > 1e-9:
                raise ValueError(f"Off-circle observed nozzle {uid}")
        elif owner.get("profile") == "vessel":
            from profiles import vessel_offset

            # Only straight walls and points on the actual curved heads count.
            cap_y = abs(vessel_offset(2 * w, 2 * h, owner.get("head"), x, "top")[1])
            if not (x == w and y <= cap_y or abs(y - cap_y) <= 1e-9):
                raise ValueError(f"Off-profile observed nozzle {uid}")
        else:
            from families import family

            kind = drawing.plant["objects"][part["owner"]]["kind"]
            if owner.get("profile") == "box":
                kind = "tank"
            # Use the renderer's outer contour, not the inner glyph or bounds.
            contour = family(dict(owner, kind=kind)).parts[0]
            if (
                owner.get("angle")
                or owner.get("outline")
                or not _on_outline([contour], mount)
            ):
                raise ValueError(f"Off-edge observed nozzle {uid}")
        # Same side convention as Drawing.nozzle, including corner ties.
        x, y = map(abs, part["offset"])
        if part["axis"] != int(x * h >= y * w):
            raise ValueError(f"Invalid nozzle slide axis {uid}")
        bind = drawing.plant["lines"]["bind_" + uid]
        if (bind["sourcePort"], bind["targetPort"]) != ("out", "in"):
            raise ValueError(f"Invalid nozzle mount ports {uid}")
        pipe_ends[uid] = ("end", "in") if bind["start"] == uid else ("start", "out")

    occupied = set()
    for key, line in drawing.plant["lines"].items():
        if "route" not in line:
            continue
        route = line["route"]
        for end, name in (("start", "sourceName"), ("end", "targetName")):
            uid = line[end]
            part = drawing.parts[uid]
            if uid in pipe_ends and line["mode"] == "pipe":
                port = line["sourcePort" if end == "start" else "targetPort"]
                if (end, port) != pipe_ends[uid]:
                    raise ValueError(
                        f"Pipe {key} conflicts with nozzle direction or port at {uid}"
                    )
            if (
                part["group"] == "valve"
                and (line["mode"] == "pipe" or route[end] != [0, 0])
                and route[end] not in _midpoints(part).values()
            ):
                raise ValueError(f"Misaligned valve contact {uid} on {key}")
            if drawing.plant["objects"][uid]["kind"] != "pipe_tee":
                continue
            side = route.get(name, "center")
            if route[end] != [0, 0] or side not in (
                "center",
                "left",
                "right",
                "top",
                "bottom",
            ):
                raise ValueError(f"Invalid tee contact {uid} on {key}")
            vertices = drawing.route(key)
            if len(vertices) < 2:
                # An explicit point joint occupies a socket but has no ray.
                continue
            direction = _departure(vertices, end == "start")
            if side not in ("center", direction):
                raise ValueError(f"Expected {uid}.{side}, found {direction} on {key}")
            if (uid, direction) in occupied:
                raise ValueError(f"Repeated tee leg {uid}.{direction} on {key}")
            occupied.add((uid, direction))
