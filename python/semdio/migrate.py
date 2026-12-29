"""Move Semdio JSON files and plugin data between format versions, one step at a time.

Semdio JSON versions (the top-level ``version`` integer):

- 0: objects listed in an ``equipment`` array of ``add()`` arguments.
- 1: the current Semdio JSON format.

``upgrade`` walks forward and ``downgrade`` walks back, one registered step per
version. Each call works on a copy, so the input never changes. A step back that
cannot keep every value reports what it would drop; ``downgrade`` refuses with
``MIGRATION_LOSS`` unless ``allow_loss=True``. Versions that are newer than the
SDK, unknown or not integers are refused with ``VERSION`` and never guessed.

Plugins (standard packs, symbol libraries and other extensions) declare their own
data format with ``Format`` and register it. Their documents carry ``format``
(the plugin name) and ``version``, and move through the same engine::

    LIB = Format("acme.symbols", current=2, steps={1: Step(up, down)}, plant=(1, 1))
    register(LIB)
    doc, report = upgrade(old_doc, "acme.symbols")

    python -m schemantics.migrate old.json new.json            # to the current version
    python -m schemantics.migrate new.json old.json --to 0     # roll back
"""

import argparse
import json
import sys
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from .library import SYMBOLS

PLANT = "plant"


class MigrationError(ValueError):
    """A refused migration. ``code`` is a key of ``schemantics.errors``."""

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


@dataclass(frozen=True)
class Step:
    """Move a document from version n to n + 1 (``up``) and back (``down``).

    ``up(doc)`` returns the new document; the engine sets ``version``. ``down(doc)`` returns the older document
    and a list of ``{"path", "reason"}`` for every value the older version cannot
    hold. Both receive a private copy and may change it.
    """

    up: Callable
    down: Callable


@dataclass(frozen=True)
class Format:
    """A versioned data format: Semdio JSON or one plugin's documents.

    ``steps[n]`` moves version n to n + 1. ``plant`` is the inclusive range of
    Semdio JSON versions the plugin reads; ``None`` for the plant itself.
    """

    name: str
    current: int
    steps: dict = field(default_factory=dict)
    plant: tuple | None = None

    @property
    def oldest(self):
        return min(self.steps, default=self.current)

    def supported(self):
        return tuple(range(self.oldest, self.current + 1))


@dataclass
class Report:
    format: str
    source: int
    target: int
    steps: list = field(default_factory=list)
    losses: list = field(default_factory=list)

    @property
    def lossless(self):
        return not self.losses

    def as_dict(self):
        return {
            "format": self.format,
            "source": self.source,
            "target": self.target,
            "steps": self.steps,
            "losses": self.losses,
            "lossless": self.lossless,
        }


# --- plant v0 <-> v1 ---------------------------------------------------------

_ADD_DEFAULTS = {"sheet": "D01", "x": 90, "y": 80, "refs": None, "model": "generic"}
_ADD_FIELDS = {"uid", "tag", "kind", *_ADD_DEFAULTS}


def _same(a, b):
    # 0 == 0.0 == False in Python, but they are different JSON values.
    return type(a) is type(b) and a == b


def _invalid(where, why):
    return MigrationError("MIGRATION_INVALID_SOURCE", f"{where}: {why}")


def v0_to_v1(data):
    """The step ``core.load`` has always applied: see core-rs/CONTRACT.md §4.

    A malformed version 0 document is refused with ``MIGRATION_INVALID_SOURCE``
    (or ``DUPLICATE_ID``) naming the JSON path, never with a bare traceback.
    """
    from .core import add, new

    if "name" not in data:
        raise _invalid("/name", "a version 0 Semdio JSON document needs a name")
    if data["name"] is not None and not isinstance(data["name"], str):
        raise _invalid("/name", "must be a string")
    old = data.pop("equipment", None)
    if not isinstance(old, list):
        raise _invalid("/equipment", "must be a list")
    data = {**new(data["name"]), **data, "version": 1}
    for i, item in enumerate(old):
        where = f"/equipment/{i}"
        if not isinstance(item, dict):
            raise _invalid(where, "must be an object")
        extra = sorted(set(item) - _ADD_FIELDS)
        if extra:
            raise _invalid(f"{where}/{extra[0]}", "version 0 equipment has no such field")
        missing = sorted({"uid", "tag", "kind"} - set(item))
        if missing:
            raise _invalid(f"{where}/{missing[0]}", "is required")
        if not isinstance(item["kind"], str) or item["kind"] not in SYMBOLS:
            raise _invalid(f"{where}/kind", f"unknown kind {item['kind']!r}")
        try:
            hash(item["uid"])
            if item["uid"] in data["objects"]:
                raise MigrationError("DUPLICATE_ID", f"{where}/uid")
        except TypeError:
            raise _invalid(f"{where}/uid", "must be a string") from None
        add(data, **item)
    return data


def v1_to_v0(p):
    losses = []
    lost = losses.append
    equipment = []
    sheets = {name: dict(places) for name, places in p.get("sheets", {}).items()}
    # Canonical Semdio JSON sorts keys, so equipment follows uid order.
    for uid, obj in sorted(p.get("objects", {}).items()):
        where = f"/objects/{uid}"
        item = {"uid": uid, "tag": obj.get("tag"), "kind": obj.get("kind")}
        if obj.get("model", "generic") != "generic":
            item["model"] = obj["model"]
        if not isinstance(obj.get("refs"), list):
            lost({"path": where + "/refs", "reason": "v0 always writes refs as a list"})
        elif obj["refs"]:
            item["refs"] = obj["refs"]
        symbol = SYMBOLS.get(obj.get("kind"))
        if symbol is None:
            lost(
                {
                    "path": where + "/kind",
                    "reason": "kind has no symbol; v0 cannot hold it",
                }
            )
        elif obj.get("ports") != list(symbol["ports"]):
            lost(
                {
                    "path": where + "/ports",
                    "reason": "ports differ from the symbol default",
                }
            )
        if obj.get("values"):
            lost({"path": where + "/values", "reason": "v0 equipment has no values"})
        for key in sorted(
            set(obj) - {"tag", "kind", "model", "ports", "refs", "values"}
        ):
            lost({"path": f"{where}/{key}", "reason": "v0 equipment has no such field"})
        # Sorted, as in canonical JSON: equal plants must downgrade alike
        # whatever order their sheets were inserted in.
        placed = [name for name in sorted(sheets) if uid in sheets[name]]
        if not placed:
            lost({"path": where, "reason": "not on any sheet; v0 places it on D01"})
        else:
            first = placed[0]
            x, y, *rest = sheets[first].pop(uid)
            item.update(sheet=first, x=x, y=y)
            if len(rest) != 1 or not _same(rest[0], 0):
                lost(
                    {"path": f"/sheets/{first}/{uid}/2", "reason": "v0 has no rotation"}
                )
            for other in placed[1:]:
                lost(
                    {
                        "path": f"/sheets/{other}/{uid}",
                        "reason": "v0 places equipment on one sheet",
                    }
                )
        equipment.append(
            {
                k: v
                for k, v in item.items()
                if k not in _ADD_DEFAULTS or not _same(_ADD_DEFAULTS[k], v)
            }
        )
    from .core import new

    # add() puts placements back and new() supplies empty groups, so keep only
    # what they cannot recreate: an emptied sheet returns, an empty one would not.
    out = {k: v for k, v in p.items() if k not in ("objects", "sheets")}
    out["sheets"] = {
        k: v for k, v in sheets.items() if v or not p.get("sheets", {}).get(k)
    }
    blank = new(p.get("name"))
    out = {
        k: v for k, v in out.items() if k not in blank or v != blank[k] or k == "name"
    }
    if "equipment" in out:
        # A v1 plant may carry its own top-level "equipment"; v0 uses the name.
        lost({"path": "/equipment", "reason": "v0 uses this name for its object list"})
    out.update(version=0, equipment=equipment)
    return out, losses


PLANT_FORMAT = Format(PLANT, current=1, steps={0: Step(v0_to_v1, v1_to_v0)})

_FORMATS = {PLANT: PLANT_FORMAT}


def register(fmt):
    """Register a plugin data format. Re-registering the same name replaces it."""
    if fmt.name == PLANT:
        raise MigrationError("PLUGIN_VERSION", "the name 'plant' is reserved")
    expected = set(range(fmt.oldest, fmt.current))
    if set(fmt.steps) != expected:
        raise MigrationError(
            "PLUGIN_VERSION",
            f"{fmt.name}: steps must cover {sorted(expected)} without gaps",
        )
    _FORMATS[fmt.name] = fmt
    return fmt


def formats():
    return dict(_FORMATS)


def _format(name):
    try:
        return _FORMATS[name]
    except KeyError:
        raise MigrationError(
            "PLUGIN_VERSION", f"no registered format named {name!r}"
        ) from None


def version_of(doc, name=PLANT):
    """Return the format version of ``doc`` or raise ``VERSION``/``PLUGIN_VERSION``."""
    fmt = _format(name)
    code = "VERSION" if name == PLANT else "PLUGIN_VERSION"
    if not isinstance(doc, dict):
        raise MigrationError("OBJECT_REQUIRED", "a document must be a JSON object")
    if name != PLANT and doc.get("format") != name:
        raise MigrationError(
            code, f"document format is {doc.get('format')!r}, not {name!r}"
        )
    v = doc.get("version")
    if type(v) is not int:
        raise MigrationError(code, f"{name} version {v!r} is not an integer")
    if v > fmt.current:
        raise MigrationError(
            code,
            f"{name} version {v} is newer than this SDK reads ({fmt.current}); upgrade schemantics",
        )
    if v < fmt.oldest:
        raise MigrationError(
            code,
            f"{name} version {v} is older than this SDK reads ({fmt.oldest}-{fmt.current})",
        )
    return v


def _target(fmt, to):
    to = fmt.current if to is None else to
    if type(to) is not int or not fmt.oldest <= to <= fmt.current:
        raise MigrationError(
            "VERSION" if fmt.name == PLANT else "PLUGIN_VERSION",
            f"{fmt.name} target {to!r} is outside {fmt.oldest}-{fmt.current}",
        )
    return to


def upgrade(doc, name=PLANT, to=None):
    """Return ``(copy at version to, Report)``. ``doc`` is not changed."""
    fmt = _format(name)
    have = version_of(doc, name)
    to = _target(fmt, to)
    if to < have:
        raise MigrationError("VERSION", f"use downgrade to go from {have} to {to}")
    out = deepcopy(doc)
    report = Report(name, have, to)
    for v in range(have, to):
        out = fmt.steps[v].up(out)
        out["version"] = v + 1
        report.steps.append(f"{v}->{v + 1}")
    return out, report


def downgrade(doc, to, name=PLANT, allow_loss=False):
    """Return ``(copy at older version to, Report)``; refuse lossy steps unless allowed."""
    fmt = _format(name)
    have = version_of(doc, name)
    to = _target(fmt, to)
    if to > have:
        raise MigrationError("VERSION", f"use upgrade to go from {have} to {to}")
    out = deepcopy(doc)
    report = Report(name, have, to)
    for v in range(have, to, -1):
        out, losses = fmt.steps[v - 1].down(out)
        out["version"] = v - 1
        report.steps.append(f"{v}->{v - 1}")
        report.losses += [dict(step=f"{v}->{v - 1}", **x) for x in losses]
    if report.losses and not allow_loss:
        raise MigrationError(
            "MIGRATION_LOSS",
            json.dumps(report.losses, ensure_ascii=False, sort_keys=True),
        )
    return out, report


def migrate(doc, to=None, name=PLANT, allow_loss=False):
    """Move ``doc`` to version ``to`` (default: current) in whichever direction."""
    fmt = _format(name)
    to = _target(fmt, to)
    if to >= version_of(doc, name):
        return upgrade(doc, name, to)
    return downgrade(doc, to, name, allow_loss)


def check_plugin(name, plant_version):
    """Refuse with ``PLUGIN_VERSION`` when a plugin cannot read this Semdio JSON version."""
    fmt = _format(name)
    low, high = fmt.plant or (PLANT_FORMAT.oldest, PLANT_FORMAT.current)
    if not low <= plant_version <= high:
        raise MigrationError(
            "PLUGIN_VERSION",
            f"{name} reads Semdio JSON versions {low}-{high}, not {plant_version}",
        )


def suggestion(path, version):
    return (
        f"{path} uses Semdio JSON version {version}; it was migrated in memory only. "
        f"Save it as version {PLANT_FORMAT.current} with: "
        f"python -m schemantics migrate {path} --output NEW.json"
    )


def migrate_file(source, dest, to=None, name=PLANT, allow_loss=False):
    """Write the migrated document to a new file ``dest``; ``source`` is never written."""
    from ._atomic import write_atomic
    from .core import dump

    source, dest = Path(source), Path(dest)
    if dest.exists() and dest.resolve() == source.resolve():
        raise MigrationError("MIGRATION_SAME_FILE", f"{dest} is the source file")
    doc = json.loads(source.read_text(encoding="utf8"))
    out, report = migrate(doc, to, name, allow_loss)
    write_atomic(dest, dump(out) + "\n", exclusive=True)
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m schemantics.migrate")
    ap.add_argument("source")
    ap.add_argument("dest")
    ap.add_argument("--to", type=int, help="target version (default: current)")
    ap.add_argument("--format", default=PLANT, help="registered format name")
    ap.add_argument("--allow-loss", action="store_true")
    a = ap.parse_args(argv)
    try:
        report = migrate_file(a.source, a.dest, a.to, a.format, a.allow_loss)
    except (MigrationError, OSError, ValueError) as error:
        from .errors import explain

        code = getattr(error, "code", None) or explain(error)["code"] or type(error).__name__
        # str(OSError) carries absolute paths and staging names.
        detail = str(error)
        if isinstance(error, OSError) and explain(error)["code"] is None:
            detail = error.strerror or type(error).__name__
        print(
            json.dumps({"code": code, "detail": detail}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(report.as_dict(), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
