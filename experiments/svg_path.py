"""Flatten SVG path data, retaining sheet axes and separate open subpaths."""

from math import isfinite

from ezdxf.math import Bezier3P, Bezier4P, Vec2
from fontTools.pens.recordingPen import RecordingPen
from fontTools.svgLib.path import parse_path


def paths(text):
    """Yield point lists. Closed paths repeat their first vertex.

    Accept only path data, never XML or external resources. FontTools expands
    SVG elliptical arcs into cubic segments. Use a fixed number of chords per
    curve so drawing units do not affect the tessellation cost.
    """
    pen = RecordingPen()
    try:
        parse_path(text, pen)
    except (ArithmeticError, IndexError, ValueError) as exc:
        raise ValueError("Invalid SVG outline") from exc

    points = []
    emitted = False
    for op, args in pen.value:
        if op == "moveTo":
            points = [args[0]]
        elif op == "lineTo":
            points.append(args[0])
        elif op in ("curveTo", "qCurveTo"):
            curve = Bezier4P if op == "curveTo" else Bezier3P
            vertices = [Vec2(p) for p in (points[-1], *args)]
            samples = iter(curve(vertices).approximate(16))
            next(samples)  # The first sample is already in the polyline.
            points.extend((v.x, v.y) for v in samples)
        elif op in ("closePath", "endPath"):
            if len(points) < 2:
                continue
            if op == "closePath" and points[-1] != points[0]:
                points.append(points[0])
            if not all(isfinite(v) for p in points for v in p):
                raise ValueError("Non-finite SVG coordinate")
            emitted = True
            yield points
        else:
            raise ValueError(f"Unsupported SVG operation {op}")
    if not emitted:
        raise ValueError("Empty SVG outline")
