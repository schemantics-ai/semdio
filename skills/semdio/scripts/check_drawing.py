"""Read a Semdio JSON file and print a compact register to stdout."""

import json
import sys
from pathlib import Path

from semdio import Drawing, inspect_drawing


def report(path):
    drawing = Drawing(json.loads(path.read_text(encoding="utf-8")))
    drawing.validate()
    index = inspect_drawing(drawing.plant)
    return {
        "parts": {
            key: {field: part.get(field) for field in ("tag", "group", "owner")}
            for key, part in drawing.parts.items()
        },
        "segments": drawing.records()["connections"],
        "components": index["components"],
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: check_drawing.py DRAWING.json")
    print(json.dumps(report(Path(sys.argv[1])), indent=2, allow_nan=False))
