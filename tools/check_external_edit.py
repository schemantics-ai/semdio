"""Exercise a real QCAD save and move on one generated tank fixture."""

import argparse
import base64
import json
import subprocess
from pathlib import Path

import ezdxf
from semdio import Drawing, Session
from semdio.cad_review import propose_edits, review_positions
from semdio.exchange import export_drawing, open_drawing


def evidence(path):
    """Compare selected facts about this fixture only. Never authorize an import."""
    doc = ezdxf.readfile(path)
    if doc.units or doc.audit().errors:
        raise ValueError("Unexpected scale or invalid DXF")
    blocks = {}
    positions = {}
    handles = {}
    routes = []
    labels = []
    for e in doc.modelspace():
        if e.dxftype() in ("INSERT", "LWPOLYLINE"):
            chunks = e.get_xdata("SEMDIO_V1")
            binding = json.loads(
                base64.b64decode("".join(t.value for t in chunks), validate=True)
            )
        if e.dxftype() == "INSERT":
            key = e.get_attrib_text("ID")
            if not key or key in blocks or len(e.attribs) != 2:
                raise ValueError("Missing or ambiguous ID")
            positions[key] = tuple(e.dxf.insert)
            handles[key] = e.dxf.handle
            (outline,) = list(doc.blocks[e.dxf.name])
            blocks[key] = (
                binding,
                e.dxf.name,
                (e.dxf.xscale, e.dxf.yscale, e.dxf.zscale, e.dxf.rotation),
                sorted(
                    (a.dxf.tag, a.dxf.text, a.is_invisible, tuple(a.dxf.insert))
                    for a in e.attribs
                ),
                outline.closed,
                tuple(map(tuple, outline.get_points())),
            )
        elif e.dxftype() == "LWPOLYLINE":
            routes.append(
                (
                    binding,
                    tuple(e.get_xdata("SEMDIO")),
                    tuple(map(tuple, e.get_points())),
                )
            )
        elif e.dxftype() == "TEXT":
            labels.append((e.dxf.text, tuple(e.dxf.insert)))
        else:
            raise ValueError("Unexpected modelspace entity")
    return (
        (blocks, routes, labels),
        positions,
        handles,
        dict(doc.header.custom_vars).get("Semdio"),
    )


def run(out, qcad):
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source, saved, moved = [
        out / name for name in ("drawing.dxf", "saved.dxf", "moved.dxf")
    ]
    fixture = Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
    model = Drawing.from_json(fixture.read_text(encoding="utf-8"))
    export_drawing(model, out, formats="dxf")
    with (out / "qcad.log").open("w") as log:
        subprocess.run(
            [
                qcad.resolve(),
                "-no-dock-icon",
                "-no-gui",
                "-allow-multiple-instances",
                "-autostart",
                Path(__file__).resolve().with_suffix(".js"),
                source,
                saved,
                moved,
            ],
            check=True,
            timeout=120,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    facts, positions, handles, digest = evidence(source)
    if not digest or set(positions) != {"tank", "outlet", "valve"}:
        raise ValueError("Unexpected source")
    report = {}
    for path in (saved, moved):
        returned, coords, new_handles, new_digest = evidence(path)
        expected = positions.copy()
        if path == moved:
            expected["tank"] = (114, -108, 0)
        if facts != returned or coords != expected:
            raise ValueError(f"Unexpected fixture changes in {path.name}")
        try:
            proposal = propose_edits(source, path)
        except ValueError as err:
            if not str(err).startswith("CAD_CONFLICT:"):
                raise
            proposal = str(err)
        expected_commands = (
            [] if path == saved else [{"op": "move", "id": "tank", "value": [114, 108]}]
        )
        if isinstance(proposal, list) and proposal != expected_commands:
            raise ValueError("Unexpected production proposal")
        positions_review = review_positions(source, path)
        if (
            positions_review["commands"] != expected_commands
            or positions_review["source"] != digest
        ):
            raise ValueError("Unexpected position review")
        report[path.name] = {
            "positions_review": positions_review,
            "production_proposal": proposal,
            "digest": "missing"
            if not new_digest
            else "same"
            if digest == new_digest
            else "changed",
            "changed_handles": sorted(
                k for k in handles if handles[k] != new_handles[k]
            ),
            "sheet_positions": {key: (x, -y) for key, (x, y, _) in coords.items()},
        }
    # Apply only the position proposal after checking the fixture expectation.
    original = open_drawing(source)
    if original.plant != model.plant:
        raise ValueError("Baseline changed")
    revision = Session(original).commit(
        report["moved.dxf"]["positions_review"]["commands"]
    )
    export_drawing(revision, out / "replay", formats="dxf")
    reopened = open_drawing(out / "replay/drawing.dxf")
    if (
        reopened.plant != revision.plant
        or reopened.position("outlet") != [154, 108]
        or reopened.route("feed")[0] != [154, 108]
        or reopened.route("feed")[-1] != [400, 100]
    ):
        raise ValueError("Replay failed")
    report["controlled_replay"] = {
        "route": reopened.route("feed"),
        "outlet": reopened.position("outlet"),
    }
    result = json.dumps(report, indent=2)
    (out / "results.json").write_text(result + "\n", encoding="utf-8")
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="New local output directory")
    parser.add_argument("--qcad", type=Path, required=True)
    args = parser.parse_args()
    run(args.out, args.qcad)
