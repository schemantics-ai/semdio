"""Check the side and midpoint conventions used by Sheet after core validation."""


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


def check_contacts(drawing):
    """Keep generated nozzles on their owner and tee legs on distinct rays."""
    sockets = set()
    # Only facade-declared contacts encode inlet direction in their mount.
    # Legacy imported mounts can express ownership without flow direction.
    pipe_ends = {}
    for uid, part in drawing.parts.items():
        if "observedContact" in part and (
            part["observedContact"] is not True
            or part["group"] != "nozzle"
            or part.get("generated")
        ):
            raise ValueError(f"Invalid observed nozzle {uid}")
        if part["group"] != "nozzle":
            continue
        socket = (part["owner"], *part["offset"])
        if socket in sockets:
            raise ValueError(f"Duplicate nozzle contact {uid}")
        sockets.add(socket)
        if not (part.get("observedContact") or part.get("generated")):
            continue

        owner = drawing.parts[part["owner"]]
        midpoints = _midpoints(owner)
        x, y = map(abs, part["offset"])
        w, h = owner["width"] / 2, owner["height"] / 2
        if part.get("generated"):
            if midpoints.get(part["name"]) != part["offset"]:
                raise ValueError(f"Detached generated nozzle {uid}")
        elif owner.get("profile") == "vessel":
            from profiles import vessel_offset

            # Only straight walls and points on the actual curved heads count.
            cap_y = abs(vessel_offset(2 * w, 2 * h, owner.get("head"), x, "top")[1])
            if not (x == w and y <= cap_y or abs(y - cap_y) <= 1e-9):
                raise ValueError(f"Off-profile observed nozzle {uid}")
        elif not ((x == w and y <= h) or (y == h and x <= w)):
            raise ValueError(f"Off-edge observed nozzle {uid}")
        # Same side convention as Drawing.nozzle, including corner ties.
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
