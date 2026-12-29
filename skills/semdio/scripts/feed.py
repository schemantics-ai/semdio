"""Create a synthetic feed line and verify it after a JSON round trip."""

import json
import sys
from pathlib import Path

from semdio import Drawing, inspect_drawing


def main(output):
    d = Drawing.create("Water supply")
    d.add("tank", "T-101", "tank", 100, 100, "equipment", width=80, height=100)
    d.nozzle("outlet", "tank", "N1", [40, 0])
    d.add("valve", "HV-101", "gate_valve", 400, 100, "valve")
    d.connect("feed", "outlet", "valve", "water", "Feed")
    d.validate()
    split, new_id = d.edit("insert", "water", "HV-103", line="feed", segment=0)
    moved, _ = split.edit("move", "tank", [140, 100])
    edited, _ = moved.edit("rename", "valve", "HV-102")
    inspect_drawing(edited.plant, split.plant)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(edited.plant, handle, indent=2, allow_nan=False)

    loaded = Drawing(json.loads(output.read_text(encoding="utf-8")))
    loaded.validate()
    rows = loaded.records()["connections"]
    if (
        loaded.plant != edited.plant
        or loaded.position("outlet") != [180, 100]
        or len(rows) != 2
        or {(r["start"], r["end"]) for r in rows}
        != {("outlet", new_id), (new_id, "valve")}
        or loaded.parts["valve"]["tag"] != "HV-102"
    ):
        raise ValueError("Unexpected drawing after reopening")
    for row in rows:
        start = loaded.parts[row["start"]]["tag"]
        end = loaded.parts[row["end"]]["tag"]
        print(f"{row['tag']}   {start} → {end}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: feed.py NEW_FILE.json")
    sys.stdout.reconfigure(encoding="utf-8")
    main(Path(sys.argv[1]))
