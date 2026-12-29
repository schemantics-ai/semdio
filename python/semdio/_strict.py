"""Strict JSON boundary shared by the Python and Rust drawing workflows."""

import json
import math


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Repeated field {key}")
        result[key] = value
    return result


def _check(value, depth=0):
    if isinstance(value, (dict, list)):
        if depth >= 128:
            raise ValueError("JSON nesting exceeds 128")
        if isinstance(value, dict):
            for key, item in value.items():
                key.encode("utf-8")
                _check(item, depth + 1)
        else:
            for item in value:
                _check(item, depth + 1)
    elif isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Non-finite JSON number")


def parse_strict(text):
    """Decode JSON text, rejecting repeated fields, non-finite values and lone surrogates.

    Accept at most 128 nested arrays or objects. Validate drawing semantics separately.
    """
    if not isinstance(text, str):
        raise TypeError("Expected decoded JSON text")
    try:
        result = json.loads(text, object_pairs_hook=_unique)
    except RecursionError as exc:
        raise ValueError("JSON nesting exceeds 128") from exc
    _check(result)
    return result
