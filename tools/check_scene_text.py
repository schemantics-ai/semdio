"""Compare SVG text to glyph outlines from a reopened DXF, without any symbols."""

import argparse
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import ezdxf
import resvg_py
from check_reference_visual import ink, score
from ezdxf.addons.drawing import Frontend, RenderContext, config, layout, svg
from ezdxf.math import BoundingBox2d
from PIL import Image
from scene_svg import render_scene
from semdio import Drawing
from semdio_render import export, scene_geometry

SIZE = (900, 450)


def raster(markup, font):
    root = ET.fromstring(markup)
    root.set("width", str(SIZE[0]))
    root.set("height", str(SIZE[1]))
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    markup = ET.tostring(root, encoding="unicode")
    data = resvg_py.svg_to_bytes(
        svg_string=markup,
        width=SIZE[0],
        height=SIZE[1],
        background="#ffffff",
        skip_system_fonts=True,
        font_files=[str(font)],
    )
    return ink(Image.open(BytesIO(data)).convert("RGB"))


def check(font):
    d = Drawing.create("Text")
    d.plant["sheets"]["D01"] = {}
    notes = {
        "texts": [
            [260, 110, 28, "HV-101", 0],
            [260, 270, 21, "Feed 120-A", 0],
            [630, 225, 24, "TI-301", 270],
            [790, 225, 16, "N-4", 90],
        ]
    }
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "notes.dxf"
        export(d, notes).saveas(path)
        doc = ezdxf.readfile(path)
    ctx = RenderContext(doc)
    texts = doc.modelspace().query("TEXT")
    assert len(texts) == 4
    if any(ctx.resolve_all(t).font.filename != font.name for t in texts):
        raise ValueError("Pass the same TTF file that ezdxf resolves for Standard")
    backend = svg.SVGBackend()
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.WHITE)
    Frontend(ctx, backend, config=cfg).draw_layout(doc.modelspace())
    w, h = SIZE
    reference = raster(
        backend.get_string(
            layout.Page(w, h), render_box=BoundingBox2d([(0, -h), (w, 0)])
        ),
        font,
    )
    markup = render_scene(scene_geometry(d, notes), (0, 0, w, h))
    actual = raster(markup, font)
    root = ET.fromstring(markup)
    for node in root.iterfind(".//{*}text"):
        node.set("font-size", node.get("data-cap-height"))
        node.attrib.pop("y")
        node.set("dominant-baseline", "central")
    stale = raster(ET.tostring(root, encoding="unicode"), font)
    for name, box in [
        ("full", (0, 0, w, h)),
        ("horizontal", (0, 0, 520, h)),
        ("rotated", (520, 0, w, h)),
    ]:
        x, y, r, b = box
        window = reference[y:b, x:r]
        before = score(window, stale[y:b, x:r])["f1"]
        after = score(window, actual[y:b, x:r])
        print(name, before, after)
        if after["f1"] < 0.99 or before >= 0.99:
            raise ValueError(f"Text agreement or negative control failed for {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("font", type=Path)
    check(parser.parse_args().font)
