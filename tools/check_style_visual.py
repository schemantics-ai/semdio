"""Compare a new standalone manifold DXF against independently authored CAD geometry."""

import argparse
import json
from pathlib import Path

import ezdxf
import numpy as np
from dxf_export import verify
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PIL import Image, ImageFilter
from semdio import Drawing
from semdio_render import Shape, export


def reference(revised):
    """Direct world coordinates in CAD axes. No block definitions or model reads."""
    doc = ezdxf.new("R2013")
    doc.units = 0
    doc.linetypes.add("COMMAND", pattern=[6, 4, -2])
    m = doc.modelspace()

    def label(x, y, height, value):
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

    # Process vessel with a dome, slotted baffle and sloping base.
    m.add_arc((46, -100), 24, 0, 180)
    m.add_lwpolyline([(22, -100), (22, -140), (46, -148), (70, -140), (70, -100)])
    m.add_line((22, -100), (70, -100))
    m.add_lwpolyline(
        [
            (34, -132),
            (38, -128),
            (42, -132),
            (46, -128),
            (50, -132),
            (54, -128),
            (58, -132),
        ]
    )
    m.add_line((68, -118), (72, -118))
    label(46, -112, 6, "TK-61")
    # Sensor and signal.
    m.add_circle((56, -40), 16)
    label(56, -34, 5, "PT" if revised else "PI")
    label(56, -46, 5, "612" if revised else "611")
    m.add_lwpolyline(
        [(72, -40), (268 if revised else 220, -40)], dxfattribs={"linetype": "COMMAND"}
    )
    # Independently measured valve and leader coordinates for each revision.
    if revised:
        m.add_lwpolyline(
            [(264, -129), (264, -107), (296, -129), (296, -107)], close=True
        )
        m.add_circle((280, -118), 7.7)
        m.add_line((280, -48), (280, -118))
        m.add_lwpolyline([(268, -48), (292, -48), (292, -32), (268, -32)], close=True)
        m.add_lwpolyline([(70, -118), (264, -118)])
        m.add_lwpolyline([(167, -109), (167, -118)])
        label(167, -103, 5, "RETURN-92")
        label(280, -142, 6, "HV-92")
    else:
        m.add_lwpolyline(
            [(216, -129), (216, -107), (248, -129), (248, -107)], close=True
        )
        m.add_line((232, -48), (232, -118))
        m.add_lwpolyline([(220, -48), (244, -48), (244, -32), (220, -32)], close=True)
        m.add_lwpolyline([(70, -118), (216, -118)])
        m.add_lwpolyline([(143, -109), (143, -118)])
        label(143, -103, 5, "FEED-91")
        label(232, -142, 6, "HV-91")
    return doc


def model():
    d = Drawing.create("Separation")
    d.add(
        "tank",
        "TK-61",
        "tank",
        46,
        118,
        "equipment",
        width=48,
        height=60,
        shape="slotted",
        displayFields=["TK-61"],
        fieldLayout=[[0, -6, 6, 0]],
    )
    d.nozzle("n", "tank", "N1", [24, 0])
    d.add(
        "v",
        "HV-91",
        "gate_valve",
        232,
        118,
        "valve",
        width=32,
        height=22,
        displayFields=["HV-91"],
        fieldLayout=[[0, 24, 6, 0]],
    )
    d.actuator("a", "v", "AY-61", [0, -78], width=24, height=16)
    d.add(
        "sensor",
        "PI611",
        "pressure_indicator",
        56,
        40,
        "instrument",
        width=32,
        height=32,
        shape="circle",
        displayFields=["PI", "611"],
        fieldLayout=[[0, -6, 5, 0], [0, 6, 5, 0]],
    )
    d.connect("pipe", "n", "v", "service", "FEED-91", end_offset=[-16, 0])
    d.groups["service"]["labels"] = [
        {
            "field": "tag",
            "height": 5,
            "position": [0, -15],
            "leader": [[0, -9], [0, 0]],
            "routeAnchor": {"line": "pipe", "fraction": 0.5},
        }
    ]
    d.connect(
        "signal",
        "sensor",
        "a",
        "cmd",
        "Command",
        mode="signal",
        start_offset=[16, 0],
        end_offset=[-12, 0],
    )
    d.plant["lines"]["signal"]["route"]["style"] = "dashed"
    return d


def render(d, style):
    hull = Shape().arc((0, 18), 24, 0, 180)
    hull.parts.append(
        ("lwpolyline", [(-24, 18), (-24, -22), (0, -30), (24, -22), (24, 18)])
    )
    hull.line((-24, 18), (24, 18))
    hull.parts.append(
        (
            "lwpolyline",
            [(x, -14 if i % 2 == 0 else -10) for i, x in enumerate(range(-12, 13, 4))],
        )
    )
    return export(d, style, shapes={"slotted": hull})


def raster(path, width=320, height=180):
    doc = ezdxf.readfile(path)
    if doc.audit().errors:
        raise ValueError("Invalid drawing")
    fig = Figure(figsize=(width / 20, height / 20), dpi=120)
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes((0, 0, 1, 1))
    backend = MatplotlibBackend(ax, adjust_figure=False)
    config = Configuration(background_policy=BackgroundPolicy.WHITE)
    Frontend(RenderContext(doc), backend, config=config).draw_layout(
        doc.modelspace(), finalize=False
    )
    ax.set_xlim(0, width)
    ax.set_ylim(-height, 0)
    canvas.draw()
    image = Image.fromarray(np.asarray(canvas.buffer_rgba())).convert("L")
    image.save(path.with_suffix(".png"))
    return np.asarray(image) < 200


def score(a, b):
    if not (a.any() and b.any()):
        raise ValueError("Empty region")

    def hits(x, y):
        dilated = Image.fromarray(y.astype(np.uint8)).filter(ImageFilter.MaxFilter(3))
        return float(np.asarray(dilated)[x].mean())

    p, r = hits(a, b), hits(b, a)
    return round(2 * p * r / (p + r), 6) if p + r else 0.0


def compare(a, b):
    return {
        "strict": round(2 * int((a & b).sum()) / int(a.sum() + b.sum()), 6),
        "pixel": score(a, b),
    }


def main(out):
    out.mkdir(exist_ok=True, parents=True)
    d = model()
    changed = d.transaction(
        [
            {"op": "move", "id": "v", "value": [280, 118]},
            {"op": "replace", "id": "v", "value": "ball_valve"},
            {"op": "rename", "id": "v", "value": "HV-92"},
            {"op": "rename", "id": "service", "value": "RETURN-92"},
            {"op": "rename", "id": "sensor", "value": "PT612"},
        ]
    )
    regions = {
        "signal": (75, 36, 212, 44),
        "sensor": (44, 28, 68, 52),
        "vessel": (15, 70, 75, 154),
        "label": (115, 93, 197, 112),
        "drive": (210, 24, 305, 132),
        "valve_tag": (208, 132, 303, 154),
    }

    def evaluate(expected, test):
        result = {"sheet": compare(expected, test)}
        for key, (x, y, u, v) in regions.items():
            result[key] = compare(
                expected[6 * y : 6 * v, 6 * x : 6 * u],
                test[6 * y : 6 * v, 6 * x : 6 * u],
            )
        return result

    style = {"textWidth": 1, "signalDash": [4, 2]}
    results = {}
    masks = {}
    for phase, drawing in (("before", d), ("after", changed)):
        path = out / f"{phase}.json"
        path.write_text(json.dumps(drawing.plant, indent=2))
        drawing = Drawing.from_json(path.read_text())
        for key, doc in [
            ("reference", reference(phase == "after")),
            ("default", render(drawing, {})),
            ("styled", render(drawing, style)),
        ]:
            path = out / f"{phase}-{key}.dxf"
            doc.saveas(path)
            if key == "styled":
                results[phase + "-readback"] = verify(
                    drawing, path, text_width=1, signal_dash=[4, 2]
                )
            masks[key, phase] = raster(path)
            if key != "reference":
                results[phase + "-" + key] = evaluate(
                    masks["reference", phase], masks[key, phase]
                )

    def delta(key):
        return masks[key, "before"] ^ masks[key, "after"]

    results["change"] = compare(delta("reference"), delta("styled"))
    report = json.dumps(results, indent=2)
    print(report)
    (out / "results.json").write_text(report + "\n")
    for phase in ("before", "after"):
        if (
            any(min(m.values()) < 0.99 for m in results[phase + "-styled"].values())
            or min(results["change"].values()) < 0.99
        ):
            raise ValueError("Visual drift")
        if any(
            results[phase + "-default"][k]["pixel"] >= 0.99
            for k in ("signal", "sensor")
        ):
            raise ValueError("Style control did not detect drift")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    main(parser.parse_args().out)
