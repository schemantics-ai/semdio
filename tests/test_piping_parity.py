"""Stable piping references across Python transactions and Rust replay."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path

from semdio import Drawing, edit_json
from semdio.batch import try_edit

from tools.stress import replay

REPLAY = Path(__file__).resolve().parents[1] / "rust/target/release/examples/replay"
if sys.platform == "win32":
    REPLAY = REPLAY.with_suffix(".exe")

MOVE = {"op": "move", "id": "tank", "value": [140, 115]}


def model():
    d = Drawing.create("Transfer")
    d.add("tank", "T-1", "tank", 100, 100, "equipment", width=80, height=100)
    d.nozzle("outlet", "tank", "N1", [40, 0])
    d.add("valve", "HV-1", "gate_valve", 400, 100, "valve")
    d.add("stop", "HV-2", "ball_valve", 700, 100, "valve")
    d.connect("feed", "outlet", "valve", "water", "Supply")
    d.connect("tail", "valve", "stop", "water", "Supply")
    identity = {
        "nodes": {
            "N.out": {"object": "outlet", "port": "out"},
            "N-in": {"object": "valve", "port": "in"},
            "_1": {"object": "valve", "port": "out"},
            "N4": {"object": "stop", "port": "in"},
            "spare": {"object": "stop", "port": "out"},
        },
        "segments": {"S": {"stream": "water", "lines": ["feed", "tail"]}},
    }
    return d.with_piping_identity(**identity)


class PipingBatch(unittest.TestCase):
    def test_batch_preserves_identity_and_refuses_stale_socket(self):
        d = model()
        edits = [MOVE, {"op": "rename", "id": "valve", "value": "HV-9"}]
        text = json.dumps(d.plant, separators=(",", ":"))
        expected = d.transaction(edits)
        if try_edit:
            self.assertIsNone(try_edit(text, json.dumps(edits)))
        saved, rows = edit_json(text, edits)
        self.assertEqual(json.loads(saved), expected.plant)
        self.assertEqual(rows, expected.connections())
        self.assertEqual(json.loads(saved)["pipingIdentity"], d.plant["pipingIdentity"])
        self.assertEqual(rows[0]["vertices"][0], [180, 115])
        del d.plant["pipingIdentity"]["nodes"]["N.out"]
        damaged = json.dumps(d.plant, separators=(",", ":"))
        if try_edit:
            self.assertIsNone(try_edit(damaged, json.dumps(edits)))
        with self.assertRaises(ValueError):
            edit_json(damaged, edits)


@unittest.skipUnless(REPLAY.is_file(), "Build the Rust release replay example first")
class PipingParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen(
            [str(REPLAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )

    @classmethod
    def tearDownClass(cls):
        cls.proc.stdin.close()
        cls.proc.wait(timeout=10)
        cls.proc.stdout.close()

    def compare(self, d, *commands, valid=True):
        before = deepcopy(d.plant)
        edits = list(commands) or [MOVE]
        ok, response = replay(self.proc, before, edits)
        self.assertEqual(
            ok, valid, response if not ok else "Rust accepted invalid piping"
        )
        if valid:
            after = d.transaction(edits)
            self.assertEqual(after.plant, response)
            if not any(c["op"] == "update_piping" for c in edits):
                self.assertEqual(response["pipingIdentity"], before["pipingIdentity"])
            reopened = Drawing.from_json(json.dumps(response))
            self.assertEqual(reopened.plant, response)
        else:
            with self.assertRaises(ValueError):
                d.transaction(edits)
        self.assertEqual(d.plant, before)
        if valid:
            return reopened

    def test_segment_properties(self):
        def dn(size, standard="Din2448"):
            return {
                "NominalDiameterNumericalValueRepresentation": size,
                "NominalDiameterTypeRepresentation": "DN",
                "NominalDiameterRepresentation": "DN " + size,
                "NominalDiameterStandard": f"Plant/Enumerations.NominalDiameterStandardClassification.{standard}ObjectDn{size}",
            }

        d = model()
        identity = d.plant["pipingIdentity"]
        node = identity["nodes"]["N.out"]
        segment = identity["segments"]["S"]
        node["properties"] = dn("800", "Iso6708")
        role = "PrimarySecondaryPipingNetworkSegment"
        segment["properties"] = {
            **dn("50"),
            "FluidCode": "Qs",
            "PipingClassCode": "A-1",
            "SegmentNumber": "S2",
            "InsulationType": "Q",
            role: f"Plant/Enumerations.{role}Classification.SecondaryPipingNetworkSegment",
        }
        self.compare(d, MOVE, {"op": "rename", "id": "water", "value": "New"})
        update = {"op": "update_piping", "id": "S", "value": {"PipingClassCode": "B2"}}
        edited = self.compare(
            d, MOVE, update, {**update, "id": "N.out", "value": dn("80")}
        )
        current = edited.plant["pipingIdentity"]
        self.assertEqual(current["nodes"]["N.out"]["properties"], dn("80"))
        self.assertEqual(
            current["segments"]["S"]["properties"],
            {**segment["properties"], "PipingClassCode": "B2"},
        )
        for bad in [
            {"value": {}},
            {"value": None},
            {"id": "missing"},
            {"line": "feed"},
            {"value": {"NominalDiameterRepresentation": "DN 80"}},
            {"value": {"FluidCode": None}},
            {"id": "N.out"},
        ]:
            with self.subTest(bad=bad):
                self.compare(d, MOVE, update, {**update, **bad}, valid=False)
        segment["properties"] = {"FluidCode": "A" * 128}
        self.compare(d)
        for props in [
            None,
            {},
            [],
            {"Unknown": "x"},
            {"FluidCode": 4},
            {"FluidCode": "A" * 129},
            {"FluidCode": "A "},
            {"FluidCode": "B\nC"},
            {role: "Primary"},
            dn("800"),
            dn("51", "Iso6708"),
            {"NominalDiameterRepresentation": "DN 50"},
            {**dn("50"), "NominalDiameterTypeRepresentation": "NPS"},
            {**dn("50"), "NominalDiameterRepresentation": "DN 80"},
            {
                **dn("50"),
                "NominalDiameterStandard": dn("25")["NominalDiameterStandard"],
            },
        ]:
            with self.subTest(props=props):
                segment["properties"] = props
                self.compare(d, valid=False)
        segment["properties"] = {"SegmentNumber": "S1"}
        node["properties"] = {"FluidCode": "Q"}
        self.compare(d, valid=False)

    def test_move_retag_and_route_preserve_ids(self):
        self.compare(
            model(),
            MOVE,
            {"op": "rename", "id": "water", "value": "Return"},
            {"op": "rename", "id": "tank", "value": "T-2"},
            {"op": "nozzle", "id": "outlet", "value": "N3"},
            {"op": "offset", "id": "water", "line": "tail", "segment": 0, "value": 25},
        )
        d = model()
        identity = d.plant["pipingIdentity"]
        identity["nodes"]["_" + "a" * 127] = identity["nodes"].pop("spare")
        identity["segments"]["S" + "." * 127] = identity["segments"].pop("S")
        self.compare(d)
        identity["segments"].clear()
        self.compare(d)
        identity["nodes"].clear()
        self.compare(d)

    def test_edit_must_not_leave_dangling_references(self):
        d = model()
        d.parts["valve"]["added"] = True
        d.add("other", "HV-3", "gate_valve", 890, 100, "valve")
        d.connect("exit", "stop", "other", "return", "Return")
        reconnect = {
            "op": "reconnect",
            "id": "feed",
            "side": "end",
            "value": "other",
            "port": "out",
        }
        for edit in [
            reconnect,
            {"op": "regroup", "id": "water", "line": "feed", "value": "return"},
            {
                "op": "insert",
                "id": "water",
                "line": "feed",
                "segment": 0,
                "value": "HV-4",
            },
            {"op": "remove_inline", "id": "valve"},
        ]:
            with self.subTest(edit=edit):
                # The operation itself is legal before identity is attached.
                bare = deepcopy(d.plant)
                del bare["pipingIdentity"]
                Drawing(bare).transaction([MOVE, edit])
                self.compare(d, MOVE, edit, valid=False)
        d.plant["pipingIdentity"]["nodes"]["extra"] = {"object": "other", "port": "out"}
        reopened = self.compare(d, MOVE, reconnect)
        self.assertEqual(
            reopened.piping_records(),
            [
                {
                    "id": "feed",
                    "segment": "S",
                    "stream": "water",
                    "sourceNode": "N.out",
                    "targetNode": "extra",
                },
                {
                    "id": "tail",
                    "segment": "S",
                    "stream": "water",
                    "sourceNode": "_1",
                    "targetNode": "N4",
                },
            ],
        )

    def test_strict_shape_and_unique_ids(self):
        for bad in [
            None,
            [],
            {},
            {"nodes": {}},
            {"segments": {}},
            {"nodes": [], "segments": {}},
            {"nodes": {}, "segments": None},
            {"nodes": {}, "segments": {}, "extra": 0},
        ]:
            with self.subTest(identity=bad):
                d = model()
                d.plant["pipingIdentity"] = bad
                self.compare(d, valid=False)
        for group, key in [("nodes", "N.out"), ("segments", "S")]:
            for invalid in ["", "9", "-N", ".N", "한", "A:B", "N\n", "N" * 129]:
                with self.subTest(group=group, invalid=invalid):
                    d = model()
                    table = d.plant["pipingIdentity"][group]
                    table[invalid] = table.pop(key)
                    self.compare(d, valid=False)
            for bad in [None, [], {}, {"extra": True}]:
                with self.subTest(group=group, bad=bad):
                    d = model()
                    table = d.plant["pipingIdentity"][group]
                    table[key] = {**table[key], **bad} if bad else bad
                    self.compare(d, valid=False)
        d = model()
        segments = d.plant["pipingIdentity"]["segments"]
        segments["spare"] = segments.pop("S")
        self.compare(d, valid=False)

    def test_segment_boundary(self):
        d = model()
        segment = d.plant["pipingIdentity"]["segments"]["S"]
        segment.update(sourceNode="N.out", targetNode="spare")
        self.compare(d, MOVE)
        for name, value in [
            ("targetNode", "N-in"),
            ("sourceNode", "unknown"),
            ("targetNode", None),
        ]:
            bad = deepcopy(d.plant)
            bad["pipingIdentity"]["segments"]["S"][name] = value
            self.compare(Drawing(bad), valid=False)

    def test_source_count(self):
        for count in (2, 3, 2**31 - 1, 0, 1, 2**31, False, None, 2.0, "2"):
            with self.subTest(count=count):
                d = model()
                d.plant["pipingIdentity"]["segments"]["S"]["sourceCount"] = count
                self.compare(d, valid=type(count) is int and 2 <= count < 2**31)

    def test_socket_and_segment_integrity(self):
        for field, values in [
            ("object", ["", None, [], "tank", "absent", "Valve"]),
            ("port", ["", 1, {}, "left", "in ", "out"]),
            ("stream", ["", "mount", "Water", None, []]),
            (
                "lines",
                [
                    None,
                    [],
                    "feed",
                    [""],
                    [{}],
                    ["missing"],
                    ["feed", "feed"],
                    ["bind_outlet"],
                ],
            ),
        ]:
            for value in values:
                with self.subTest(field=field, value=value):
                    d = model()
                    identity = d.plant["pipingIdentity"]
                    row = (
                        identity["nodes"]["N-in"]
                        if field in ("object", "port")
                        else identity["segments"]["S"]
                    )
                    row[field] = value
                    self.compare(d, valid=False)
        for key in ("N.out", "N-in", "_1", "N4"):
            with self.subTest(missing=key):
                d = model()
                del d.plant["pipingIdentity"]["nodes"][key]
                self.compare(d, valid=False)
        d = model()
        segments = d.plant["pipingIdentity"]["segments"]
        segments["S2"] = {"stream": "water", "lines": ["tail"]}
        self.compare(d, valid=False)
        segments["S"]["lines"] = ["feed"]
        self.compare(d)

    def test_actuators_and_signals_are_not_pipe_connections(self):
        d = model()
        d.actuator("drive", "valve", "A-1", [0, -40])
        d.connect("wire", "stop", "valve", "control", "Signal", mode="signal")
        self.compare(d)
        identity = d.plant["pipingIdentity"]
        identity["segments"]["invalid"] = {"stream": "control", "lines": ["wire"]}
        self.compare(d, valid=False)
        del identity["segments"]["invalid"]
        identity["nodes"]["invalid"] = {
            "object": "drive",
            "port": d.plant["objects"]["drive"]["ports"][0],
        }
        self.compare(d, valid=False)
