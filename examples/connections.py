"""Validate JSON on stdin and write a connection register to stdout."""

import csv
import json
import sys

from semdio import Drawing, inspect_drawing


def export(plant, output):
    drawing = Drawing(plant)
    index = inspect_drawing(plant)
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        ["segment", "line", "from_id", "to_id", "to_tag", "start_x", "start_y"]
    )
    for row in index["lines"]:
        x, y = drawing.route(row["id"])[0]
        writer.writerow(
            [
                row["id"],
                row["tag"],
                row["start"],
                row["end"],
                drawing.parts[row["end"]]["tag"],
                x,
                y,
            ]
        )


if __name__ == "__main__":
    export(json.load(sys.stdin), sys.stdout)
