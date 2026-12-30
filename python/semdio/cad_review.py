"""Review a narrowly defined edit of a trusted Semdio DXF export."""

import re
from itertools import zip_longest
from math import isclose, isfinite
from pathlib import Path

from .exchange import _APP, _json, _sha, open_drawing
from .project import Session


def _check(ok, reason):
    if not ok:
        raise ValueError(f"CAD_CONFLICT: {reason}")


def _records(path):
    """Read all pairs, including data a CAD parser would normally discard."""
    with path.open("r", encoding="utf-8", newline=None) as stream:
        row = []
        for code in stream:
            value = stream.readline()
            _check(value, "incomplete pair")
            _check(re.fullmatch(r"[0-9]+", code.strip()), "invalid group code")
            code = int(code)
            if code == 0 and row:
                yield row
                row = []
            row.append((code, value.removesuffix("\n")))
        if row:
            yield row


def _header(old, new):
    for index, (left, right) in enumerate(zip(old, new, strict=True)):
        if left == right:
            continue
        key = old[index - 1] if index else None
        _check(
            left[0] == right[0]
            and key
            in (
                # ezdxf reinitializes creation time on read.
                (9, "$TDCREATE"),
                (9, "$TDUCREATE"),
                (9, "$TDUPDATE"),
                (9, "$TDUUPDATE"),
                (9, "$VERSIONGUID"),
                (9, "$HANDSEED"),
            ),
            "drawing metadata changed",
        )


def _position(row):
    for key in (10, 20):
        _check(
            re.fullmatch(
                r"[+-]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)(?:[eE][+-]?[0-9]+)?",
                row[key].strip(),
            ),
            "invalid coordinate",
        )
    x, y = float(row[10]), float(row[20])
    _check(isfinite(x) and isfinite(y), "invalid position")
    return x, y


def _delta(old, new):
    x, y = _position(old)
    u, v = _position(new)
    return u - x, v - y


def _block(rows):
    old, new = rows[0]
    owners = tuple(row[1][330] for row in rows[1:])
    _check(
        owners in ((old[330], old[330], old[5]), (old[5], old[5], old[330])),
        "inconsistent subentity ownership",
    )
    dx, dy = _delta(old, new)
    attrs = []
    for before, after in rows[1:3]:
        attrs.append(_delta(before, after))
    # A translated reference carries its labels. Direct INSERT-coordinate
    # changes leave them behind. Never accept an independent annotation edit.
    _check(
        attrs == [(0, 0), (0, 0)]
        or all(
            isclose(x, dx, rel_tol=0, abs_tol=1e-8)
            and isclose(y, dy, rel_tol=0, abs_tol=1e-8)
            for x, y in attrs
        ),
        "independent attribute displacement",
    )
    key = rows[2][0][1]
    if (dx, dy) != (0, 0):
        x, y = _position(new)
        yield {"op": "move", "id": key, "value": [x, -y]}
    original, changed = rows[1][0][1], rows[1][1][1]
    if changed != original:
        _check(changed.isprintable() and "\\U+" not in changed, "invalid label")
        yield {"op": "rename", "id": key, "value": changed}


def _diff(original, edited, line_tags=None):
    # The trusted exporter writes exactly one TEXT directly after each XDATA route.
    pending = None
    names = {}
    seen = set()
    rows = []
    for left, right in zip_longest(_records(original), _records(edited)):
        _check(left and right and left[0] == right[0], "record count or type changed")
        entity = left[0][1]
        if line_tags is not None and pending is not None:
            _check(entity == "TEXT", "missing route label")
            _check(
                [t for t in left if t[0] != 1] == [t for t in right if t[0] != 1],
                "route label geometry",
            )
            old = [v for c, v in left if c == 1]
            new = [v for c, v in right if c == 1]
            group, tag = line_tags[pending]
            _check(old == [tag] and len(new) == 1, "unexpected route label")
            value = new[0]
            if value != tag:
                _check(
                    value.strip() and value.isprintable() and "\\U+" not in value,
                    "invalid route label",
                )
            _check(names.setdefault(group, value) == value, "inconsistent line labels")
            pending = None
            continue
        if (
            line_tags is not None
            and entity in ("POINT", "LWPOLYLINE")
            and (1001, "SEMDIO") in left
        ):
            pending = next((v for c, v in left if c == 1000), None)
            _check(pending in line_tags and pending not in seen, "unexpected route")
            seen.add(pending)
        if left[:2] == [(0, "SECTION"), (2, "HEADER")]:
            _header(left, right)
            continue
        # ezdxf updates the writer timestamp on save.
        if (
            entity == "DICTIONARYVAR"
            and left[:-1] == right[:-1]
            and left[-1][0] == right[-1][0] == 1
            and all(
                re.fullmatch(r"[0-9.]+ @ [0-9T:+.\-]+", row[-1][1])
                for row in (left, right)
            )
        ):
            continue
        if entity not in {"INSERT", "ATTRIB", "SEQEND"}:
            _check(left == right, f"unsupported change to {entity}")
            continue
        _check([c for c, _ in left] == [c for c, _ in right], "block structure")
        before, after = dict(left), dict(right)
        _check(
            entity == ("INSERT", "ATTRIB", "ATTRIB", "SEQEND")[len(rows)], "block order"
        )
        allowed = set()
        if entity != "SEQEND":
            allowed.update((10, 20))
        if entity != "INSERT":
            # ezdxf may rewrite subentity ownership on the first re-save.
            parent = rows[0][0]
            _check(after[330] in (parent[5], parent[330]), "attribute ownership")
            allowed.add(330)
        if entity == "ATTRIB" and before[2] == "TAG":
            allowed.add(1)
        for (code, value), (_, replacement) in zip(left, right):
            _check(
                code in allowed or value == replacement,
                f"changed {entity} field {code}",
            )
        rows.append((before, after))
        if entity == "SEQEND":
            yield from _block(rows)
            rows.clear()
    _check(not rows, "truncated block")
    if line_tags is not None:
        _check(pending is None and seen == line_tags.keys(), "missing routes")
        for group, old in dict(line_tags.values()).items():
            if names[group] != old:
                yield {"op": "rename", "id": group, "value": names[group]}


def propose_edits(original_path, edited_path, *, review_line_tags=False):
    """Return validated Session commands without modifying either file.

    The original and companion must be a trusted pair. Only translations of
    non-nozzle references and TAG changes are proposed by default. Enable
    review_line_tags to propose consistent line group renames. Re-export
    after approval to propagate nozzle and route updates.
    """
    original, edited = Path(original_path), Path(edited_path)
    _check(
        original.suffix == ".dxf" and edited.suffix.lower() == ".dxf", "expected DXF"
    )
    _check(edited.is_file() and not original.samefile(edited), "separate copy required")
    _check(edited.stat().st_size <= 128 * 1024**2, "oversized copy")
    drawing = open_drawing(original)
    tags = None
    if review_line_tags:
        tags = {
            line["id"]: (line["group"], line["tag"])
            for line in drawing.records()["connections"]
        }
    commands = list(_diff(original, edited, tags))
    if commands:
        Session(drawing).commit(commands)
    return commands


def _visible_record(entity):
    """Compare exported geometry across writer handle and font substitutions."""
    data = entity.dxfattribs()
    for key in ("handle", "owner", "style", "lock_position"):
        data.pop(key, None)
    if data.get("const_width") == 0:
        del data["const_width"]
    if "align_point" in data and data["align_point"] == data["insert"]:
        del data["align_point"]
    return data


def _positions(doc, token):
    """Read only the modelspace geometry of Semdio proxy drawings."""
    audit = doc.audit()
    _check(
        not doc.units and not audit.errors and not audit.fixes, "invalid DXF or units"
    )
    _check(dict(doc.header.custom_vars).get("Semdio", token) == token, "source header")
    blocks = {}
    other = []
    for e in doc.modelspace():
        kind = e.dxftype()
        data = _visible_record(e)
        if kind == "INSERT":
            key = e.get_attrib_text("ID")
            _check(
                key
                and key not in blocks
                and e.has_xdata("SEMDIO_SOURCE")
                and list(e.get_xdata("SEMDIO_SOURCE")) == [(1000, token), (1000, key)],
                "missing, duplicate or stale source identity",
            )
            block = doc.blocks.get(e.dxf.name)
            _check(
                block is not None
                and len(block) == 1
                and block[0].dxftype() == "LWPOLYLINE",
                "proxy block",
            )
            outline = block[0]
            attrs = sorted(e.attribs, key=lambda a: a.dxf.tag)
            _check([a.dxf.tag for a in attrs] == ["ID", "TAG"], "attribute set")
            point = data.pop("insert")
            labels = [_visible_record(a) for a in attrs]
            locations = [label.pop("insert") for label in labels]
            signature = (
                data,
                labels,
                block.block.dxf.base_point,
                _visible_record(outline),
                outline.get_points(),
                list(e.get_xdata(_APP)) if e.has_xdata(_APP) else None,
            )
            blocks[key] = point, locations, signature
        elif kind == "TEXT":
            other.append((kind, data))
        else:
            _check(
                kind in ("LWPOLYLINE", "POINT") and e.has_xdata("SEMDIO"),
                "unexpected geometry",
            )
            other.append(
                (
                    kind,
                    data,
                    list(e.get_xdata("SEMDIO")),
                    list(e.get_xdata(_APP)) if e.has_xdata(_APP) else None,
                    e.get_points() if kind == "LWPOLYLINE" else None,
                )
            )
    return blocks, other


def review_positions(original_path, edited_path):
    """Propose translations only, even if CAD rewrote the header and handles.

    Review the returned commands before applying them to the trusted original.
    This does not import the edited DXF, its styles or document metadata.
    """
    import ezdxf

    original, edited = Path(original_path), Path(edited_path)
    _check(
        original.suffix == ".dxf" and edited.suffix.lower() == ".dxf", "expected DXF"
    )
    _check(edited.is_file() and not original.samefile(edited), "separate copy required")
    _check(edited.stat().st_size <= 128 * 1024**2, "oversized copy")
    drawing = open_drawing(original)
    source = ezdxf.readfile(original)
    token = _sha(_json(drawing.plant).encode())
    before, fixed = _positions(source, token)
    after, returned = _positions(ezdxf.readfile(edited), token)
    _check(
        before.keys() == after.keys() and fixed == returned,
        "object set, routes or labels changed",
    )
    commands = []
    for uid, (point, labels, signature) in before.items():
        target, moved, candidate = after[uid]
        _check(signature == candidate and point.z == target.z, "block or tag changed")
        delta = target - point
        _check(
            labels == moved
            or all(
                (a + delta).isclose(b, rel_tol=0, abs_tol=1e-8)
                for a, b in zip(labels, moved, strict=True)
            ),
            "independent attribute displacement",
        )
        if target != point:
            _check(
                drawing.parts[uid]["group"] not in ("nozzle", "actuator"),
                "attached object moved",
            )
            commands.append({"op": "move", "id": uid, "value": [target.x, -target.y]})
    if commands:
        Session(drawing).commit(commands)
    return {
        "source": token,
        "commands": commands,
        "limitations": [
            "Only modelspace block translations are proposed. Styles, paper space, handles and other document metadata are not imported."
        ],
    }
