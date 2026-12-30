"""Audit local LibreDWG round trips. Produces counts only. Never replaces a drawing."""

import argparse
import io
import json
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import ezdxf
from ezdxf.lldxf.tagwriter import TagCollector
from semdio.hybrid import Hybrid

VERSIONS = {"r2000": b"AC1015", "r2013": b"AC1027", "r2018": b"AC1032"}


def entities(doc):
    """Collect normalized entity tags, including block definitions and attached attributes."""
    return {
        entity.dxf.handle: (entity.dxftype(), tuple(TagCollector.dxftags(entity)))
        for block in doc.blocks
        for entity in block
    }


def changes(a, b):
    """Count distinct affected entities. Missing fields are separate from value drift."""
    result = Counter()

    def group(tags):
        fields = defaultdict(list)
        for code, value in tags:
            fields[code].append(value)
        return fields

    for key in a.keys() & b.keys():
        if a[key] == b[key]:
            continue
        old, new = group(a[key][1]), group(b[key][1])
        flags = set()
        if old[1] != new[1] or old[3] != new[3]:
            flags.add("text_or_name")
        if old[8] != new[8]:
            flags.add("layer")
        if a[key][0] != b[key][0]:
            flags.add("entity_type")
        for code in (*range(10, 60), *range(110, 150), *range(210, 240)):
            left, right = old.get(code, ()), new.get(code, ())
            if len(left) != len(right):
                flags.add("numeric_field_count")
            elif left != right:
                flags.add("numeric_value")
                if any(abs(x - y) > 1e-8 for x, y in zip(left, right, strict=True)):
                    flags.add("numeric_delta_gt_1e_minus_8")
        result.update(flags or {"other_only"})
    return dict(result)


def field_counts(a, b):
    """Count group-code occurrences added or removed on matching entity handles."""
    added, removed = Counter(), Counter()
    for key in a.keys() & b.keys():
        if a[key] == b[key]:
            continue
        old = Counter(code for code, _ in a[key][1])
        new = Counter(code for code, _ in b[key][1])
        for target, kind, delta in (
            (added, b[key][0], new - old),
            (removed, a[key][0], old - new),
        ):
            for code, count in delta.items():
                target[f"{kind}/{code}"] += count
    return dict(
        added=dict(sorted(added.items())), removed=dict(sorted(removed.items()))
    )


def _path_zero(xml):
    """Ignore only negative integer zero tokens in ezdxf-generated path coordinates."""
    return re.sub(
        r' d="[^"]*"', lambda m: re.sub(r'(?<= )-0(?= |")', "0", m.group()), xml
    )


def _path_changes(old, new, left, right, xa, xb):
    """Attribute changed path coordinates only when draw order and handles agree."""
    from xml.etree import ElementTree as ET

    def paths(xml):
        return [p.get("d") for p in ET.fromstring(_path_zero(xml)).findall(".//{*}path")]

    a, b = paths(xa), paths(xb)
    if not len(left) == len(right) == len(a) == len(b):
        return None
    changed = set()
    for lrec, rrec, x, y in zip(left, right, a, b, strict=True):
        handle = lrec.handle
        if not handle or handle != rrec.handle:
            return None
        if x != y:
            changed.add(handle)
    kinds = Counter()
    for key in changed:
        before, after = old.entitydb.get(key), new.entitydb.get(key)
        if before is None or after is None or before.dxftype() != after.dxftype():
            return None
        kinds[before.dxftype()] += 1
    return dict(kinds)


def visual_compare(old, new, pixels):
    """Compare model space in a shared window before audit repairs."""
    from ezdxf.addons.drawing import Frontend, RenderContext, layout, svg
    from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration, ImagePolicy
    from ezdxf.math import BoundingBox2d
    from PIL import Image, ImageChops
    from resvg_py import svg_to_bytes

    if not 256 <= pixels <= 8192:
        raise ValueError("Expected a long edge from 256 to 8192 pixels")

    class Monitor(Frontend):
        def skip_entity(self, entity, msg):
            if msg != "invisible":
                self.skipped[entity.dxftype()] += 1

        def draw_image_entity(self, entity, properties):
            self.skipped["IMAGE"] += 1

    def collect(doc):
        out = svg.SVGBackend()
        view = Monitor(
            RenderContext(doc),
            out,
            config=Configuration(
                background_policy=BackgroundPolicy.WHITE,
                image_policy=ImagePolicy.IGNORE,
            ),
        )
        view.skipped = Counter()
        view.draw_layout(doc.modelspace())
        return out, dict(view.skipped)

    a, sa = collect(old)
    b, sb = collect(new)
    box = BoundingBox2d()
    for backend in (a, b):
        bounds = backend.player().bbox()
        if bounds.has_data:
            box.extend([bounds.extmin, bounds.extmax])
    if not box.has_data or max(box.size) <= 0:
        return dict(status="inconclusive", skipped=[sa, sb])
    box.grow(max(box.size) * 0.02)
    scale = 400 / max(box.size)
    page = layout.Page(box.size.x * scale, box.size.y * scale)

    def render(backend):
        xml = backend.get_string(
            page,
            settings=layout.Settings(
                fit_page=False, scale=scale, output_coordinate_space=1_000_000
            ),
            render_box=box,
            xml_declaration=False,
        )
        size = {"width": pixels} if box.size.x >= box.size.y else {"height": pixels}
        png = svg_to_bytes(
            svg_string=xml, dpi=96, background="#ffffff", skip_system_fonts=True, **size
        )
        with Image.open(io.BytesIO(png)) as image:
            return xml, image.convert("RGB")

    xa, ia = render(a)
    xb, ib = render(b)
    diff = ImageChops.difference(ia, ib)
    r, g, blue = diff.split()
    delta = ImageChops.lighter(r, ImageChops.lighter(g, blue))
    counts = delta.histogram()
    changed = sum(counts[1:])
    blank = [im.getextrema() == ((255, 255),) * 3 for im in (ia, ib)]
    same_paths = xa == xb or _path_zero(xa) == _path_zero(xb)
    status = "match"
    if changed or not same_paths:
        status = "different"
    elif any(blank) or sa or sb:
        status = "inconclusive"
    return dict(
        status=status,
        path_changes={}
        if same_paths
        else _path_changes(old, new, a.records, b.records, xa, xb),
        svg_equal=xa == xb,
        svg_equal_except_signed_zero=same_paths,
        size=ia.size,
        blank=blank,
        skipped=[sa, sb],
        changed_pixels=changed,
        delta_gt_8=sum(counts[9:]),
        bbox=delta.getbbox(),
    )


def compare(source: bytes, result: bytes, *, pixels=None):
    before = Hybrid(source)
    old = ezdxf.read(io.StringIO(source.decode(), newline=None))
    new = ezdxf.read(io.StringIO(result.decode(), newline=None))
    a, b = entities(old), entities(new)
    changed = Counter(a[k][0] for k in a.keys() & b.keys() if a[k] != b[k])
    model = links = bindings = False
    try:
        after = Hybrid(result)
        model = before.snapshot().plant == after.snapshot().plant
        links = before._data == after._data
        bindings = before._bindings == after._bindings
    except (KeyError, ValueError, TypeError, IndexError):
        pass
    headers = set(old.header.varnames()) | set(new.header.varnames())
    different = {key for key in headers if old.header.get(key) != new.header.get(key)}
    graphics = {} if pixels is None else {"visual": visual_compare(old, new, pixels)}
    audit = new.audit()
    return dict(
        **graphics,
        model_equal=model,
        record_equal=links,
        bindings_equal=bindings,
        header_changes=len(different),
        changed_settings=sorted(
            different
            & {
                "$DIMSTYLE",
                "$CECOLOR",
                "$INSUNITS",
                "$LUNITS",
                "$MEASUREMENT",
                "$CLAYER",
                "$TEXTSTYLE",
                "$UCSNAME",
                "$PUCSNAME",
                "$INTERFERECOLOR",
            }
        ),
        entities=len(a),
        missing=len(a.keys() - b.keys()),
        added=len(b.keys() - a.keys()),
        changed=dict(changed),
        differences=changes(a, b),
        field_counts=field_counts(a, b),
        errors=len(audit.errors),
        fixes=len(audit.fixes),
    )


def probe(source: bytes, version: str, *, pixels=None):
    """Run both tools in a private temporary directory and discard all intermediate files."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "input.dxf").write_bytes(source)
        diagnostics = []
        for command in (
            ["dxf2dwg", "--as", version, "-o", "drawing.dwg", "input.dxf"],
            ["dwg2dxf", "-o", "output.dxf", "drawing.dwg"],
        ):
            process = subprocess.run(
                command, cwd=root, capture_output=True, timeout=90, check=True
            )
            diagnostics.extend(
                line
                for line in (process.stdout + process.stderr).splitlines()
                if line.strip() and not line.startswith((b"Reading ", b"Writing "))
            )
        with (root / "drawing.dwg").open("rb") as f:
            if f.read(6) != VERSIONS[version]:
                raise ValueError("DWG version mismatch")
        return dict(
            version=version,
            diagnostics=len(diagnostics),
            **compare(source, (root / "output.dxf").read_bytes(), pixels=pixels),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--version", choices=VERSIONS, default="r2018")
    parser.add_argument(
        "--pixels",
        type=int,
        help="Also compare model space at this long-edge resolution (256-8192)",
    )
    args = parser.parse_args()
    review = False
    for i, path in enumerate(args.files, 1):
        try:
            report = probe(path.read_bytes(), args.version, pixels=args.pixels)
            report["review"] = (
                (args.pixels is not None and report["visual"]["status"] != "match")
                or not all(
                    report[k] for k in ("model_equal", "record_equal", "bindings_equal")
                )
                or any(
                    report[k]
                    for k in (
                        "header_changes",
                        "missing",
                        "added",
                        "changed",
                        "errors",
                        "fixes",
                        "diagnostics",
                    )
                )
            )
        except Exception as exc:
            report = {"review": True, "failure": type(exc).__name__}
        print(json.dumps(dict(index=i, **report)), flush=True)
        review |= report["review"]
    return int(review)


if __name__ == "__main__":
    raise SystemExit(main())
