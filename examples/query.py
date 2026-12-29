"""Run from the candidate checkout with Python 3.12+ and Semdio installed."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import assert_type

from semdio import Drawing, Part, RevisionDiff, Selection


def main() -> None:
    source = Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
    drawing = Drawing.from_json(source.read_text(encoding="utf-8"))
    valve = assert_type(drawing.get("HV-101"), Part)
    assert drawing.find("HV-*").ids == (valve.id,)
    print(drawing.summary())

    revised, _ = drawing.edit("insert", "water", "HV-103", line="feed", segment=0)
    revised, _ = revised.edit("rename", valve.id, "HV-102")
    changes = assert_type(drawing.diff(revised), RevisionDiff)
    path = assert_type(revised.path("T-101", "HV-102"), Selection)
    assert changes.added.tags == ("HV-103",)
    assert changes.renamed[0].before == valve
    assert path.tags == ("T-101", "HV-103", "HV-102")
    assert not revised.check().errors
    print("Pipe path:", path.tags)
    with TemporaryDirectory() as folder:
        register = Path(folder) / "valves.csv"
        revised.valves.to_csv(register, columns=["id", "tag", "kind"])
        print(register.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
