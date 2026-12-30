"""Fixed synthetic references drawn independently in sheet coordinates.

Install Pillow for this optional check. Each case is a separate page, 4 pixels
per drawing unit. Compare DXF curves after disk readback with a tolerance of
one pixel. These cases measure outline geometry. Text is checked separately.
"""

import tempfile
import unittest
from pathlib import Path

import ezdxf
from ezdxf import disassemble
from ezdxf.path import make_path
from semdio import Drawing
from semdio_render import Shape, export

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:
    Image = None


def page():
    return Image.new("L", (1600, 880))


def recovered(doc):
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / "sheet.dxf"
        doc.saveas(output)
        checked = ezdxf.readfile(output)
    if checked.units != 0 or checked.audit().errors:
        raise ValueError("Invalid DXF or implicit physical units")
    image = page()
    brush = ImageDraw.Draw(image)
    for e in disassemble.recursive_decompose(checked.modelspace()):
        if e.dxftype() == "ATTRIB" and e.is_invisible:
            continue
        points = make_path(e).flattening(distance=0.01)
        brush.line([(round(4 * v.x), round(-4 * v.y)) for v in points], fill=255)
    return image


def f1(predicted, target):
    def hits(a, b):
        area = a.histogram()[255]
        if not area:
            return 0
        enlarged = b.filter(ImageFilter.MaxFilter(3))
        return (
            Image.composite(enlarged, Image.new("L", a.size), a).histogram()[255] / area
        )

    p, r = hits(predicted, target), hits(target, predicted)
    return 2 * p * r / (p + r) if p + r else 0


def cases():
    # A panel of 12 independent control assemblies, before and after moving
    # every valve. The expected geometry is drawn in pixels without model reads.
    d = Drawing.create("Control panel")
    for n in range(12):
        x, y = 65 + n % 4 * 92, 52 + n // 4 * 67
        d.add(f"v{n}", f"FV-{n}", "control_valve", x, y, "valve", width=24, height=14)
        d.actuator(f"a{n}", f"v{n}", f"AY-{n}", [0, -30], width=24, height=12)
        d.add(
            f"p{n}",
            f"FY-{n}",
            "positioner",
            x - 44,
            y - 30,
            "instrument",
            positionsValve=f"v{n}",
            shape="circle",
        )
        d.connect(
            f"s{n}",
            f"p{n}",
            f"a{n}",
            f"g{n}",
            f"Command-{n}",
            mode="signal",
            start_offset=[8, 0],
            end_offset=[-12, 0],
        )
    for delta in (0, 10):
        expected = page()
        b = ImageDraw.Draw(expected)
        for n in range(12):
            x, y = 260 + 368 * (n % 4), 208 + 268 * (n // 4)
            if delta:
                d, _ = d.edit("move", f"v{n}", [x // 4 + delta, y // 4])
            u = x + 4 * delta
            b.polygon(
                [
                    (u - 48, y + 28),
                    (u - 48, y - 28),
                    (u + 48, y + 28),
                    (u + 48, y - 28),
                ],
                outline=255,
            )
            b.rectangle((u - 48, y - 144, u + 48, y - 96), outline=255)
            b.line((u, y - 96, u, y), fill=255)
            b.ellipse((x - 208, y - 152, x - 144, y - 88), outline=255)
            b.line((x - 144, y - 120, u - 48, y - 120), fill=255)
        yield f"controls-{delta}", export(d), expected
    d = Drawing.create("Transfer")
    d.add("vessel", "T-01", "tank", 90, 100, "equipment", width=60, height=100)
    d.nozzle("n", "vessel", "N1", [30, 0])
    d.add("v", "V-1", "gate_valve", 320, 100, "valve", width=40, height=24)
    d.connect("l", "n", "v", "feed", "Inlet")
    for dx in (0, 25):
        model, _ = d.edit("move", "vessel", [90 + dx, 100])
        expected = page()
        b = ImageDraw.Draw(expected)
        b.rectangle((240 + 4 * dx, 200, 480 + 4 * dx, 600), outline=255)
        b.line([(472 + 4 * dx, 400), (1280, 400)], fill=255)
        b.polygon([(1200, 448), (1200, 352), (1360, 448), (1360, 352)], outline=255)
        yield f"feed-{dx}", export(model), expected
    d = Drawing.create("Panel")
    expected = page()
    b = ImageDraw.Draw(expected)
    for i in range(3):
        x = 70 + i * 120
        d.add(
            f"p{i}",
            f"PI-{i}",
            "pressure_indicator",
            x,
            90,
            "instrument",
            width=70,
            height=70,
            shape="square_circle",
        )
        box = (x * 4 - 140, 220, x * 4 + 140, 500)
        b.rectangle(box, outline=255)
        b.ellipse(box, outline=255)
        b.line([(x * 4 - 140, 360), (x * 4 + 140, 360)], fill=255)
    yield "repeated panel", export(d), expected
    d = Drawing.create("Cap")
    d.add("f", "F1", "filter", 200, 100, "fitting", angle=90, shape="cap")
    cap = Shape().arc((0, 0), 40, 0, 180).line((-40, 0), (40, 0))
    expected = page()
    b = ImageDraw.Draw(expected)
    b.arc((640, 240, 960, 560), -90, 90, fill=255)
    b.line([(800, 240), (800, 560)], fill=255)
    yield "rotated custom arc", export(d, shapes={"cap": cap}), expected
    d = Drawing.create("Hopper")
    d.add(
        "h",
        "H1",
        "tank",
        160,
        90,
        "equipment",
        width=100,
        height=130,
        outline=[[110, 25], [210, 25], [210, 130], [160, 155], [110, 130]],
    )
    moved, _ = d.edit("move", "h", [280, 100])
    expected = page()
    ImageDraw.Draw(expected).polygon(
        [(920, 140), (1320, 140), (1320, 560), (1120, 660), (920, 560)], outline=255
    )
    yield "relocated polygon", export(moved), expected


@unittest.skipIf(Image is None, "Install Pillow for pixel checks")
class Fidelity(unittest.TestCase):
    def test_reference_pages(self):
        for name, doc, expected in cases():
            with self.subTest(name=name):
                actual = recovered(doc)
                score = f1(actual, expected)
                print(name, round(score, 6))
                self.assertGreaterEqual(score, 0.99)
                shifted = page()
                shifted.paste(actual, (12, 12))
                self.assertLess(f1(shifted, expected), 0.99)
