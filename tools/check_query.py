"""Run the same Python API checks locally and in CI from the repository root."""

import subprocess
import sys

xml = [
    f"python/semdio/{name}.py"
    for name in ("exchange", "projection", "proteus", "dexpi_review")
]
files = [
    "python/semdio/__init__.py",
    "python/semdio/editable.py",
    "python/semdio/query.py",
    "tests/test_query.py",
    "examples/query.py",
    "tools/check_query.py",
    "tests/test_projection.py",
    *xml,
]
config = ["--config", "python/pyproject.toml"]
for args in [
    ["ruff", "check", *config, *files],
    ["ruff", "format", "--check", *config, *files],
    ["mypy", "--check-untyped-defs", "--config-file", config[1], *xml],
    ["mypy", "--config-file", config[1], *files[1:3]],
    ["mypy", "--strict", "--config-file", config[1], "examples/query.py"],
]:
    subprocess.run([sys.executable, "-m", *args], check=True)
subprocess.run([sys.executable, "examples/query.py"], check=True)
