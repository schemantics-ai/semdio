"""Compile the Windows plugin and pass a synthetic native plan to the host-independent checks."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "autocad"))


def main():
    from sample import sample
    from semdio.autocad import proposal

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
        (work / "base.dxf").write_bytes(raw)
        (work / "current.dxf").write_bytes(current)
        (work / "request.json").write_text(
            proposal(raw, {"tank": "T-150"}), encoding="utf-8"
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
