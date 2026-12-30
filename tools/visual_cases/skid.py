"""Two capsule vessels with a vapor equalizer and a liquid return."""

import ezdxf
from semdio import Drawing
from semdio_render import Shape

STYLE = {"textWidth": 1, "signalDash": [4, 2]}
REGIONS = {
    "feed vessel": (18, 24, 108, 156),
    "receiver": (234, 24, 302, 156),
    "equalizer": (110, 33, 233, 82),
    "liquid return": (110, 100, 233, 148),
    "feed tag": (30, 81, 98, 99),
}
EDITS = [
    {"op": "move", "id": "feed", "value": [76, 90]},
    {"op": "rename", "id": "feed", "value": "TK-203"},
    {"op": "rename", "id": "liquid", "value": "L-208"},
]


def reference(revised: bool):
    """Draw the two revisions directly in world coordinates."""
    doc = ezdxf.new("R2013")
    doc.units = 0
    m = doc.modelspace()

    def label(x, y, text):
        m.add_text(
            text,
            height=6,
            dxfattribs={
                "insert": (x, y),
                "align_point": (x, y),
                "halign": 1,
                "valign": 2,
                "width": 1,
            },
        )

    if revised:
        m.add_arc((76, -60), 28, 0, 180)
        m.add_arc((76, -120), 28, 180, 360)
        m.add_line((48, -60), (48, -120))
        m.add_line((104, -60), (104, -120))
        m.add_line((48, -106), (104, -106))
        m.add_line((102, -70), (106, -70))
        m.add_line((102, -110), (106, -110))
        label(76, -90, "TK-203")
        m.add_lwpolyline([(104, -70), (150, -70)])
        m.add_lwpolyline([(240, -110), (104, -110)])
        m.add_lwpolyline([(180, -130), (180, -118), (172, -110)])
        label(180, -137, "L-208")
    else:
        m.add_arc((52, -60), 28, 0, 180)
        m.add_arc((52, -120), 28, 180, 360)
        m.add_line((24, -60), (24, -120))
        m.add_line((80, -60), (80, -120))
        m.add_line((24, -106), (80, -106))
        m.add_line((78, -70), (82, -70))
        m.add_line((78, -110), (82, -110))
        label(52, -90, "TK-201")
        m.add_lwpolyline([(80, -70), (150, -70)])
        m.add_lwpolyline([(240, -110), (80, -110)])
        m.add_lwpolyline([(168, -130), (168, -118), (160, -110)])
        label(168, -137, "L-201")

    m.add_arc((268, -60), 28, 0, 180)
    m.add_arc((268, -120), 28, 180, 360)
    m.add_line((240, -60), (240, -120))
    m.add_line((296, -60), (296, -120))
    m.add_line((240, -106), (296, -106))
    m.add_line((238, -70), (242, -70))
    m.add_line((238, -110), (242, -110))
    label(268, -90, "TK-202")
    m.add_lwpolyline([(150, -79), (150, -61), (178, -79), (178, -61)], close=True)
    label(164, -48, "HV-201")
    m.add_lwpolyline([(178, -70), (240, -70)])
    return doc


SHAPES = {
    "capsule": Shape()
    .arc((0, 30), 28, 0, 180)
    .arc((0, -30), 28, 180, 360)
    .line((-28, 30), (-28, -30))
    .line((28, 30), (28, -30))
    .line((-28, -16), (28, -16))
}


def model():
    d = Drawing.create("Equalization skid")
    for key, x, tag, side in (
        ("feed", 52, "TK-201", 28),
        ("receiver", 268, "TK-202", -28),
    ):
        d.add(
            key,
            tag,
            "tank",
            x,
            90,
            "equipment",
            width=56,
            height=116,
            shape="capsule",
            displayFields=[tag],
            fieldLayout=[[0, 0, 6, 0]],
        )
        d.nozzle(key + "_v", key, "N1", [side, -20])
        d.nozzle(key + "_l", key, "N2", [side, 20])
    d.add(
        "iso",
        "HV-201",
        "gate_valve",
        164,
        70,
        "valve",
        width=28,
        height=18,
        displayFields=["HV-201"],
        fieldLayout=[[0, -22, 6, 0]],
    )
    d.connect("inlet", "feed_v", "iso", "vapor", "V-201", end_offset=[-14, 0])
    d.connect("outlet", "iso", "receiver_v", "vapor", "V-201", start_offset=[14, 0])
    d.connect("return", "receiver_l", "feed_l", "liquid", "L-201")
    d.groups["liquid"]["labels"] = [
        {
            "field": "tag",
            "height": 6,
            "position": [8, 27],
            "leader": [[8, 20], [8, 8], [0, 0]],
            "routeAnchor": {"line": "return", "fraction": 0.5},
        }
    ]
    return d
