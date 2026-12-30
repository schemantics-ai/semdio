"""Derived indexes and strict checks for single-sheet drawing edits.

This private API adds no persisted fields. A candidate identifies related
representations of a function, never a physical merge. A component describes
undirected piping continuity, including valves regardless of operating state.
"""

import re
from collections import Counter, defaultdict
from math import isfinite

from . import _piping
from .editable import Drawing


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _components(nodes, pairs):
    graph = {k: set() for k in nodes}
    for a, b in pairs:
        graph[a].add(b)
        graph[b].add(a)
    seen = set()
    for first in sorted(graph):
        if first in seen:
            continue
        todo = [first]
        members = []
        while todo:
            k = todo.pop()
            if k in seen:
                continue
            seen.add(k)
            members.append(k)
            todo.extend(graph[k] - seen)
        yield sorted(members)


def _fixed(p):
    parts = {
        k: (
            o["kind"],
            {
                a: b
                for a, b in o["drawing"].items()
                if a not in ("tag", "displayFields", "state")
            },
        )
        for k, o in p["objects"].items()
    }
    edges = {
        k: (
            e["start"],
            e["end"],
            e["streams"],
            e["sourcePort"],
            e["targetPort"],
            e["mode"],
            {a: b for a, b in e.get("route", {}).items() if a != "via"},
        )
        for k, e in p["lines"].items()
    }
    notes = {
        k: {a: b for a, b in t.items() if a != "position"}
        for k, t in p.get("annotations", {}).items()
    }
    loops = {uid: tag is not None for uid, tag in p.get("controlLoops", {}).items()}
    piping = {
        table: {
            uid: {k: v for k, v in record.items() if k != "properties"}
            for uid, record in entries.items()
        }
        for table, entries in p.get("pipingIdentity", {}).items()
    }
    registry = p.get("engineering", {})
    ownership = {
        table: {
            key: {k: v for k, v in row.items() if k != "properties"}
            for key, row in registry.get(table, {}).items()
        }
        for table in ("equipment", "internals")
    }
    return (
        parts,
        edges,
        notes,
        "controlLoops" in p,
        loops,
        piping,
        ownership,
        registry.get("nozzles", {}),
        p.get("document", {}).get("id"),
        p.get("document", {}).get("modelId"),
        p.get("document", {}).get("properties"),
        {key: (parts[0], parts[2]) for key, parts in p.get("document", {}).get("tagParts", {}).items()},
        {
            table: {
                key: (
                    {name: value for name, value in row.items() if name != "fail"}
                    if table == "systems"
                    else row
                )
                for key, row in entries.items()
            }
            for table, entries in p.get("instrumentation", {}).items()
        },
    )


def _signals(d):
    table = {}
    for k, t in d.parts.items():
        links = t.get("signalLinks", [])
        _require(isinstance(links, list), "Invalid signal links")
        for pin in links:
            _require(
                isinstance(pin, dict)
                and {"handle", "end", "peer"} <= pin.keys()
                and isinstance(pin["handle"], str),
                "Invalid signal reference",
            )
            handle, i = pin["handle"], pin["end"]
            _require(type(i) is int and i in (0, 1) and handle, "Invalid signal end")
            ends = table.setdefault(handle, [None, None])
            _require(ends[i] is None, "Repeated signal end")
            ends[i] = (k, pin["peer"])
    for h, (a, b) in sorted(table.items()):
        u = a[0] if a else None
        v = b[0] if b else None
        _require(
            u != v and (not a or a[1] == v) and (not b or b[1] == u),
            "Invalid signal peer",
        )
        yield dict(id=h, start=u, end=v)


def _assets(d, signals):
    parts = {
        k: t
        for k, t in d.parts.items()
        if t["group"] in ("equipment", "instrument", "valve", "actuator")
    }
    freq = Counter(t["tag"] for t in parts.values())
    pairs = []
    for w in signals:
        u, v = w["start"], w["end"]
        if u not in parts or v not in parts:
            continue
        a, b = parts[u], parts[v]
        if (
            a["group"] == b["group"] == "instrument"
            and a["tag"] == b["tag"]
            and re.fullmatch("[A-Za-z]{2,}-?[0-9]+[A-Za-z0-9]*", a["tag"])
            and a.get("sourceTag", a["tag"]) == b.get("sourceTag", b["tag"])
        ):
            pairs.append((u, v))
    for members in _components(parts, pairs):
        t = parts[members[0]]
        tag = t["tag"]
        if len(members) > 1:
            status, why = "candidate", "same_tag_and_signal"
        elif tag.startswith(("TMP-", "?")):
            status, why = "review", "placeholder"
        elif freq[tag] > 1:
            status, why = "review", "repeat_without_signal"
        elif not re.search("[0-9]", tag) or re.fullmatch("I?[0-9]+", tag):
            status, why = "review", "ambiguous_label"
        else:
            status, why = "single", "single_occurrence"
        yield dict(
            id="asset_" + members[0],
            group=t["group"],
            tag=tag,
            members=members,
            status=status,
            reason=why,
        )


def inspect_drawing(plant, baseline=None):
    """Validate a drawing and optionally restrict changes to identity-preserving edits."""
    d = Drawing(plant)
    d.validate()
    notes = plant.get("annotations", {})
    _require(not set(notes).intersection(d.parts), "Annotation shadows an object")
    handles = set()
    for k, t in {**notes, **d.parts}.items():
        h = t.get("sourceHandle")
        if h:
            _require(h not in handles, "Duplicate source handle")
            handles.add(h)
        if k in notes:
            u = t.get("ownerId")
            _require(
                u is None or (u in d.parts and d.parts[u].get("annotationId") == k),
                "Orphan annotation",
            )
            _require(
                isinstance(t.get("position"), list)
                and len(t["position"]) >= 2
                and all(type(x) in (float, int) and isfinite(x) for x in t["position"]),
                "Invalid annotation position",
            )
            continue
        if "annotationId" in t:
            _require(
                notes.get(t["annotationId"], {}).get("ownerId") == k,
                "Missing owner annotation",
            )
        _require(all(isfinite(x) for x in d.position(k)), "Invalid position")
    signals = list(_signals(d))
    for signal in signals:
        _require(signal["id"] not in handles, "Signal handle collision")
        handles.add(signal["id"])
    signal_ids = {w["id"] for w in signals}
    endpoints = defaultdict(list)
    lines = {}
    direct = _piping.direct_ids(plant)
    for lid, path in d.routes().items():
        e = plant["lines"][lid]
        r = e["route"]
        s = e["streams"][0]
        h = r.get("sourceHandle")
        if h:
            _require(h not in handles, "Duplicate line handle")
            handles.add(h)
        if e["mode"] == "signal":
            uid = h or lid
            _require(uid not in signal_ids, "Duplicate signal identifier")
            signal_ids.add(uid)
            signals.append(dict(id=uid, start=e["start"], end=e["end"]))
            continue
        row = dict(
            id=lid,
            tag=d.groups[s]["tag"],
            stream=s,
            inferred=bool(r.get("scanEvidence")),
            pending=False,
        )
        for side, pt in [("start", path[0]), ("end", path[-1])]:
            k = e[side]
            t = d.parts[k]
            endpoints[k].append(lid)
            _require(
                all(
                    abs(a + b - c) < 1e-6 for a, b, c in zip(d.position(k), r[side], pt)
                ),
                "Detached endpoint",
            )
            row[side] = k
            row[side + "_owner"] = t.get("owner", k)
            row["pending"] |= t.get("resolution") == "unresolved"
            row["inferred"] |= t.get("resolution") == "inferred" or (
                t["group"] == "junction" and not t.get("sourceHandle")
            )
            row[side + "_port"] = r.get(
                "sourceName" if side == "start" else "targetName", ""
            )
            row[side + "_kind"] = t.get("connectionKind", t["group"])
        if lid in direct:
            row["direct"] = True
        lines[lid] = row
    pairs = []
    for k, edges in endpoints.items():
        t = d.parts[k]
        if t["group"] in ("junction", "valve", "nozzle", "fitting"):
            pairs.extend((edges[0], l) for l in edges[1:])
    components = {}
    for members in _components(lines, pairs):
        key = "network_" + members[0]
        components[key] = members
        for lid in members:
            lines[lid]["component"] = key
    if baseline is not None:
        _require(
            _fixed(plant) == _fixed(baseline),
            "Edited immutable identity or connectivity",
        )
        for table, entries in baseline.get("engineering", {}).items():
            if table == "nozzles":
                continue
            for key, old in entries.items():
                new = plant.get("engineering", {}).get(table, {}).get(key, {})
                _require(
                    old.get("properties", old).keys()
                    <= new.get("properties", new).keys(),
                    f"{key}: engineering property removed",
                )
        for table, entries in baseline.get("pipingIdentity", {}).items():
            for key, old in entries.items():
                new = plant["pipingIdentity"][table][key]
                _require(
                    old.get("properties", {}).keys()
                    <= new.get("properties", {}).keys(),
                    f"{key}: piping property removed",
                )
    return dict(
        assets=list(_assets(d, signals)),
        loops=d._loop_records(),
        lines=[lines[k] for k in sorted(lines)],
        signals=sorted(signals, key=lambda w: w["id"]),
        components=components,
    )
