"""Create a revised feed drawing and derive two registers from the reopened JSON."""

import argparse
import csv
import json
from pathlib import Path

from build import water_supply
from semdio import Drawing, inspect_drawing


def revise(folder):
    original = water_supply()
    split, inserted = original.edit("insert", "water", "HV-103", line="feed", segment=0)
    moved, _ = split.edit("move", "tank", [140, 100])
    revised, _ = moved.edit("rename", "valve", "HV-102")

    folder.mkdir(parents=True, exist_ok=False)
    for name, drawing in (("before", original), ("after", revised)):
        (folder / f"{name}.json").write_text(
            json.dumps(drawing.plant, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )

    reopened = Drawing(json.loads((folder / "after.json").read_text(encoding="utf-8")))
    # Insertion deliberately changes connectivity. Only compare the later edits
    # against the model that already contains the new valve.
    index = inspect_drawing(reopened.plant, split.plant)
    pipes = [row for row in reopened.records()["connections"] if row["mode"] == "pipe"]
    endpoints = {(row["start"], row["end"]) for row in pipes}
    if (
        len(pipes) != 2
        or endpoints != {("outlet", inserted), (inserted, "valve")}
        or len(index["components"]) != 1
        or reopened.position("outlet") != [180, 100]
        or reopened.parts["valve"]["tag"] != "HV-102"
    ):
        raise ValueError("Unexpected change to the Feed drawing")

    with (folder / "valves.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["id", "previous_tag", "current_tag", "change"])
        for key, part in reopened.parts.items():
            if part["group"] == "valve":
                old = original.parts.get(key, {}).get("tag", "")
                change = (
                    "added"
                    if not old
                    else "renamed"
                    if old != part["tag"]
                    else "unchanged"
                )
                writer.writerow([key, old, part["tag"], change])

    with (folder / "connections.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["line", "segment", "from_tag", "to_tag"])
        for row in pipes:
            start = reopened.parts[row["start"]]["tag"]
            end = reopened.parts[row["end"]]["tag"]
            writer.writerow([row["tag"], row["id"], start, end])
            print(f"{row['tag']}   {start} -> {end}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="New directory for the four files")
    revise(parser.parse_args().folder)
