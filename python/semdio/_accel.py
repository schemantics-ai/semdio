"""Optional Rust accelerator for check, digest, diff and registers.

Off by default: the pure-Python code is the reference and runs unless
``SCHEMANTICS_ACCEL=rust`` is set and the ``schemantics_core`` extension
(core-rs/python, built with maturin) is installed. Read once, at first use.

The extension accepts only plain JSON-shaped data (exact dict with string
keys, list, str, int, finite float, bool, None) nested less than 400 levels.
For anything else, and for any input the Rust core refuses, ``call`` returns
``MISSING`` and the caller runs its Python body, so errors and edge cases are
always Python's. Results are byte-identical to Python for that subset
(core-rs/equivalence.py, tests/test_accel.py).
"""

from __future__ import annotations

import json
import os
import warnings
from copy import deepcopy

MISSING = object()
ENV = "SCHEMANTICS_ACCEL"
REGISTER_NAMES = (
    "equipment",
    "valves",
    "instruments",
    "lines",
    "io",
    "datasheets",
    "mto",
    "streams",
    "changes",
)
_module = None
_loaded = False


def module():
    """The extension module when the accelerator is on, else None."""
    global _module, _loaded
    if not _loaded:
        _loaded = True
        choice = os.environ.get(ENV, "").strip().lower()
        if choice == "rust":
            try:
                import schemantics_core
            except ImportError as error:
                warnings.warn(
                    f"{ENV}=rust but schemantics_core is not installed ({error}); "
                    "using the Python core.",
                    RuntimeWarning,
                    stacklevel=3,
                )
            else:
                _module = schemantics_core
        elif choice not in ("", "python", "0", "off"):
            warnings.warn(
                f"{ENV}={choice!r} is not 'rust' or 'python'; using the Python core.",
                RuntimeWarning,
                stacklevel=3,
            )
    return _module


def reset() -> None:
    """Forget the cached choice so the next call reads the environment again."""
    global _module, _loaded
    _module, _loaded = None, False


def active() -> bool:
    return module() is not None


class _Fallback(Exception):
    """The Rust result cannot be given back exactly as Python would."""


def _findings(text, project):
    return [
        {
            "code": i["code"],
            "path": i["path"],
            "level": i["level"],
            "message": i["message"],
            "fix": i["fix"],
        }
        for i in json.loads(text)
    ]


def _changes(text, a, b):
    # before/after are copied from the caller's objects, as Python does, so
    # nested dicts keep their own key order rather than canonical order.
    out = []
    for c in json.loads(text):
        group, uid, field = c["group"], c["id"], c["field"]
        change = {
            "group": group,
            "id": uid,
            "field": field,
            "action": c["action"],
            "before": deepcopy(a[group].get(uid, {}).get(field)),
            "after": deepcopy(b[group].get(uid, {}).get(field)),
        }
        if "present" in c:
            change["present"] = c["present"]
        out.append(change)
    return out


def _joins_lists(plant):
    """True when every refs/streams that registers joins is a list.

    Python joins whatever it is given (a dict's keys in insertion order, a
    string's characters); Rust joins in key order. check rejects both.
    """
    for group, field in (("objects", "refs"), ("lines", "streams")):
        for row in plant[group].values():
            if field in row and not isinstance(row[field], list):
                return False
    return True


def _registers(text, plant, previous=None):
    if not _joins_lists(plant):
        raise _Fallback
    data = json.loads(text)
    for name in REGISTER_NAMES:
        for row in data[name]["rows"]:
            # Python hands back the plant's own objects; a container cell
            # (only in plants check rejects) would lose its key order here.
            if any(isinstance(cell, (dict, list)) for cell in row):
                raise _Fallback
    return {
        name: {"header": data[name]["header"], "rows": data[name]["rows"]}
        for name in REGISTER_NAMES
    }


_DECODE = {
    "check": _findings,
    "digest": lambda text, data: text,
    "diff": _changes,
    "registers": _registers,
}


def call(name, *args):
    """Run the Rust version of ``name``, or return MISSING to use Python."""
    core = module()
    if core is None:
        return MISSING
    try:
        return _DECODE[name](getattr(core, name)(*args), *args)
    except (core.Unsupported, core.CoreError, _Fallback):
        return MISSING
