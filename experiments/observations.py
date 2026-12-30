"""Build a Sheet from strictly declarative observations. See test_observations.py."""

import argparse
import json
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio.library import SYMBOLS
from semdio_easy import Sheet

_OUTPUTS = ("model.json", "sheet.dxf", "edit.dxf", "pending.json")


def _unique(pairs):
    obj = {}
    for name, value in pairs:
        if name in obj:
            raise ValueError(f"Duplicate JSON key {name!r}")
        obj[name] = value
    return obj


def _keys(value, where, required, optional=""):
    if not isinstance(value, dict):
        raise TypeError(f"{where}: expected an object")
    missing = set(required.split()) - value.keys()
    extra = value.keys() - set(required.split() + optional.split())
    if missing or extra:
        raise ValueError(f"{where}: missing {sorted(missing)}, unknown {sorted(extra)}")


def _rows(obj, key):
    values = obj.get(key, [])
    if not isinstance(values, list):
        raise TypeError(f"{key}: expected a list")
    return values


def _text(value, where):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f"{where}: expected nonblank printable text")
    return value


def _number(n, where):
    if type(n) not in (int, float) or not math.isfinite(n):
        raise ValueError(f"{where}: expected a finite number")
    return n


def _pair(value, where, positive=False):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{where}: expected a coordinate pair")
    pair = tuple(_number(v, where) for v in value)
    if positive and min(pair) <= 0:
        raise ValueError(f"{where}: dimensions must be positive")
    return pair


def _record(row, where, ids):
    uid = _text(row["id"], where)
    if "." in uid or any(c.isspace() for c in uid) or uid in ids:
        raise ValueError(f"{where}: invalid or repeated ID {uid!r}")
    ids.add(uid)
    if "pending" in row and type(row["pending"]) is not bool:
        raise ValueError(f"{where}: pending must be boolean")
    for key in ("kind", "tag", "function", "group"):
        if key in row:
            _text(row[key], f"{where}.{key}")


def _endpoint(ref, objects, junctions, *, signal):
    uid, dot, side = _text(ref, "endpoint").partition(".")
    if (
        uid in objects
        and (not dot or side == "center")
        and (signal or uid in junctions)
    ):
        return objects[uid]
    if (
        uid in objects
        and side == "center"
        and objects[uid].sheet.drawing.parts[uid]["group"] == "instrument"
    ):
        return objects[uid].center
    if uid not in objects or side not in ("left", "right", "top", "bottom"):
        raise ValueError(f"Unknown endpoint {ref!r}, use object.left/right/top/bottom")
    return getattr(objects[uid], side)


def _link(row, where, ids, objects, junctions, connect, signal):
    _keys(
        row, where, "id from to", "via group tag label pending observed crossbar solid"
    )
    _record(row, where, ids)
    if "observed" in row:
        _rows(row, "observed")
    params = {k: v for k, v in row.items() if k not in ("from", "to", "via")}
    points = [_pair(v, where) for v in _rows(row, "via")]
    connect(
        _endpoint(row["from"], objects, junctions, signal=signal),
        _endpoint(row["to"], objects, junctions, signal=signal),
        via=points,
        **params,
    )


def build(data):
    """Return the unedited sheet, the requested edit and review notes."""
    _keys(
        data,
        "input",
        "objects",
        "pipes signals pending edit size symbols notes nozzles actuators",
    )
    notes = [_text(note, "pending") for note in _rows(data, "pending")]
    sheet = (
        Sheet(size=_pair(data["size"], "size", positive=True))
        if "size" in data
        else Sheet()
    )
    symbols = data.get("symbols", {})
    if not isinstance(symbols, dict):
        raise TypeError("symbols must map names to local drawing commands")
    # In a JSON document a shape reference is explicitly local. Qualify
    # collisions without shadowing any built-in symbol or another local key.
    local = {}
    for name, primitives in symbols.items():
        key = name
        if name in SYMBOLS:
            key = "local." + name
            while key in symbols or key in SYMBOLS:
                key = "local." + key
        sheet.symbol(key, primitives)
        local[name] = key
    for i, note in enumerate(_rows(data, "notes")):
        where = f"notes[{i}]"
        _keys(note, where, "at text", "height angle")
        sheet.note(**note)
    objects = {}
    ids = set()
    junctions = set()
    for index, row in enumerate(_rows(data, "objects")):
        where = f"objects[{index}]"
        if (
            "process_function" in row
            and row.get("kind") == "instrument"
            and "function" not in row
        ):
            row = dict(row)
            row["function"] = row.pop("process_function")
        _keys(
            row,
            where,
            "id kind at",
            "tag size function pending label shape profile mount_contour head notes",
        )
        if row["kind"] in ("tee", "boundary", "pipe_tee", "pipe_boundary"):
            junctions.add(_text(row["id"], where))
            if row.get("tag") is None or row.get("tag") == "":
                row = {k: v for k, v in row.items() if k != "tag"}
        elif "tag" not in row:
            raise ValueError(f"{where}: missing tag")
        elif row["tag"] is None:
            row = {k: v for k, v in row.items() if k != "tag"}
        _record(row, where, ids)
        params = dict(row, at=_pair(row["at"], where))
        if "shape" in row:
            shape = _text(row["shape"], where)
            if shape not in local:
                raise ValueError(f"{where}: Unknown custom symbol {shape!r}")
            params["shape"] = local[shape]
        if "size" in row:
            params["size"] = _pair(row["size"], where, positive=True)
        params.pop("notes", None)
        obj = objects[row["id"]] = sheet.add(**params)
        for j, note in enumerate(_rows(row, "notes")):
            _keys(note, f"{where}.notes[{j}]", "text offset", "height angle")
            obj.note(**note)
    for index, row in enumerate(_rows(data, "nozzles")):
        where = f"nozzles[{index}]"
        _keys(row, where, "id owner name", "inlet offset cap tag port_offset")
        _record(row, where, ids)
        owner = _text(row["owner"], where)
        if owner not in objects:
            raise ValueError(f"{where}: unknown equipment {owner}")
        if sheet.drawing.parts[owner]["group"] != "equipment":
            raise ValueError(
                f"{where}: {owner!r} is not equipment. Connect a valve or fitting directly at a side."
            )
        if ("cap" in row) == ("offset" in row):
            raise ValueError(f"{where}: choose exactly one of cap and offset")
        objects[row["id"]] = objects[owner].nozzle(
            row["name"],
            id=row["id"],
            offset=row.get("offset"),
            cap=row.get("cap"),
            port_offset=row.get("port_offset"),
            tag=row.get("tag"),
            inlet=row.get("inlet", False),
        )
        junctions.add(row["id"])
    for index, row in enumerate(_rows(data, "actuators")):
        where = f"actuators[{index}]"
        _keys(row, where, "id owner offset", "tag shape size label")
        if "tag" in row and row["tag"] is None:
            row = {k: v for k, v in row.items() if k != "tag"}
        _record(row, where, ids)
        owner = _text(row["owner"], where)
        if owner not in objects:
            raise ValueError(f"{where}: unknown valve {owner}")
        params = {k: v for k, v in row.items() if k != "owner"}
        if "shape" in row:
            shape = _text(row["shape"], where)
            if shape not in local:
                raise ValueError(f"{where}: unknown shape {shape!r}")
            params["shape"] = local[shape]
        objects[row["id"]] = objects[owner].actuator(**params)
    errors = []
    for key, connect in (("pipes", sheet.pipe), ("signals", sheet.signal)):
        for index, row in enumerate(_rows(data, key)):
            where = f"{key}[{index}]"
            try:
                _link(row, where, ids, objects, junctions, connect, key == "signals")
            except (TypeError, ValueError) as exc:
                # Each link is staged by Sheet. Collect independent failures
                # for a single repair pass, never return a partial drawing.
                uid = row.get("id") if isinstance(row, dict) else None
                errors.append(f"{where} ({uid!r}): {exc}")
    if errors:
        raise ValueError("\n".join(errors))
    if "edit" not in data:
        return sheet, None, notes
    edit = data["edit"]
    _keys(edit, "edit", "id dx tag")
    if _text(edit["id"], "edit.id") not in objects:
        raise ValueError("Unknown edit target")
    _text(edit["tag"], "edit.tag")
    if any(
        row["id"] == edit["id"] and row.get("tag") == edit["tag"]
        for row in data["objects"]
    ):
        raise ValueError("Expected a different edit.tag")
    if not _number(edit["dx"], "edit.dx"):
        raise ValueError("Expected a nonzero edit.dx")
    return sheet, edit, notes


def run(path, folder, *, replace=False, strict=False):
    path, folder = Path(path), Path(folder)
    for name in _OUTPUTS:
        out = folder / name
        if path.resolve() == out.resolve() or out.is_symlink():
            raise ValueError(f"Unsafe output path {out}")
        if out.exists() and (not replace or not out.is_file()):
            raise FileExistsError(f"{out} exists. Use a fresh directory or --replace")
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    sheet, edit, notes = build(data)
    with TemporaryDirectory(dir=folder) as tmp:
        tmp = Path(tmp)
        sheet.write(tmp / "model.json", tmp / "sheet.dxf", strict=strict)
        revised = Sheet.load(tmp / "model.json")
        if edit is not None:
            revised[edit["id"]].move(dx=edit["dx"]).rename(edit["tag"])
            revised.export(tmp / "edit.dxf", strict=strict)
        elif (folder / "edit.dxf").exists():
            raise FileExistsError("Prior edit.dxf would be stale. Use a fresh folder.")
        pending = {"notes": notes, "items": sheet.pending}
        if review := sheet.review_connections():
            pending["review"] = review
        if edit is not None and (updated := revised.review_connections()) != review:
            pending["editReview"] = updated
        (tmp / "pending.json").write_text(
            json.dumps(pending, allow_nan=False, indent=2) + "\n", encoding="utf-8"
        )
        for name in _OUTPUTS:
            if name != "edit.dxf" or edit is not None:
                (tmp / name).replace(folder / name)
    if notes or sheet.pending or "review" in pending or pending.get("editReview"):
        print("Review pending.json before using this drawing", file=sys.stderr)
    return pending


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument(
        "--replace", action="store_true", help="Replace prior output files"
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Stop before writing when connection review is needed",
    )
    args = parser.parse_args()
    try:
        run(args.input, Path.cwd(), replace=args.replace, strict=args.strict)
    except (TypeError, ValueError, OSError, OverflowError, KeyError) as error:
        parser.error(str(error))
