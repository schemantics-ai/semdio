"""Compile the Windows plugin and pass a synthetic native plan to the host-independent checks."""

import io
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "autocad"))


def main():
    import ezdxf
    from sample import APP, encode, sample
    from semdio.autocad import proposal, verify_export
    from semdio.hybrid import Hybrid, TagConflicts

    subprocess.run(
        [
            "dotnet",
            "build",
            str(root / "autocad/Plugin"),
            "-c",
            "Release",
            "-p:RestoreLockedMode=true",
        ],
        check=True,
        cwd=root / "autocad",
    )
    with TemporaryDirectory() as folder:
        work = Path(folder)
        raw = sample()
        idx = raw.index(b"\nHV-101\n")
        current = raw[:idx] + raw[idx:].replace(b"HV-101", b"HV-205", 1)
        current = current.replace(b"\nT-101\n", b"\nT-205\n", 1)
        tags = {"tank": "T-150", "valve": "HV-150"}
        try:
            Hybrid(raw).merge(cad=current, tags=tags)
        except TagConflicts as exc:
            if len(exc.conflicts) != 2:
                raise AssertionError("Expected both conflicts") from exc
            choices = tuple(
                c.choose("cad" if c.id == "valve" else "agent") for c in exc.conflicts
            )
        else:
            raise AssertionError("Expected a conflict before review")
        (work / "base.dxf").write_bytes(raw)
        (work / "current.dxf").write_bytes(current)
        (work / "request.json").write_text(
            proposal(raw, tags, decisions=choices), encoding="utf-8"
        )
        process = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                "from semdio.autocad import run; run()",
                "base.dxf",
                "current.dxf",
                "request.json",
            ],
            cwd=work,
            check=True,
            stdout=subprocess.PIPE,
        )
        (work / "plan.json").write_bytes(process.stdout)
        # Independently exercise an ordinary DXF writer and reverse the same fields.
        doc = ezdxf.read(io.StringIO(current.decode()))
        payload = json.loads(process.stdout)
        for state, key, prior in (
            ("applied", "After", "Before"),
            ("undone", "Before", "After"),
        ):
            for cell in payload["Cells"]:
                entity = doc.entitydb[cell["Handle"]]
                if entity.dxf.text != cell[prior]:
                    raise ValueError("Unexpected input to DXF writer")
                entity.dxf.text = cell[key]
            doc.rootdict[APP].reset([(1, chunk) for chunk in payload[key]])
            report = verify_export(
                raw,
                current,
                (work / "request.json").read_text(encoding="utf-8"),
                encode(doc),
                state=state,
            )
            print("Verified ezdxf", state, report["resaved"])

        subprocess.run(
            [
                "dotnet",
                "run",
                "--project",
                str(root / "autocad/Checks"),
                "-c",
                "Release",
                "--",
                str(work / "current.dxf"),
                str(work / "plan.json"),
            ],
            check=True,
            cwd=root / "autocad",
        )


if __name__ == "__main__":
    main()
