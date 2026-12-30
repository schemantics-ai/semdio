"""Experimental DXF writer. Local symbol coordinates use CAD axes and degrees."""

from dataclasses import dataclass, field
from math import isfinite

import ezdxf
from semdio import Drawing


@dataclass
class Shape:
    """An ordered set of outline primitives relative to the insertion point."""

    parts: list = field(default_factory=list)

    def line(self, a, b):
        self.parts.append(("line", a, b))
        return self

    def circle(self, center, radius):
        self.parts.append(("circle", center, radius))
        return self

    def arc(self, center, radius, start, end):
        self.parts.append(("arc", center, radius, start, end))
        return self

    def polygon(self, *points):
        self.parts.append(("polygon", *points))
        return self

    def text(self, at, value, height=3):
        self.parts.append(("text", at, value, height))
        return self

    def draw(self, block):
        for op, *args in self.parts:
            if op == "polygon":
                block.add_lwpolyline(args, close=True)
            elif op == "text":
                at, value, height = args
                block.add_text(value, height=height).set_placement(at)
            elif op in ("line", "circle", "arc"):
                getattr(block, "add_" + op)(*args)
            else:
                raise ValueError(f"Unknown primitive {op}")


def defaults():
    """Construct new shapes for every caller, including composite valves."""
    valve = Shape().polygon((-8, -5), (-8, 5), (8, -5), (8, 5))
    return {
        "gate_valve": valve,
        "ball_valve": Shape(list(valve.parts)).circle((0, 0), 3),
        "pressure_indicator": Shape().circle((0, 0), 8).line((-8, 0), (8, 0)),
        "flange": Shape().line((-2, -6), (-2, 6)).line((2, -6), (2, 6)),
        "nozzle": Shape().line((-4, 0), (4, 0)).line((0, -4), (0, 4)),
        "tank": Shape().polygon((-18, -18), (18, -18), (18, 18), (-18, 18)),
    }


def _metadata(entity, *values):
    for value in values:
        if not isinstance(value, str) or len(value.encode("utf-8")) > 255:
            raise ValueError("Expected short DXF metadata strings")
    entity.set_xdata("SEMDIO", [(1000, value) for value in values])


def render(drawing: Drawing, shapes=None):
    """Return a fresh ezdxf document. Semdio JSON remains the editable source."""
    drawing.validate()
    library = defaults()
    library.update(shapes or {})
    doc = ezdxf.new("R2013")
    doc.appids.add("SEMDIO")
    space = doc.modelspace()
    blocks = {}
    for uid, part in drawing.parts.items():
        obj = drawing.plant["objects"][uid]
        kind = obj["kind"]
        name = part.get("shape", kind)
        if name not in library or not library[name].parts:
            raise ValueError(f"Define a nonempty shape for {name!r} ({uid})")
        if name not in blocks:
            block = doc.blocks.new(f"SYM_{len(blocks)}")
            library[name].draw(block)
            blocks[name] = block.name
        x, y = drawing.position(uid)
        angle = part.get("angle", 0)
        if not isfinite(angle):
            raise ValueError("Non-finite rotation")
        ref = space.add_blockref(blocks[name], (x, -y), dxfattribs={"rotation": -angle})
        ref.add_attrib("TAG", part["tag"], (x - 6, -y - 15), dxfattribs={"height": 3})
        _metadata(ref, uid, kind, name, part.get("owner", ""), *obj["ports"])
    for row in drawing.connections():
        edge = drawing.plant["lines"][row["id"]]
        line = space.add_lwpolyline([(x, -y) for x, y in row["vertices"]])
        _metadata(
            line,
            row["id"],
            row["group"],
            row["start"],
            edge["sourcePort"],
            row["end"],
            edge["targetPort"],
            row["mode"],
        )
    return doc
