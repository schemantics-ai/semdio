"""Restore disputed contact fields from a caller-trusted copy of the same drawing."""

import json
from copy import deepcopy

from semdio import Drawing
from semdio.editable import RouteConflicts


def _same(left, right, subject):
    # Python equality treats True and 1 as equal. Evidence includes JSON types.
    if json.dumps(left, sort_keys=True, allow_nan=False) != json.dumps(
        right, sort_keys=True, allow_nan=False
    ):
        raise ValueError(f"Changed evidence for {subject}")


def restore_contacts(source, *, trusted):
    """Return a separate validated revision and a field log, or fail the whole batch.

    The caller must establish provenance. A matching drawing name is insufficient.
    Never infer branch topology or physical port identity from the picture.
    """
    prior = Drawing(trusted)
    prior.validate()
    result = Drawing(deepcopy(source))
    try:
        result.validate()
    except RouteConflicts as conflict:
        collapsed = set(conflict.collapsed)
        shared = conflict.shared
    else:
        raise ValueError("No route conflicts to restore")
    _same(source["name"], trusted["name"], "drawing")
    changes = []
    affected = collapsed.union(*shared.values())
    for uid in sorted(affected):
        edge = result.plant["lines"][uid]
        if uid not in trusted["lines"]:
            raise ValueError(f"No prior line {uid}")
        old = trusted["lines"][uid]
        group = edge["streams"][0]
        _same(source["streams"][group], trusted["streams"].get(group), group)
        for side, field in (("start", "sourcePort"), ("end", "targetPort")):
            obj = edge[side]
            _same(source["objects"][obj], trusted["objects"].get(obj), obj)
            _same(result.position(obj), prior.position(obj), obj)
            if uid in shared.get((obj, edge[field]), ()) and edge[field] != old.get(
                field
            ):
                changes.append((uid, field, edge[field], old.get(field)))
                edge[field] = old.get(field)
        if uid in collapsed and old.get("route", {}).get("joint") is True:
            changes.append((uid, "route.joint", None, True))
            edge["route"]["joint"] = True
        _same(edge, old, uid)
    result.validate()
    return result, changes
