"""Audit local LibreDWG round trips. Produces counts only. Never replaces a drawing."""

import argparse
import io
import json
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import ezdxf
from ezdxf.lldxf.tagwriter import TagCollector
from semdio.hybrid import Hybrid

VERSIONS = {"r2000": b"AC1015", "r2013": b"AC1027", "r2018": b"AC1032"}


def entities(doc):
    """Collect normalized entity tags, including block definitions and attached attributes."""
    return {
        entity.dxf.handle: (entity.dxftype(), tuple(TagCollector.dxftags(entity)))
        for block in doc.blocks
        for entity in block
    }


def changes(a, b):
    """Count distinct affected entities. Missing fields are separate from value drift."""
    result = Counter()

    def group(tags):
        fields = defaultdict(list)
        for code, value in tags:
            fields[code].append(value)
        return fields

    for key in a.keys() & b.keys():
        if a[key] == b[key]:
            continue
        old, new = group(a[key][1]), group(b[key][1])
        flags = set()
        if old[1] != new[1] or old[3] != new[3]:
            flags.add("text_or_name")
        if old[8] != new[8]:
            flags.add("layer")
        if a[key][0] != b[key][0]:
            flags.add("entity_type")
        for code in (*range(10, 60), *range(110, 150), *range(210, 240)):
            left, right = old.get(code, ()), new.get(code, ())
            if len(left) != len(right):
                flags.add("numeric_field_count")
            elif left != right:
                flags.add("numeric_value")
                if any(abs(x - y) > 1e-8 for x, y in zip(left, right, strict=True)):
                    flags.add("numeric_delta_gt_1e_minus_8")
        result.update(flags or {"other_only"})
    return dict(result)


def field_counts(a, b):
    """Count group-code occurrences added or removed on matching entity handles."""
    added, removed = Counter(), Counter()
    for key in a.keys() & b.keys():
        if a[key] == b[key]:
            continue
        old = Counter(code for code, _ in a[key][1])
        new = Counter(code for code, _ in b[key][1])
        for target, kind, delta in (
            (added, b[key][0], new - old),
            (removed, a[key][0], old - new),
        ):
            for code, count in delta.items():
                target[f"{kind}/{code}"] += count
    return dict(
        added=dict(sorted(added.items())), removed=dict(sorted(removed.items()))
    )


def compare(source: bytes, result: bytes):
    before = Hybrid(source)
    old = ezdxf.read(io.StringIO(source.decode(), newline=None))
    new = ezdxf.read(io.StringIO(result.decode(), newline=None))
    a, b = entities(old), entities(new)
    changed = Counter(a[k][0] for k in a.keys() & b.keys() if a[k] != b[k])
    model = links = bindings = False
    try:
        after = Hybrid(result)
        model = before.snapshot().plant == after.snapshot().plant
        links = before._data == after._data
        bindings = before._bindings == after._bindings
    except (KeyError, ValueError, TypeError, IndexError):
        pass
    headers = set(old.header.varnames()) | set(new.header.varnames())
    different = {key for key in headers if old.header.get(key) != new.header.get(key)}
    audit = new.audit()
    return dict(
        model_equal=model,
        record_equal=links,
        bindings_equal=bindings,
        header_changes=len(different),
        changed_settings=sorted(
            different
            & {
                "$DIMSTYLE",
                "$CECOLOR",
                "$INSUNITS",
                "$LUNITS",
                "$MEASUREMENT",
                "$CLAYER",
                "$TEXTSTYLE",
                "$UCSNAME",
                "$PUCSNAME",
                "$INTERFERECOLOR",
            }
        ),
        entities=len(a),
        missing=len(a.keys() - b.keys()),
        added=len(b.keys() - a.keys()),
        changed=dict(changed),
        differences=changes(a, b),
        field_counts=field_counts(a, b),
        errors=len(audit.errors),
        fixes=len(audit.fixes),
    )


def probe(source: bytes, version: str):
    """Run both tools in a private temporary directory and discard all intermediate files."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "input.dxf").write_bytes(source)
        diagnostics = []
        for command in (
            ["dxf2dwg", "--as", version, "-o", "drawing.dwg", "input.dxf"],
            ["dwg2dxf", "-o", "output.dxf", "drawing.dwg"],
        ):
            process = subprocess.run(
                command, cwd=root, capture_output=True, timeout=90, check=True
            )
            diagnostics.extend(
                line
                for line in (process.stdout + process.stderr).splitlines()
                if line.strip() and not line.startswith((b"Reading ", b"Writing "))
            )
        with (root / "drawing.dwg").open("rb") as f:
            if f.read(6) != VERSIONS[version]:
                raise ValueError("DWG version mismatch")
        return dict(
            version=version,
            diagnostics=len(diagnostics),
            **compare(source, (root / "output.dxf").read_bytes()),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--version", choices=VERSIONS, default="r2018")
    args = parser.parse_args()
    review = False
    for i, path in enumerate(args.files, 1):
        try:
            report = probe(path.read_bytes(), args.version)
            report["review"] = not all(
                report[k] for k in ("model_equal", "record_equal", "bindings_equal")
            ) or any(
                report[k]
                for k in (
                    "header_changes",
                    "missing",
                    "added",
                    "changed",
                    "errors",
                    "fixes",
                    "diagnostics",
                )
            )
        except Exception as exc:
            report = {"review": True, "failure": type(exc).__name__}
        print(json.dumps(dict(index=i, **report)), flush=True)
        review |= report["review"]
    return int(review)


if __name__ == "__main__":
    raise SystemExit(main())
