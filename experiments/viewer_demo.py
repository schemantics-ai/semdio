"""Create a self-contained synthetic transfer skid review with two revisions."""

import argparse
from pathlib import Path

from semdio import Drawing
from semdio_render import Shape, scene_geometry
from viewer_export import package, viewer_html


def demo():
    d = Drawing.create("Water transfer")
    vessel = (
        Shape()
        .line((-34, -48), (-34, 48))
        .arc((0, 48), 34, 0, 180)
        .line((34, 48), (34, -48))
        .arc((0, -48), 34, 180, 360)
    )
    for y in (-48, 48):
        vessel.line((-34, y), (34, y))
    library = {"vessel": vessel, "nozzle": Shape().line((0, -4), (0, 4))}
    for key, x, tag in [("supply", 66, "TK-101"), ("receiver", 474, "TK-102")]:
        d.add(
            key,
            tag,
            "tank",
            x,
            150,
            "equipment",
            width=68,
            height=164,
            shape="vessel",
            displayFields=[tag],
            fieldLayout=[[0, 0, 8, 0]],
        )
    for i, (y, code) in enumerate([(115, "A"), (185, "B")]):

        def part(key, tag, kind, x, group, w, h, y=y, code=code):
            d.add(
                key + code,
                tag + code,
                kind,
                x,
                y,
                group,
                width=w,
                height=h,
                displayFields=[tag + code],
                fieldLayout=[[0, 25, 7, 0]],
            )

        d.nozzle("out" + code, "supply", "N" + str(i + 1), [34, y - 150])
        d.nozzle("in" + code, "receiver", "N" + str(i + 1), [-34, y - 150], True)
        part("iso", "HV-10", "gate_valve", 153, "valve", 20, 14)
        part("pump", "P-10", "centrifugal_pump", 235, "fitting", 30, 30)
        part("valve", "FV-10", "control_valve", 347, "valve", 24, 16)
        d.actuator(
            "act" + code, "valve" + code, "AY-10" + code, [0, -19], width=14, height=8
        )
        d.add(
            "ctl" + code,
            "FY-10" + code,
            "positioner",
            296,
            y - 27,
            "instrument",
            positionsValve="valve" + code,
            width=27,
            height=27,
            shape="circle",
            displayFields=["FY", "-10" + code],
            fieldLayout=[[0, -4, 6, 0], [0, 4, 6, 0]],
        )
        d.connect(
            "cmd" + code,
            "ctl" + code,
            "act" + code,
            "control" + code,
            "Command " + code,
            mode="signal",
            start_offset=[13.5, 0],
            end_offset=[-7, 0],
        )
        d.plant["lines"]["cmd" + code]["route"]["style"] = "dashed"
        for j, (a, b, u, v) in enumerate(
            [
                ("out", "iso", 0, -10),
                ("iso", "pump", 10, -15),
                ("pump", "valve", 15, -12),
                ("valve", "in", 12, 0),
            ]
        ):
            d.connect(
                "run" + code + str(j),
                a + code,
                b + code,
                "feed" + code,
                "W-20" + code,
                start_offset=[u, 0],
                end_offset=[v, 0],
            )
        d.groups["feed" + code]["labels"] = [
            {
                "field": "tag",
                "routeAnchor": {"line": "run" + code + "3", "fraction": 0.5},
                "position": [0, -9],
                "height": 7,
            }
        ]
    d.validate()
    rev = d.transaction(
        [
            {"op": "move", "id": "receiver", "value": [495, 150]},
            {"op": "rename", "id": "valveA", "value": "FV-21A"},
            {"op": "rename", "id": "feedA", "value": "W-21A"},
        ]
    )
    return {
        label: package(
            scene_geometry(
                sheet,
                {
                    "signalDash": [3, 2],
                    "arrows": [[192, 115, 0], [192, 185, 0]],
                    "texts": [[265, 256, 5, "WATER TRANSFER", 0]],
                },
                shapes=library,
            ),
            (0, 35, 550, 235),
            stroke=0.85,
        )
        for label, sheet in [("Rev A", d), ("Rev B", rev)]
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(
        viewer_html("Water transfer", demo(), selected="valveA"), encoding="utf-8"
    )
