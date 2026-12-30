"""Optional source-screened signal candidates. No OCR or writes to the drawing."""

import json
from copy import deepcopy
from hashlib import sha256
from math import cos, floor, pi, sin

from profiles import vessel_offset
from sheet_registers import trace

RULES = frozenset({"single_tick", "flange_tap", "flow_element"})


class SignalView:
    """Snapshot of eligible links, separate from the engineering register."""

    def __init__(self, drawing, rows, findings):
        self._rows = rows
        self._ids = frozenset(drawing.parts)
        self.findings = deepcopy(findings)

    def connections(self, *, include_review=False):
        if type(include_review) is not bool:
            raise TypeError("Expected boolean include_review")
        return deepcopy(
            [row for row in self._rows if include_review or not row["review"]]
        )

    def trace(self, start, *, mode="pipe", include_review=False):
        result = trace(self, start, mode, include_review, ids=self._ids)
        result["screened"] = [
            r["id"]
            for r in self._rows
            if r["status"] == "source_candidate" and r["id"] in result["segments"]
        ]
        return result


def _capsule(x, y, i, near, ink, size):
    if not all(
        near(x + dx * i["width"], y + dy * i["height"])
        for dx, dy in ((-0.5, 0), (0.5, 0), (0, -0.5), (0, 0.5), (-0.25, 0), (0.25, 0))
    ):
        return None, "capsule"

    # Sparse contact pixels alone do not establish a divided capsule.
    radius = i["height"] / 2
    half = i["width"] / 2 - radius
    if radius < 10 or radius > max(size):
        return None, "scale"
    for side in (-1, 1):
        for j in range(-8, 9):
            angle = pi * j / 16
            if not near(
                x + side * (half + radius * cos(angle)), y + radius * sin(angle)
            ):
                return None, "capsule-arc"
        if not all(near(x + half * j / 8, y + side * radius) for j in range(-8, 9)):
            return None, "capsule-rim"
        if any(
            ink(floor(x + side * (half + radius * 0.6)), floor(y + v * radius * 0.4))
            for v in (-1, 1)
        ):
            return None, "capsule-fill"

    return None


def _element(d, b, f, w, h, rows, near, ink, vertical):
    if f.get("profile") != "venturi" or not vertical or f.get("untagged"):
        return None, "element"
    fx, fy = d.position(b)
    if not all(
        near(fx + w * dx, fy + h * dy)
        for dx, dy in (
            (-0.5, -0.5),
            (-0.5, 0.5),
            (0.5, -0.5),
            (0.5, 0.5),
            (-0.25, -0.25),
            (-0.25, 0.25),
            (-0.5, 0),
            (0.5, 0),
        )
    ):
        return None, "outline"
    if (
        w < 12
        or h < 8
        or any(ink(floor(fx + w * u), floor(fy)) for u in (-0.25, 0, 0.25))
    ):
        return None, "element-fill"
    if not all(
        near(fx + w * side * 0.5, fy + h * j / 8)
        for side in (-1, 1)
        for j in range(-4, 5)
    ):
        return None, "element-wall"
    physical = [e for e in rows if e["mode"] == "pipe" and b in (e["start"], e["end"])]
    if not physical:
        return None, "missing-process"
    for e in physical:
        path = e["vertices"] if e["start"] == b else e["vertices"][::-1]
        x0, y0 = path[0]
        if (
            e["review"]
            or abs(abs(x0 - fx) - w / 2) > 0.01
            or abs(y0 - fy) > 0.01
            or len(path) != 2
        ):
            return None, "process-contact"
        step = 1 if x0 > fx else -1
        run = (path[1][0] - x0) * step
        if (
            run < 6
            or abs(path[1][1] - y0) > 1
            or not any(
                all(ink(floor(x0) + step * k, j) for k in range(floor(run)))
                for j in range(floor(y0) - 1, floor(y0) + 2)
            )
        ):
            return None, "process-gap"
    return None


def _match(sheet, link, ink, rules, rows):
    d = sheet.drawing
    a, b = link["start"], link["end"]
    points = link["vertices"]
    if d.parts[b]["group"] == "instrument":
        a, b = b, a
        points = points[::-1]
    i, f = d.parts[a], d.parts[b]
    if (
        i["group"] != "instrument"
        or i.get("profile") != "capsule"
        or not i.get("function")
        or i.get("untagged")
    ):
        return None, "instrument"
    kind = sheet[b].kind
    rule = {
        "nozzle": "single_tick",
        "flange": "flange_tap",
        "orifice": "flow_element",
        "venturi": "flow_element",
    }.get(kind)
    if rule not in rules:
        return None, "unsupported"
    if not i["function"].startswith("F" if rule == "flow_element" else "L"):
        return None, "function"
    if sum(b in (r["start"], r["end"]) and r["mode"] == "signal" for r in rows) != 1:
        return None, "ambiguous"
    if len(points) < 2:
        return None, "short"
    # The capsule axis and contact define a local frame along the signal.
    x, y = d.position(a)
    px, py = points[0]
    vertical = abs(py - y) > abs(px - x)

    def axes(point):
        return point if vertical else point[::-1]

    u, v = axes((x, y))
    start = axes(points[0])[1]
    end = axes(points[-1])[1]
    direction = 1 if end > start else -1
    length = abs(end - start)
    if (
        length < 12
        or abs((start - v) * direction - (i["height"] if vertical else i["width"]) / 2)
        > 0.01
    ):
        return None, "contact"
    offsets = [(axes(p)[1] - start) * direction for p in points]
    if offsets != sorted(offsets) or any(abs(axes(p)[0] - u) > 1 for p in points):
        return None, "bent"

    def pixel(col, t):
        q = (col, floor(start + direction * t))
        return ink(*(q if vertical else q[::-1]))

    def extent(col, t):
        if not pixel(col, t):
            return 0, 0

        def side(sign):
            count = 0
            while count < 64 and pixel(col + sign * (count + 1), t):
                count += 1
            return count

        return side(-1), side(1)

    # Require a single continuous source column. Never interpolate gaps.
    last = abs(floor(end) - floor(start))
    cols = [
        c
        for c in range(floor(u) - 1, floor(u) + 2)
        if all(pixel(c, t) for t in range(last + 1))
    ]
    if not cols:
        return None, "gap"
    c = min(cols, key=lambda z: abs(z + 0.5 - u))

    def near(x, y):
        return any(
            ink(floor(x) + dx, floor(y) + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
        )

    problem = _capsule(x, y, i, near, ink, sheet.size)
    if problem:
        return problem

    def shell(key):
        n = d.parts[key]
        if not n.get("observedContact"):
            return False
        owner = n["owner"]
        tank = d.parts[owner]
        if tank.get("profile") != "vessel" or not vertical:
            return False
        tx, ty = d.position(owner)
        side = "top" if direction > 0 else "bottom"
        if n["offset"][1] * direction >= 0:
            return False
        for dx in (-8, 8):
            u = n["offset"][0] + dx
            if abs(u) > tank["width"] / 2:
                return False
            _, offset = vessel_offset(
                tank["width"], tank["height"], tank.get("head"), u, side
            )
            if not near(tx + u, ty + offset):
                return False
        return True

    broad = []
    for t in range(2, last - (2 if rule == "flange_tap" else 1)):
        left, right = extent(c, t)
        if (
            rule == "flow_element"
            and t == last - 2
            and abs(left + right + 1 - f["width"]) <= 3
        ):
            continue
        if max(left, right) >= 4:
            if min(left, right) < 4 or abs(left - right) > 2:
                return None, "branch"
            broad.append((t, 1 + left + right))
    route = d.plant["lines"][link["id"]]["route"]
    if rule == "single_tick":
        if (
            not f.get("observedContact")
            or d.parts[f["owner"]].get("profile") != "vessel"
        ):
            return None, "nozzle"
        if (
            not 1 <= len(broad) <= 3
            or abs(broad[len(broad) // 2][0] - last / 2) > last * 0.2
            or broad[-1][0] - broad[0][0] != len(broad) - 1
            or any(abs(width - route.get("crossbar", 0)) > 2 for _, width in broad)
        ):
            return None, "tick"
        if not shell(b):
            return None, "shell"
    else:
        if broad or "crossbar" in route:
            return None, "unexpected-mark"
        w, h = axes((f["width"], f["height"]))
        fu, fv = axes(d.position(b))
        if abs(fu - u) > 1 or abs((fv - end) * direction - h / 2) > 0.01:
            return None, "far-contact"
        if rule == "flange_tap":
            pipes = [
                r for r in rows if r["mode"] == "pipe" and b in (r["start"], r["end"])
            ]
            if f.get("profile") != "flange" or len(pipes) != 1 or pipes[0]["review"]:
                return None, "flange"
            pipe = pipes[0]
            other = pipe["start"] if pipe["end"] == b else pipe["end"]
            if sheet[other].kind != "nozzle" or not shell(other):
                return None, "owner"
            verts = pipe["vertices"] if pipe["start"] == b else pipe["vertices"][::-1]
            far = round((axes(verts[-1])[1] - start) * direction)
            if (
                abs((axes(verts[0])[1] - end) * direction - h) > 0.01
                or far < last + h + 3
                or any(abs(axes(p)[0] - u) > 1 for p in verts)
            ):
                return None, "pipe-contact"
            bars = []
            for t in range(last - 2, last + round(h) + 3):
                l, r = extent(c, t)
                if min(l, r) >= 4 and abs(l - r) <= 2 and abs(1 + l + r - w) <= 3:
                    bars.append(t)
            bands = []
            for t in bars:
                if not bands or t != bands[-1][-1] + 1:
                    bands.append([])
                bands[-1].append(t)
            if (
                len(bands) != 2
                or any(len(g) > 3 for g in bands)
                or abs(bands[0][0] - last) > 2
                or abs(bands[1][-1] - last - h) > 2
            ):
                return None, "bars"
            # One pixel of the stem can protrude past a bar cap. The seam
            # still needs an uninterrupted white core across the full stroke.
            seam = range(bands[0][-1] + 1, bands[1][0])
            core = seam[1:-1] if len(seam) >= 4 else seam
            if not core or any(
                pixel(c + delta, t) for t in core for delta in (-1, 0, 1)
            ):
                return None, "flange-seam"
            if not all(pixel(c, t) for t in range(bands[1][-1], far)):
                return None, "pipe-gap"
            if any(max(extent(c, t)) >= 5 for t in range(bands[1][-1] + 1, far - 3)):
                return None, "pipe-gap"
        else:
            problem = _element(d, b, f, w, h, rows, near, ink, vertical)
            if problem:
                return problem
    return rule, "consistent"


def _source(sheet, image):
    if sheet.size is None or tuple(sheet.size) != image.size:
        raise ValueError("Expected a registered image matching the sheet dimensions")
    pixels = image.convert("RGBA")
    width, height = pixels.size
    digest = sha256(pixels.tobytes()).hexdigest()
    data = pixels.load()

    def ink(x, y):
        if not (0 <= x < width and 0 <= y < height):
            return False
        r, g, b, a = data[x, y]
        return a == 255 and max(r, g, b) < 128

    rows = sheet.connections(include_review=True)
    snapshot = sha256(
        json.dumps(
            sheet.drawing.plant, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
    ).hexdigest()
    return ink, digest, snapshot, rows


def screen_signals(sheet, image, *, rules):
    """Check a caller-selected drawing convention against a registered PIL image."""
    if not isinstance(rules, (set, frozenset)) or not rules or not rules <= RULES:
        raise ValueError("Select explicit supported signal conventions")
    ink, digest, snapshot, rows = _source(sheet, image)
    width, height = image.size
    findings = []
    for row in rows:
        if not row["review"]:
            continue
        rule, reason = None, "other-review"
        if row["mode"] == "signal" and [f["code"] for f in row["review"]] == [
            "VERIFY_INSTRUMENT_MEDIUM"
        ]:
            rule, reason = _match(sheet, row, ink, rules, rows)
        entry = {
            "line": row["id"],
            "rule": rule,
            "reason": reason,
            "rgba_sha256": digest,
            "model_sha256": snapshot,
            "rules": sorted(rules),
            "endpoints": [row["start"], row["end"]],
            "screen_version": 1,
            "size": [width, height],
        }
        findings.append(entry)
        if rule:
            row["screen"] = entry
            row["status"] = "source_candidate"
            row["original_review"] = row["review"]
            row["review"] = []
    return SignalView(sheet.drawing, rows, findings)
