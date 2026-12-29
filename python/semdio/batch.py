"""One strict JSON revision plus detached connection records."""

import json

from .editable import Drawing

try:
    from _semdio_fast import try_edit
except ImportError:
    try_edit = None


def _plain(cmd):
    # JSON coercion must not turn e.g. IntEnum coordinates into accepted ints.
    if (
        type(cmd) is not dict
        or cmd.keys() != {"op", "id", "value"}
        or not all(type(k) is str for k in cmd)
        or type(cmd["op"]) is not str
        or type(cmd["id"]) is not str
    ):
        return False
    value = cmd["value"]
    return type(value) is str or (
        type(value) is list and all(type(v) in (int, float) for v in value)
    )


def edit_json(text: str, commands: list[dict]) -> tuple[str, list[dict]]:
    """Apply a batch atomically, returning compact JSON and physical connections.

    The optional Rust extension accepts a subset of compact drawings. Replay
    unsupported input through Drawing for the full command set and diagnostics.
    """
    if commands is None:
        raise ValueError("Expected a nonempty list of commands")
    if (
        try_edit is not None
        and type(text) is str
        and type(commands) is list
        and all(map(_plain, commands))
    ):
        try:
            result = try_edit(text, json.dumps(commands))
        except ValueError:
            # A lone surrogate or oversized integer needs Python diagnostics.
            result = None
        if result is not None:
            return result
    drawing = Drawing.from_json(text, commands=commands)
    return json.dumps(drawing.plant, separators=(",", ":")), drawing.connections()
