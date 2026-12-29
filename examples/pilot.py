"""Run from a source checkout with the candidate Python package installed."""
import json
from pathlib import Path

from semdio import Drawing, Project, Session


def feed():
    path = Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
    drawing = Drawing(json.loads(path.read_text(encoding="utf-8")))
    drawing.add("out", "OP-10", "coupling", 550, 100, "boundary")
    drawing.connect("tail", "valve", "out", "water", "Feed")
    return drawing


def downstream():
    drawing = Drawing.create("Downstream")
    drawing.add("in", "OP-10", "coupling", 50, 100, "boundary")
    drawing.add("v", "HV-102", "gate_valve", 250, 100, "valve")
    drawing.connect("leg", "in", "v", "water", "Feed")
    return drawing


session = Session(feed())
session.commit([dict(op="move", id="tank", value=[150, 100])])
restored = Session.loads(session.dumps())
assert restored.undo().route("feed")[0] == [140, 100]
project = Project({"A": restored.redo(), "B": downstream()})
project.identify("equipment-1", [("A", "tank")], evidence="Register row 1")
project.rename("equipment-1", "TK-201")
project.edit("B", [dict(op="replace", id="v", value="ball_valve")])
ends = (("A", "out"), ("B", "in"))
project.link(*ends, status="inferred", evidence="Matching continuation label")
assert len(project.connected("A", "feed")) == 2
project.confirm(*ends, evidence="Checked both sheets against the register")
saved = Project.loads(project.dumps())
assert saved.sheet("A").parts["outlet"]["tag"] == "TK-201-N1"
assert saved.sheet("A").route("feed")[0] == [190, 100]
assert len(saved.connected("A", "feed")) == 3
print(saved.connected("A", "feed"))
