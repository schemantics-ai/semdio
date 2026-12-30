"""Independent twin headers with translating valves and four anchored leaders."""

import ezdxf
from semdio import Drawing

STYLE = {"textWidth": 1, "signalDash": [4, 2]}
SHAPES = {}
REGIONS = {
    "supply_leaders": (52, 26, 265, 58),
    "supply_valve": (124, 44, 196, 90),
    "return_leaders": (36, 102, 220, 136),
    "return_valve": (91, 122, 165, 168),
    "fixed_outlets": (268, 40, 315, 170),
}
EDITS = [
    {"op": "move", "id": "v2", "value": [176, 59]},
    {"op": "replace", "id": "v2", "value": "ball_valve"},
    {"op": "rename", "id": "v2", "value": "BV-12"},
    {"op": "move", "id": "v5", "value": [112, 137]},
    {"op": "replace", "id": "v5", "value": "gate_valve"},
    {"op": "rename", "id": "v5", "value": "HV-22"},
    {"op": "rename", "id": "g2", "value": "CW-103"},
    {"op": "rename", "id": "g3", "value": "CR-203"},
]


def reference(revised: bool):
    """Flat CAD drawing. The station and leader coordinates are fixed per revision."""
    doc = ezdxf.new("R2013")
    doc.units = 0
    m = doc.modelspace()

    def label(x, y, tag):
        m.add_text(
            tag,
            height=5,
            dxfattribs={
                "insert": (x, y),
                "align_point": (x, y),
                "halign": 1,
                "valign": 2,
                "width": 1,
            },
        )

    def valve(x, y, tag):
        m.add_lwpolyline(
            [(x - 16, y - 11), (x - 16, y + 11), (x + 16, y - 11), (x + 16, y + 11)],
            close=True,
        )
        if tag.startswith("BV"):
            m.add_circle((x, y), 7.7)
        label(x, y - 22, tag)

    def span(left, right, y, tap, tag):
        m.add_lwpolyline([(left, y), (right, y)])
        m.add_lwpolyline([(tap + 6, y + 18), (tap, y + 12), (tap, y)])
        label(tap + 6, y + 24, tag)

    valve(32, -59, "HV-11")
    valve(288, -59, "BV-13")
    valve(32, -137, "BV-21")
    valve(288, -137, "HV-23")
    if revised:
        valve(176, -59, "BV-12")
        valve(112, -137, "HV-22")
        span(48, 160, -59, 104, "CW-101")
        span(192, 272, -59, 232, "CW-103")
        span(48, 96, -137, 60, "CR-203")
        span(128, 272, -137, 164, "CR-202")
    else:
        valve(144, -59, "HV-12")
        valve(144, -137, "BV-22")
        span(48, 128, -59, 88, "CW-101")
        span(160, 272, -59, 216, "CW-102")
        span(48, 128, -137, 68, "CR-201")
        span(160, 272, -137, 188, "CR-202")
    return doc


def model():
    drawing = Drawing.create("Cooling water headers")
    for row, tags in enumerate(
        [("HV-11", "HV-12", "BV-13"), ("BV-21", "BV-22", "HV-23")]
    ):
        for col, tag in enumerate(tags):
            drawing.add(
                f"v{3 * row + col + 1}",
                tag,
                "ball_valve" if tag.startswith("BV") else "gate_valve",
                (32, 144, 288)[col],
                (59, 137)[row],
                "valve",
                width=32,
                height=22,
                displayFields=[tag],
                fieldLayout=[[0, 22, 5, 0]],
            )
    for i, (start, end, tag) in enumerate(
        [
            ("v1", "v2", "CW-101"),
            ("v2", "v3", "CW-102"),
            ("v4", "v5", "CR-201"),
            ("v5", "v6", "CR-202"),
        ],
        1,
    ):
        line, group = f"p{i}", f"g{i}"
        drawing.connect(
            line, start, end, group, tag, start_offset=[16, 0], end_offset=[-16, 0]
        )
        drawing.groups[group]["labels"] = [
            {
                "field": "tag",
                "height": 5,
                "position": [6, -24],
                "leader": [[6, -18], [0, -12], [0, 0]],
                "routeAnchor": {"line": line, "fraction": 0.5 if i <= 2 else 0.25},
            }
        ]
    return drawing
