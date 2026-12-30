"""Four banks of indicators with two separately labelled signal links per bank."""

import ezdxf
from semdio import Drawing

STYLE = {"textWidth": 1, "signalDash": [4, 2]}
SHAPES = {}
REGIONS = {
    "left_instruments": (14, 8, 50, 170),
    "shifted_indicator": (142, 50, 202, 86),
    "inbound_leader": (70, 49, 131, 66),
    "outbound_signal": (205, 65, 269, 71),
    "right_instruments": (270, 8, 306, 170),
}
EDITS = [
    {"op": "move", "id": "middle2", "value": [184, 68]},
    {"op": "rename", "id": "middle2", "value": "PI892"},
    {"op": "rename", "id": "in2", "value": "ALT-802"},
    {"op": "rename", "id": "right4", "value": "PI994"},
]


def reference(revised: bool):
    """World coordinates for both layouts, independent of the route solver."""
    doc = ezdxf.new("R2013")
    doc.units = 0
    doc.linetypes.add("PULSE", pattern=[6, 4, -2])
    m = doc.modelspace()

    def text(x, y, value, height):
        m.add_text(
            value,
            height=height,
            dxfattribs={
                "insert": (x, y),
                "align_point": (x, y),
                "halign": 1,
                "valign": 2,
                "width": 1,
            },
        )

    for y, left, middle, right, inbound, outbound in [
        (-26, "601", "701", "801", "IN-601", "OUT-801"),
        (
            -68,
            "602",
            "892" if revised else "702",
            "802",
            "ALT-802" if revised else "IN-602",
            "OUT-802",
        ),
        (-110, "603", "703", "803", "IN-603", "OUT-803"),
        (-152, "604", "704", "994" if revised else "804", "IN-604", "OUT-804"),
    ]:
        if revised and y == -68:
            center = 184
            spans = [(46, 170, 108, inbound), (198, 274, 236, outbound)]
        else:
            center = 160
            spans = [(46, 146, 96, inbound), (174, 274, 224, outbound)]
        for x, number in [(32, left), (center, middle), (288, right)]:
            m.add_circle((x, y), 14)
            text(x, y + 5, "PI", 4)
            text(x, y - 5, number, 4)
        for start, end, anchor, label in spans:
            m.add_lwpolyline([(start, y), (end, y)], dxfattribs={"linetype": "PULSE"})
            m.add_lwpolyline([(anchor - 6, y + 9), (anchor, y + 9), (anchor, y)])
            text(anchor - 6, y + 14, label, 4)
    return doc


def model():
    d = Drawing.create("Pressure indicators")
    for i in range(1, 5):
        for station, x, base in (
            ("left", 32, 600),
            ("middle", 160, 700),
            ("right", 288, 800),
        ):
            d.add(
                f"{station}{i}",
                f"PI{base + i}",
                "pressure_indicator",
                x,
                26 + (i - 1) * 42,
                "instrument",
                width=28,
                height=28,
                shape="circle",
                displayFields=["PI", str(base + i)],
                fieldLayout=[[0, -5, 4, 0], [0, 5, 4, 0]],
            )
        for group, source, target, base in [
            ("in", "left", "middle", 600),
            ("out", "middle", "right", 800),
        ]:
            key = f"{group}{i}"
            line = f"wire_{key}"
            d.connect(
                line,
                f"{source}{i}",
                f"{target}{i}",
                key,
                f"{group.upper()}-{base + i}",
                mode="signal",
                start_offset=[14, 0],
                end_offset=[-14, 0],
            )
            d.plant["lines"][line]["route"]["style"] = "dashed"
            d.groups[key]["labels"] = [
                {
                    "field": "tag",
                    "position": [-6, -14],
                    "height": 4,
                    "leader": [[-6, -9], [0, -9], [0, 0]],
                    "routeAnchor": {"line": line, "fraction": 0.5},
                }
            ]
    return d
