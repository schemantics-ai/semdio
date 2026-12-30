"""Minimal agent example. Run with PYTHONPATH=python in an empty output folder."""

import json
from pathlib import Path

from semdio import Drawing
from semdio_render import export


def author():
    d = Drawing.create("Transfer")
    # Stable IDs differ from printed tags. Sheet Y increases downwards.
    d.add(
        "tank", "T-1", "tank", 80, 80, "equipment", width=80, height=100, showTag=True
    )
    d.nozzle("n1", "tank", "N1", [40, 0])
    d.add(
        "v",
        "HV-1",
        "gate_valve",
        200,
        80,
        "valve",
        width=24,
        height=16,
        displayFields=["HV-1"],
        fieldLayout=[[0, -18, 5, 0]],
    )
    # Create endpoints first. Refer to the nozzle by ID, never its displayed name.
    d.connect("feed", "n1", "v", "s", "Supply", end_offset=[-12, 0])
    d.validate()
    return d


def write(folder):
    folder = Path(folder)
    folder.mkdir()
    model = folder / "sheet.json"
    model.write_text(json.dumps(author().plant), encoding="utf-8")
    original = Drawing.from_json(model.read_text(encoding="utf-8"))
    edited = original.transaction(
        [
            {"op": "move", "id": "v", "value": [210, 80]},
            {"op": "rename", "id": "v", "value": "HV-2"},
        ]
    )
    (folder / "edited.json").write_text(json.dumps(edited.plant), encoding="utf-8")
    for name, drawing in (("sheet", original), ("edited", edited)):
        export(drawing, {}).saveas(folder / f"{name}.dxf")


if __name__ == "__main__":
    import sys

    write(sys.argv[1])
