"""Deterministic state transitions. Compare every Python edit to an independent Rust transaction."""

import argparse
from collections import Counter
from copy import deepcopy
import json
import math
import random
import subprocess

from semdio import Drawing, inspect_drawing


def fixture(i):
    x, y = i % 91 + 105, i // 91 + 153
    return Drawing.from_observations(
        f"feed-{i}",
        {
            "tank": dict(
                kind="tank",
                group="equipment",
                tag=f"T-{i}",
                box=[x - 40, y - 50, 80, 100],
                ports={"N1": [x + 40, y], "N2": [x - 40, y]},
            ),
            "valve": dict(
                kind="gate_valve",
                group="valve",
                tag=f"V-{i}",
                box=[x + 350, y - 20, 50, 40],
                ports={"left": [x + 350, y], "right": [x + 400, y]},
            ),
        },
        [dict(a="tank.N1", b="valve.left", tag="Supply")],
    )


def command(d, rng, i, *, vary_geometry=False):
    key, value, op = rng.choice(
        [
            ("tank", [rng.randint(90, 170), rng.randint(100, 190)], "move"),
            ("tank", f"TK-{i}", "rename"),
            ("port_tank_N1", rng.randint(-35, 35), "slide"),
            ("valve", rng.choice(["FC", "FO", "FL"]), "state"),
            ("valve", rng.choice(["gate_valve", "ball_valve"]), "replace"),
            ("port_tank_N1", f"S{i}", "nozzle"),
            ("stream_0", f"L-{i}", "rename"),
        ]
    )
    if i in (20, 60):
        pts = d.route("line_0")
        seg = max(range(len(pts) - 1), key=lambda n: math.dist(pts[n], pts[n + 1]))
        # Keep legacy fixed-seed sequences reproducible. Nightly runs also
        # vary the two mandatory geometry edits in every sequence.
        if vary_geometry:
            value = rng.randint(15, 35) if i == 20 else f"HV-{rng.randrange(100000)}"
        else:
            value = 25 if i == 20 else "HV-NEW"
        return dict(
            op="offset" if i == 20 else "insert",
            id="stream_0",
            value=value,
            line="line_0",
            segment=seg,
        )
    return dict(op=op, id=key, value=value)


def execute(d, cmd):
    opts = {k: v for k, v in cmd.items() if k not in ("op", "id", "value")}
    return d.edit(cmd["op"], cmd["id"], cmd.get("value"), **opts)[0]


def replay(proc, plant, cmds):
    proc.stdin.write(
        json.dumps(plant, allow_nan=False)
        + "\t"
        + json.dumps(cmds, allow_nan=False)
        + "\n"
    )
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line.startswith(("ok ", "err ")):
        raise RuntimeError("Missing replay response")
    return line.startswith("ok "), json.loads(line.split(" ", 1)[1])


def run(proc, number, seed, *, vary_geometry=False):
    rng = random.Random(seed)
    counts = Counter()
    for n in range(number):
        d = fixture(n)
        if vary_geometry and n % 2 == 0:
            d.parts["valve"].update(
                loopIds=[f"F-{n}"],
                displayFields=["V-", str(n)],
                fieldLayout=[None, [0, 5, 3, 90]],
            )
        if vary_geometry and n % 4 == 0:
            d.groups["stream_0"]["labels"] = [
                {
                    "field": "tag",
                    "routeAnchor": {"line": "line_0", "fraction": 0.5},
                    "position": [0, -15],
                    "leader": [[0, -10], [0, 0]],
                }
            ]
            d.actuator(
                "drive", "valve", f"A-{n}", [0, -30], displayFields=["A", f"-{n}"]
            )
            d.add(
                "pos",
                f"FY-{n}",
                "positioner",
                220,
                60,
                "instrument",
                positionsValve="valve",
            )
            d.connect("control", "pos", "drive", "signal", "Command", mode="signal")
        identified = vary_geometry and n % 4 == 1
        terminated = identified and n % 8 == 1
        if identified:
            d.add("isolation", f"ISO-{n}", "ball_valve", 810, 150, "valve")
            d.connect(
                "outlet",
                "valve",
                "isolation",
                "stream_0",
                "Supply",
                start_offset=[25, 0],
            )
            dn = ("25", "50", "80")[n % 3]
            diameter = {
                "NominalDiameterNumericalValueRepresentation": dn,
                "NominalDiameterTypeRepresentation": "DN",
                "NominalDiameterRepresentation": "DN " + dn,
                "NominalDiameterStandard": "Plant/Enumerations.NominalDiameterStandardClassification.Din2448ObjectDn"
                + dn,
            }
            d = d.with_piping_identity(
                {
                    "Source": {
                        "object": "valve",
                        "port": "out",
                        "properties": diameter,
                    },
                    "Target": {"object": "isolation", "port": "in"},
                },
                {
                    f"Segment{n}": {
                        "stream": "stream_0",
                        "lines": ["outlet"],
                        "sourceCount": 1,
                        "properties": {
                            **diameter,
                            "PipingClassCode": f"C{n}",
                            "SegmentNumber": f"S{n}",
                        },
                    }
                },
            )
            identity = d.plant["pipingIdentity"]
            segment = identity["segments"][f"Segment{n}"]
            segment["sourceNode"] = "Source"
            identity["nodes"]["Other"] = {"object": "isolation", "port": "out"}
            segment["targetNode"] = "Other"
            if terminated:
                d.add(
                    "cap",
                    f"F-{n}",
                    "blind_flange",
                    834,
                    150,
                    "fitting",
                    width=8,
                    height=20,
                )
                d.connect(
                    "joint",
                    "isolation",
                    "cap",
                    "stream_0",
                    "Supply",
                    start_offset=[20, 0],
                    end_offset=[-4, 0],
                )
                identity["nodes"]["Blind"] = {"object": "cap", "port": "in"}
                segment.update(
                    lines=["outlet", "joint"],
                    direct=["joint"],
                    targetNode="Blind",
                    sourceCount=2,
                )
            expected = deepcopy(identity)
        engineering = vary_geometry and n % 4 == 3
        if engineering:
            pressure = {
                "unit": "Core/PhysicalQuantities.PressureGaugeUnit.Bar",
                "value": n + 1,
            }
            d = d.with_engineering(
                equipment={
                    "tank": {
                        "type": "Tank",
                        "properties": {
                            "CylinderLength": {
                                "value": 4,
                                "unit": "Core/PhysicalQuantities.LengthUnit.Metre",
                            }
                        },
                    }
                },
                internals={
                    "C": {
                        "type": "Chamber",
                        "owner": "tank",
                        "properties": {"UpperLimitDesignPressure": pressure},
                    }
                },
                nozzles={"port_tank_N1": "C"},
                systems={"stream_0": {"FluidCode": "W"}},
                components={"valve": {"PipingClassCode": "A"}},
            )
            expected_engineering = d.engineering_records()
        controlled = vary_geometry and n % 4 == 2
        if controlled:
            d.nozzle("probe", "tank", "N3", [0, -50])
            d.actuator("motor", "valve", f"YC-{n}", [0, -36])
            d.add(
                "controller",
                f"PIC-{n}",
                "process_function",
                200,
                50,
                "instrument",
                loopIds=[f"F-{n}"],
            )
            d = d.with_instrumentation(
                functions={
                    "controller": {
                        "category": "P",
                        "functions": "IC",
                        "location": "CentralLocation",
                    }
                },
                systems={
                    "system": {
                        "number": f"PV-{n}",
                        "actuator": "motor",
                        "device": "general",
                        "valveTag": "YV",
                        "fail": "FailClose",
                    }
                },
                generators={
                    "sensor": {
                        "function": "controller",
                        "number": "PT",
                        "sensing": "probe",
                    }
                },
                actuations={
                    "output": {
                        "function": "controller",
                        "system": "system",
                        "number": "PV",
                    }
                },
                signals={
                    "measured": {"source": "sensor", "target": "controller"},
                    "command": {"source": "controller", "target": "output"},
                },
                nozzles={"probe": "InstrumentNozzle"},
            )
            sensing, fail = "probe", "FailClose"
        documented = vary_geometry and n % 5 == 0
        if documented:
            d = d.with_document(
                f"meta_{n}",
                {
                    "BlockName": None,
                    "DrawingSubTitle": {"en": "Feed", "ko": "공급"},
                    "TotalNumberOfSheets": 1,
                },
                {"tank": ["T-", str(n), ""]},
            )
        original = deepcopy(d.plant)
        commands = []
        inserted = None
        # Preserve the historic fixed fixture. Vary how long the inserted
        # device survives without displacing any required actuator edit.
        removal = (61, 62, 63, 64, 66, 67, 68, 69)[n % 8] if vary_geometry else 100
        for i in range(100):
            cmd = command(d, rng, i, vary_geometry=vary_geometry)
            if documented and cmd["op"] == "rename" and cmd["id"] == "tank":
                cmd["value"] = f"T-{i:04d}"
            if "drive" in d.parts and i in (5, 35, 65, 85):
                cmd = {
                    "op": "move",
                    "id": "valve",
                    "value": [rng.randint(520, 650), rng.randint(110, 250)],
                }
            if "drive" in d.parts and i in (1, 45):
                cmd = {
                    "op": "define_loop" if i == 1 else "rename_loop",
                    "id": f"F-{n}",
                    "value": f"FC-{i}",
                }
            if "drive" in d.parts and i in (2, 3, 90):
                cmd = {
                    "op": "set_loops",
                    "id": "pos" if i == 2 else "drive",
                    "value": [] if i == 90 else [f"F-{n}"],
                }
            if "drive" in d.parts and i == 40:
                cmd = {"op": "rename", "id": "valve", "value": f"FV-{n}"}
            if "drive" in d.parts and i in (10, 70):
                cmd = {
                    "op": "mount_offset",
                    "id": "drive",
                    "value": [0, -rng.randint(25, 60)],
                }
            if identified and i in (7, 55):
                code = f"R{n}-{i}"
                cmd = {
                    "op": "update_piping",
                    "id": f"Segment{n}",
                    "value": {"PipingClassCode": code},
                }
                expected["segments"][f"Segment{n}"]["properties"]["PipingClassCode"] = (
                    code
                )
            if terminated and i in (13, 75):
                cmd = {
                    "op": "move",
                    "id": "isolation",
                    "value": [rng.randint(750, 850), rng.randint(120, 180)],
                }
            if engineering and i in (9, 75):
                limit = {**pressure, "value": n + i}
                cmd = {
                    "op": "update_engineering",
                    "id": "C",
                    "table": "internals",
                    "value": {"UpperLimitDesignPressure": limit},
                }
                expected_engineering["internals"]["C"]["properties"][
                    "UpperLimitDesignPressure"
                ] = limit
            if controlled:
                if i in (9, 70):
                    sensing = "port_tank_N1" if i == 9 else "probe"
                    cmd = {"op": "retarget_sensor", "id": "sensor", "value": sensing}
                elif i != removal and (cmd["op"] == "state" or i == 35):
                    fail = "FailOpen" if fail == "FailClose" else "FailClose"
                    cmd = {"op": "set_fail_action", "id": "system", "value": fail}
            if i == removal:
                assert inserted is not None
                cmd = {"op": "remove_inline", "id": inserted}
            if i == 60:
                # Splitting makes implicit elbows explicit. Preserve their
                # original order, independently of the two later segments.
                expected_via = deepcopy(d.route("line_0")[1:-1])
            before = deepcopy(d.plant)
            # The moving valve can touch the outlet of a newly inserted valve.
            # Check the rejection in both engines, then count only a legal move.
            if cmd["op"] == "move" and cmd["id"] == "valve":
                for line in d.plant["lines"].values():
                    if line["end"] != "valve" or line["mode"] != "pipe":
                        continue
                    route = line["route"]
                    x, y = cmd["value"]
                    start = d.position(line["start"])
                    outlet = [start[j] + route["start"][j] for j in (0, 1)]
                    inlet = [x + route["end"][0], y + route["end"][1]]
                    if inlet == outlet and not route["via"]:
                        try:
                            execute(d, cmd)
                        except ValueError as exc:
                            assert "Zero-length route" in str(exc)
                        else:
                            raise AssertionError(
                                (seed, n, i, "accepted collapsed pipe")
                            )
                        assert d.plant == before and not replay(proc, before, [cmd])[0]
                        cmd = dict(cmd, value=[x + 1, y])
            commands.append(cmd)
            new = execute(d, cmd)
            ok, other = replay(proc, before, [cmd])
            assert before == d.plant and ok and new.plant == other, (
                n,
                i,
                cmd,
                other if not ok else "state mismatch",
            )
            d = Drawing(json.loads(json.dumps(new.plant, allow_nan=False)))
            if vary_geometry and n % 2 == 0:
                assert d.parts["valve"]["fieldLayout"] == [None, [0, 5, 3, 90]]
                assert d.parts["valve"]["loopIds"] == [f"F-{n}"]
            if "drive" in d.parts:
                x, y = d.position("valve")
                dy = d.parts["drive"]["offset"][1]
                assert d.position("drive") == d.route("control")[-1] == [x, y + dy]
                if i >= 1:
                    assert d.plant["controlLoops"][f"F-{n}"] == (
                        "FC-1" if i < 45 else "FC-45"
                    )
                assert ("loopIds" in d.parts["drive"]) == (3 <= i < 90)
                assert ("loopIds" in d.parts["pos"]) == (i >= 2)
                assert (
                    d.groups["stream_0"]["labels"]
                    == original["streams"]["stream_0"]["drawing"]["labels"]
                )
                assert d.parts["drive"]["tag"] == f"A-{n}"
                assert d.parts["drive"]["displayFields"] == ["A", f"-{n}"]
            if documented:
                doc = d.plant["document"]
                assert doc["properties"] == original["document"]["properties"]
                assert doc["tagParts"]["tank"] == ["T-", d.parts["tank"]["tag"][2:], ""]
            if engineering:
                assert d.plant["engineering"] == expected_engineering
            if controlled:
                (row,) = d.control_paths()
                assert row["inputs"][0]["sensing"] == sensing
                assert row["outputs"][0]["fail"] == fail
                assert row["outputs"][0]["valve"] == "valve"
            graph = inspect_drawing(d.plant)
            assert (
                len(graph["lines"]) == 1 + (60 <= i < removal) + identified + terminated
            )
            if identified:
                assert d.plant["pipingIdentity"] == expected
                if terminated:
                    x, y = d.position("isolation")
                    assert d.position("cap") == [x + 24, y]
                    assert d.route("joint") == [[x + 20, y]]
                assert d.plant["lines"]["outlet"]["start"] == "valve"
                assert d.plant["lines"]["outlet"]["end"] == "isolation"
            assert len(graph["components"]) == 1
            assert d.route("line_0")[0] == d.position("port_tank_N1")
            assert (
                d.plant["lines"]["line_0"]["route"]["sourceName"]
                == d.parts["port_tank_N1"]["name"]
            )
            assert d.parts["port_tank_N1"]["owner"] == "tank"
            assert d.position("port_tank_N1") == [
                a + b
                for a, b in zip(d.position("tank"), d.parts["port_tank_N1"]["offset"])
            ]
            assert {e["stream"] for e in graph["lines"]} == {"stream_0"}
            assert any(e["end"] == "valve" for e in graph["lines"])
            key, op, value = cmd["id"], cmd["op"], cmd.get("value")
            if op == "move":
                assert d.position(key) == value
            elif op == "mount_offset":
                assert d.parts[key]["offset"] == value
            elif op == "rename":
                assert (d.groups if key in d.groups else d.parts)[key]["tag"] == value
            elif op == "slide":
                assert d.parts[key]["offset"][d.parts[key]["axis"]] == value
            elif op == "nozzle":
                assert d.parts[key]["name"] == value
            elif op == "state":
                assert d.parts[key]["state"] == value
            elif op == "replace":
                assert d.plant["objects"][key]["kind"] == value
            elif op == "insert":
                assert sum(t.get("tag") == value for t in d.parts.values()) == 1
                (inserted,) = d.parts.keys() - before["objects"].keys()
                (tail,) = d.plant["lines"].keys() - before["lines"].keys()
            elif op == "remove_inline":
                # No extra deletion, changes to unrelated records or stale
                # IDs. The original process ports must be connected again.
                expected_plant = deepcopy(before)
                del expected_plant["objects"][key], expected_plant["sheets"]["D01"][key]
                del expected_plant["lines"][tail]
                e = expected_plant["lines"]["line_0"]
                source = original["lines"]["line_0"]
                e["end"], e["targetPort"] = source["end"], source["targetPort"]
                e["route"].update(
                    via=expected_via,
                    end=source["route"]["end"],
                    targetName=source["route"]["targetName"],
                )
                assert d.plant == expected_plant, (
                    seed,
                    n,
                    i,
                    "unexpected removal side effects",
                )
            elif op == "offset":
                assert d.route("line_0") != Drawing(before).route("line_0")
            counts[op] += 1
        ok, rust_batch = replay(proc, original, commands)
        batch = Drawing.from_json(json.dumps(original), commands=commands)
        assert ok and batch.plant == d.plant == rust_batch, (seed, n, "batch mismatch")
    print(json.dumps(dict(seed=seed, steps=sum(counts.values()), operations=counts)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sequences", type=int, default=10)
    parser.add_argument("--seed", type=int, default=812)
    parser.add_argument("--rust", default="rust/target/release/examples/replay")
    parser.add_argument("--vary-geometry", action="store_true")
    args = parser.parse_args()
    if not __debug__ or args.sequences < 1:
        raise SystemExit("Enable assertions and use a positive sequence count")
    with subprocess.Popen(
        [args.rust], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as proc:
        try:
            run(proc, args.sequences, args.seed, vary_geometry=args.vary_geometry)
        finally:
            proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("Rust replay exited unsuccessfully")
