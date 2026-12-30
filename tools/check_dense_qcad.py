"""Measure two manifold revisions through the QCAD command-line SVG exporter."""

import argparse
import json
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

from dxf_export import publish
from semdio import Drawing
from test_dense import panel, reference


def generate(folder, converter):
    d = panel()
    for revised in (False, True):
        if revised:
            cmds = []
            for i in range(8):
                cmds.extend(
                    [
                        {
                            "op": "move",
                            "id": f"v{i}",
                            "value": [144 + 200 * (i % 2), 31 + 54 * (i // 2)],
                        },
                        {"op": "rename", "id": f"v{i}", "value": f"HV-{i}"},
                        {"op": "rename", "id": f"g{i}", "value": f"R-{i}"},
                    ]
                )
            d = d.transaction(cmds)
        d = Drawing.from_json(json.dumps(d.plant))
        source = folder / ("revised.dxf" if revised else "baseline.dxf")
        publish(d, source)
        convert(source, converter)


def calibration(folder, converter):
    """Place both independent text specifications directly in one reference DXF."""
    import ezdxf

    doc = ezdxf.new("R2013")
    doc.units = 0
    for revised in (False, True):
        _, labels = reference(revised)
        for x, y, h, value in labels:
            anchor = (x / 4 + 400 * revised, -y / 4)
            doc.modelspace().add_text(
                value,
                height=h / 4,
                dxfattribs={
                    "insert": anchor,
                    "align_point": anchor,
                    "width": 0.83,
                    "halign": 1,
                    "valign": 2,
                },
            )
    source = folder / "lettering.dxf"
    doc.saveas(source)
    convert(source, converter)


def convert(source, converter):
    subprocess.run(
        [
            str(converter),
            "-a",
            "-color-correction",
            "-o",
            str(source.with_suffix(".svg")),
            str(source),
        ],
        timeout=120,
        check=True,
    )


def paths(data):
    """Absolute M/L/C/Z commands as emitted for this fixture by QCAD."""
    import re

    tokens = iter(
        re.findall(r"[a-zA-Z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", data)
    )

    def point():
        return complex(float(next(tokens)), -float(next(tokens)))

    stroke = []
    for cmd in tokens:
        if cmd == "M":
            if stroke:
                yield stroke
            stroke = [point()]
        elif cmd == "L":
            stroke.append(point())
        elif cmd == "C":
            a, b, c, d = stroke[-1], point(), point(), point()
            for step in range(1, 17):
                t = step / 16
                stroke.append(
                    (1 - t) ** 3 * a
                    + 3 * t * (1 - t) ** 2 * b
                    + 3 * t * t * (1 - t) * c
                    + t**3 * d
                )
        elif cmd == "Z":
            stroke.append(stroke[0])
        else:
            raise ValueError(f"Unexpected SVG path command {cmd}")
    if stroke:
        yield stroke


def read(svg):
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    root = ET.parse(svg, parser).getroot()
    (group,) = root.findall("{*}g")
    if group.get("transform") != "scale(1,-1)" or group.findall(".//*[@transform]"):
        raise ValueError("Unexpected coordinate transform")
    outlines = []
    labels = []
    circles = []
    pending = None
    for element in group:
        if element.tag is ET.Comment:
            comment = element.text.strip()
            if comment.startswith("Text: "):
                pending = comment[6:]
            continue
        if element.tag.endswith("}circle"):
            circles.append(tuple(float(element.get(k)) for k in ("cx", "cy", "r")))
            continue
        entities = list(element.iter("{http://www.w3.org/2000/svg}path"))
        if not entities:
            raise ValueError(f"Unrecognized QCAD group {element.tag}")
        strokes = [s for path in entities for s in paths(path.get("d"))]
        if pending is not None:
            labels.append((pending, strokes))
            pending = None
        else:
            outlines.extend(strokes)
    return outlines, circles, labels


def raster(strokes, circles=(), offset=0):
    from test_fidelity import ImageDraw, page

    frame = page()
    brush = ImageDraw.Draw(frame)
    for stroke in strokes:
        pixels = [(round((p.real - offset) * 4), round(p.imag * 4)) for p in stroke]
        if any(not (0 <= x < frame.width and 0 <= y < frame.height) for x, y in pixels):
            raise ValueError("Unexpected clipping")
        brush.line(pixels, fill=255)
    for x, y, r in circles:
        brush.ellipse(
            (4 * (x - r), 4 * (-y - r), 4 * (x + r), 4 * (-y + r)), outline=255
        )
    return frame


def compare(folder, revised):
    from PIL import ImageChops
    from test_fidelity import f1

    name = "revised" if revised else "baseline"
    outlines, circles, labels = read(folder / f"{name}.svg")
    if len(circles) != 8 or len(outlines) != 48:
        raise ValueError("Unexpected count of geometry strokes or callout circles")
    reference_geometry, expected = reference(revised)
    _, _, calibrated = read(folder / "lettering.svg")
    if len(calibrated) != 48:
        raise ValueError("Expected 48 reference glyph runs")
    target = calibrated[24:] if revised else calibrated[:24]
    required = sorted(value for _, _, _, value in expected)
    if (
        sorted(k for k, _ in labels) != required
        or sorted(k for k, _ in target) != required
    ):
        raise ValueError("Missing, stale or extra label")

    def strokes(rows):
        return [s for _, parts in rows for s in parts]

    actual_geometry = raster(outlines, circles)
    actual_text = raster(strokes(labels))
    target_text = raster(strokes(target), offset=400 * revised)
    actual = ImageChops.lighter(actual_geometry, actual_text)
    target_frame = ImageChops.lighter(reference_geometry, target_text)
    ImageChops.invert(actual).save(folder / f"{name}.png")
    gaps = []
    centers = []
    for value, lines in labels:
        x, y, _h, _ = next(e for e in expected if e[-1] == value)
        points = [p for line in lines for p in line]
        center = complex(x / 4, y / 4)
        bounds = complex(
            (min(p.real for p in points) + max(p.real for p in points)) / 2,
            (min(p.imag for p in points) + max(p.imag for p in points)) / 2,
        )
        centers.append(abs(bounds - center))
        if value.startswith(("V-", "HV-")):
            bubble, radius = min(
                ((complex(u, -v), radius) for u, v, radius in circles),
                key=lambda pair: abs(pair[0] - center),
            )
            gaps.append(radius - max(abs(p - bubble) for p in points))
    return {
        "labels": len(labels),
        "circles": len(circles),
        "strokes": len(outlines),
        "outline_f1": f1(actual_geometry, reference_geometry),
        "glyph_f1": f1(actual_text, target_text),
        "combined_f1": f1(actual, target_frame),
        "missing_label_f1": f1(raster(strokes(labels[1:])), target_text),
        "worst_center_error": max(centers),
        "min_bubble_clearance": min(gaps),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument(
        "--dwg2svg",
        type=Path,
        help="Generate new files in an empty directory. Omit to rescore.",
    )
    args = cli.parse_args()
    if args.dwg2svg:
        args.directory.mkdir(parents=True, exist_ok=True)
        if any(args.directory.iterdir()):
            cli.error("Expected empty directory")
        generate(args.directory, args.dwg2svg)
        calibration(args.directory, args.dwg2svg)
    for revised in (False, True):
        result = compare(args.directory, revised)
        print("revised" if revised else "baseline", json.dumps(result))
        if (
            min(result["outline_f1"], result["glyph_f1"], result["combined_f1"]) < 0.99
            or result["worst_center_error"] > 0.25
            or result["missing_label_f1"] >= 0.99
            or result["min_bubble_clearance"] <= 0
        ):
            raise SystemExit("Visual check failed")
