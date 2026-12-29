"""Fictional change exercise. Run with the exchange extra installed."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from semdio import Drawing, Review, Session
from semdio.cad_review import propose_edits
from semdio.exchange import export_drawing, open_drawing
from semdio.handoff import issue
from semdio.review import source_digest

source = Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
drawing = Drawing(json.loads(source.read_text()))
digest = source_digest(source)

with TemporaryDirectory() as temp:
    work = Path(temp)
    export_drawing(drawing, work, formats=("dxf",))
    original = work / "drawing.dxf"
    copy = work / "draft.dxf"
    doc = ezdxf.readfile(original)
    for ref in doc.modelspace().query("INSERT"):
        key = ref.get_attrib_text("ID")
        if key == "tank":
            ref.translate(20, 0, 0)
        if key == "valve":
            ref.get_attrib("TAG").dxf.text = "HV-102"
    doc.saveas(copy)
    proposed = propose_edits(original, copy)
    expected = [
        {"op": "move", "id": "tank", "value": [120, 100]},
        {"op": "rename", "id": "valve", "value": "HV-102"},
    ]
    if proposed != expected:
        raise ValueError("Unexpected proposal")
    revised = Session(open_drawing(original)).commit(proposed)
    assert revised.route("feed")[0] == [160, 100]
    review = Review(revised, digest)
    # Explicit fixture decisions for a synthetic model only.
    for kind, key in [
        ("object", "tank"),
        ("object", "outlet"),
        ("object", "valve"),
        ("stream", "water"),
        ("connection", "feed"),
    ]:
        review.decide(kind, key, "approved", "Fixture reviewer", "Synthetic change 1")
    print(
        "Synthetic handoff SHA-256", issue(revised, review, source, work / "issue.zip")
    )
