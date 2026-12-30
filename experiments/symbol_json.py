"""Read local CAD artwork as data, using only the public Shape primitives."""

from pathlib import Path
from sys import float_info

from semdio._strict import parse_strict
from semdio_render import Shape


def _number(value):
    return type(value) in (int, float) and abs(value) <= float_info.max


def _point(value):
    return isinstance(value, list) and len(value) == 2 and all(map(_number, value))


def _positive(value):
    return _number(value) and value > 0


def _add(shape, part, name, index):
    match part:
        case ["line", a, b] if _point(a) and _point(b) and a != b:
            shape.line(a, b)
        case ["polyline", *points] if (
            len(points) >= 2
            and all(map(_point, points))
            and all(a != b for a, b in zip(points, points[1:]))
        ):
            for a, b in zip(points, points[1:]):
                shape.line(a, b)
        case ["circle", center, r] if _point(center) and _positive(r):
            shape.circle(center, r)
        case ["arc", center, r, start, end] if (
            _point(center) and _positive(r) and _number(start) and _number(end)
        ):
            shape.arc(center, r, start, end)
        case ["polygon", *points] if (
            all(map(_point, points)) and len(set(map(tuple, points))) >= 3
        ):
            shape.polygon(*points)
        case ["text", at, str(value), *height] if (
            _point(at)
            and value.isprintable()
            and value.strip()
            and (not height or len(height) == 1 and _positive(height[0]))
        ):
            shape.text(at, value, *height)
        case _:
            raise ValueError(f"Invalid primitive in {name!r} at index {index}")


def load_shapes(path: Path) -> dict[str, Shape]:
    """Load a nonempty object mapping DXF shape names to ordered drawing commands."""
    return parse_shapes(parse_strict(path.read_text(encoding="utf-8")))


def parse_shapes(data) -> dict[str, Shape]:
    """Validate decoded symbol data with the same rules as a local catalog."""
    if not isinstance(data, dict) or not data:
        raise ValueError("Expected a nonempty symbol map")
    shapes = {}
    for name, parts in data.items():
        if (
            not isinstance(name, str)
            or not name
            or name != name.strip()
            or not name.isprintable()
            or len(name.encode()) > 255
        ):
            raise ValueError(f"Invalid symbol name {name!r}")
        if not isinstance(parts, list) or not parts:
            raise ValueError(f"Expected artwork for {name!r}")
        shape = Shape()
        for index, part in enumerate(parts):
            _add(shape, part, name, index)
        shapes[name] = shape
    return shapes
