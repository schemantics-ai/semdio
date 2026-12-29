"""Move a tank and rename its valve in a synthetic single-sheet plant."""

import json

from semdio import Drawing

drawing = Drawing.create("Water supply")
drawing.add("tank", "T-101", "tank", 100, 100, "equipment", width=80, height=100)
drawing.nozzle("outlet", "tank", "N1", [40, 0])
drawing.add("valve", "HV-101", "gate_valve", 400, 100, "valve")
drawing.connect("feed", "outlet", "valve", "water", "Feed")
drawing.validate()

moved, _ = drawing.edit("move", "tank", [140, 100])
edited, _ = moved.edit("rename", "valve", "HV-102")
saved = json.dumps(edited.plant)
reopened = Drawing(json.loads(saved))
reopened.validate()

assert drawing.route("feed")[0] == [140, 100]
assert reopened.route("feed")[0] == [180, 100]
assert reopened.parts["outlet"]["owner"] == "tank"
assert reopened.plant["lines"]["feed"]["end"] == "valve"
assert reopened.parts["valve"]["tag"] == "HV-102"
assert reopened.records() == edited.records()
print("Feed: T-101 / N1 ->", reopened.parts["valve"]["tag"])
