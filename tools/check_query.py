"""Run the same Python API checks locally and in CI from the repository root."""

import subprocess
import sys

xml = [
    f"python/semdio/{name}.py"
    for name in ("exchange", "projection", "proteus", "dexpi_review")
]
review_modules = [
    "python/semdio/revision.py",
    "python/semdio/diagram.py",
    "python/semdio/layout.py",
    "python/semdio/evidence.py",
    "python/semdio/scan.py",
    "python/semdio/remap.py",
]
files = [
    "python/semdio/__init__.py",
    "python/semdio/editable.py",
    "python/semdio/query.py",
    "tests/test_query.py",
    "tests/test_evidence.py",
    "tests/test_scan.py",
    "tests/test_remap.py",
    "examples/query.py",
    "tools/check_query.py",
    "tests/test_projection.py",
    *review_modules,
    *xml,
]
config = ["--config", "python/pyproject.toml"]
for args in [
    ["ruff", "check", *config, *files],
    ["ruff", "format", "--check", *config, *files],
    ["mypy", "--check-untyped-defs", "--config-file", config[1], *xml],
    ["mypy", "--config-file", config[1], *files[1:3], *review_modules],
    ["mypy", "--strict", "--config-file", config[1], "examples/query.py"],
]:
    subprocess.run([sys.executable, "-m", *args], check=True)
subprocess.run([sys.executable, "examples/query.py"], check=True)
