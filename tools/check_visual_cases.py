"""Score frozen, independently drawn DXF pairs against complete model revisions."""

import argparse
import hashlib
import json
from collections import Counter
from importlib import import_module
from pathlib import Path

import ezdxf
import numpy as np
from check_style_visual import compare, raster
from dxf_export import verify
from ezdxf.disassemble import recursive_decompose
from PIL import Image
from semdio import Drawing
from semdio_render import export

CASES = ("panel", "header", "skid")
LIMIT = 0.99


def visible_text(path):
    doc = ezdxf.readfile(path)
    return Counter(
        e.dxf.text
        for e in recursive_decompose(doc.modelspace())
        if e.dxftype() in ("TEXT", "ATTRIB") and not getattr(e, "is_invisible", False)
    )


def measure(ref, actual, regions):
    results = {"sheet": compare(ref, actual)}
    for key, (x, y, u, v) in regions.items():
        if key in results or not (0 <= x < u <= 320 and 0 <= y < v <= 180):
            raise ValueError(f"Invalid region {key}")
        area = np.s_[6 * y : 6 * v, 6 * x : 6 * u]
        results[key] = compare(ref[area], actual[area])
    return results


def evaluate(case, out):
    folder = out / case
    folder.mkdir(parents=True, exist_ok=True)
    data = import_module("visual_cases." + case)
    digest = hashlib.sha256(Path(data.__file__).read_bytes()).hexdigest()
    if (
        digest
        != json.loads(Path(data.__file__).with_name("freeze.json").read_text())[case]
    ):
        raise ValueError(f"Fixture changed: {case}")
    result = {"fixture": digest}
    drawing = data.model()
    masks = {}
    for phase in ("before", "after"):
        if phase == "after":
            drawing = drawing.transaction(data.EDITS)
        source = folder / f"{phase}.json"
        source.write_text(json.dumps(drawing.plant, indent=2))
        drawing = Drawing.from_json(source.read_text())
        ref = folder / f"{phase}-reference.dxf"
        actual = folder / f"{phase}-semdio.dxf"
        data.reference(phase == "after").saveas(ref)
        candidate = export(drawing, data.STYLE, shapes=data.SHAPES)
        candidate.saveas(actual)
        readback = verify(
            drawing,
            actual,
            text_width=data.STYLE["textWidth"],
            signal_dash=data.STYLE["signalDash"],
            reference=candidate,
        )
        labels = visible_text(ref)
        if not labels or labels != visible_text(actual):
            raise ValueError(
                f"{case} {phase} unequal labels: {labels} vs {visible_text(actual)}"
            )
        a, b = raster(ref), raster(actual)
        masks[phase] = a, b
        scores = measure(a, b, data.REGIONS)
        control = compare(a, np.pad(a[:-6, :-6], ((6, 0), (6, 0))))["pixel"]
        if control >= LIMIT:
            raise ValueError("Failed to detect shifted reference")
        result[phase] = {
            "readback": readback,
            "labels": labels.total(),
            "shifted": control,
            "scores": scores,
        }
        # Black is common ink, red is missing, blue is extra.
        overlay = np.full((*a.shape, 3), 255, dtype=np.uint8)
        overlay[a & b] = 0
        overlay[a & ~b] = [220, 40, 20]
        overlay[b & ~a] = [10, 90, 245]
        Image.fromarray(overlay).save(folder / f"{phase}-difference.png")
    result["changed"] = compare(
        *(x ^ y for x, y in zip(masks["before"], masks["after"], strict=True))
    )
    return result


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    results = {}
    failed = []
    for case in CASES:
        try:
            item = evaluate(case, out)
        except ValueError as exc:
            results[case] = {"error": str(exc)}
            failed.append(case)
            continue
        results[case] = item
        scores = [item["changed"]]
        for phase in ("before", "after"):
            scores.extend(item[phase]["scores"].values())
        if min(score["pixel"] for score in scores) < LIMIT:
            failed.append(case)
    report = json.dumps(results, indent=2)
    (out / "results.json").write_text(report + "\n")
    print(report)
    if failed:
        raise SystemExit(f"Visual or record mismatch: {failed}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    main(parser.parse_args().out)
