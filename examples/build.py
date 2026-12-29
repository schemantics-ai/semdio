"""Write a synthetic tank, outlet and valve to standard output as Plant v1 JSON."""

import json
import sys

from semdio import Drawing


def water_supply():
    d = Drawing.create("Water supply")
    d.add("tank", "T-101", "tank", 100, 100, "equipment", width=80, height=100)
    d.nozzle("outlet", "tank", "N1", [40, 0])
    d.add("valve", "HV-101", "gate_valve", 400, 100, "valve")
    d.connect("feed", "outlet", "valve", "water", "Feed")
    d.validate()
    return d


if __name__ == "__main__":
    json.dump(water_supply().plant, sys.stdout, indent=2, allow_nan=False)
    print()
