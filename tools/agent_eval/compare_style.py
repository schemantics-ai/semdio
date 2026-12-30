"""Compare existing paired DXF outputs without running any agent code."""

import argparse
import json
from pathlib import Path

from assembly import models
from check_style_visual import compare, raster
from style import audit


def compare_pair(folder, pair, *, cold=False):
    images = {}
    if cold:
        from cold import sheets
        from cold_report import verify

        inputs = sheets(pair)
    else:
        inputs = models(pair)
    for phase, model in inputs.items():
        for arm in ("A", "C"):
            source = folder / f"{arm}{pair}" / f"{phase}.dxf"
            if cold:
                verify(model, source)
            else:
                issues = audit(model, source)["issues"]
                if issues:
                    raise ValueError((source, issues))
            images[arm, phase] = raster(source, 520, 500)
    for arm in ("A", "C"):
        images[arm, "delta"] = images[arm, "initial"] ^ images[arm, "revision"]
    return {
        name: compare(images["A", name], images["C", name])
        for name in ("initial", "revision", "delta")
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("pairs", nargs="+", type=int)
    parser.add_argument("--cold", action="store_true")
    args = parser.parse_args()
    for pair in args.pairs:
        scores = compare_pair(args.folder, pair, cold=args.cold)
        print(pair, json.dumps(scores))
        if any(v["pixel"] < 0.99 for v in scores.values()):
            raise SystemExit("Visual disagreement")
