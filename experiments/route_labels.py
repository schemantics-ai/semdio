"""Project a label's sheet-axis offsets along the current rendered route."""

from copy import deepcopy
from itertools import pairwise
from math import dist, fsum, isfinite


def _point(vertices, fraction):
    if not fraction:
        return vertices[0]
    if fraction == 1:
        return vertices[-1]
    lengths = [dist(a, b) for a, b in pairwise(vertices)]
    try:
        total = fsum(lengths)
    except OverflowError as error:
        raise ValueError("Route too long for a label anchor") from error
    if not isfinite(total):
        raise ValueError("Route too long for a label anchor")
    if not total:
        return vertices[0]
    remaining = fraction * total
    for (a, b), length in zip(pairwise(vertices), lengths, strict=True):
        if not length:
            continue
        if remaining <= length:
            t = remaining / length
            return [(1 - t) * u + t * v for u, v in zip(a, b, strict=True)]
        remaining -= length
    return vertices[-1]


def placed(drawing, gid, info):
    """Resolve an optional routeAnchor on a validated drawing without changing source metadata."""
    if "routeAnchor" not in info:
        return info
    anchor = info["routeAnchor"]
    uid = anchor["line"]
    if drawing.plant["lines"][uid]["streams"] != [gid]:
        raise ValueError("Label must reference a line in its own group")
    x, y = _point(drawing.route(uid), anchor["fraction"])

    def translate(offset):
        u, v = offset
        point = [x + u, y + v]
        if not all(map(isfinite, point)):
            raise ValueError("Non-finite route label position")
        return point

    result = deepcopy(info)
    result["position"] = translate(info["position"])
    if "leader" in info:
        result["leader"] = [translate(point) for point in info["leader"]]
    return result
