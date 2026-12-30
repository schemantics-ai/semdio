"""Side contacts must remain attached and distinct after saving or moving."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from semdio_easy import Sheet


class SheetContacts(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "model.json"
        self.s = Sheet()

    def reopen(self, change=None):
        data = json.loads(json.dumps(self.s.drawing.plant))
        if change:
            change(data)
        self.path.write_text(json.dumps(data))
        return Sheet.load(self.path)

    def test_center_aliases_share_the_actual_departure_direction(self):
        j = self.s.tee(at=(110, 90))
        a = self.s.add("boundary", at=(10, 90))
        b = self.s.add("boundary", at=(210, 90))
        self.s.pipe(a, j.left, id="supply")
        for endpoint in (j, j.left, j.right):
            with self.assertRaises(ValueError):
                self.s.pipe(endpoint, b, via=[[50, 90], [50, 20], [210, 20]])
        self.assertEqual(len(self.s.drawing.connections()), 1)
        self.s.pipe(j, b, id="out")
        self.assertEqual(self.reopen().drawing.route("out"), [[110, 90], [210, 90]])
        # Moving the eastern boundary past the tee would retrace the west leg.
        with self.assertRaisesRegex(ValueError, "Repeated tee leg"):
            b.move(dx=-150)
        self.assertEqual(self.s.drawing.position(b.id), [210, 90])

    def test_adjacent_segment_overrides_distant_destination(self):
        j = self.s.tee(at=(110, 90))
        a = self.s.add("boundary", at=(10, 90))
        b = self.s.add("boundary", at=(210, 90))
        self.s.pipe(a, j.top, id="supply", via=[[10, 20], [110, 20]])
        self.s.pipe(j.bottom, b, id="out", via=[[110, 150], [210, 150]])
        self.s.pipe(j, b, pending=True, id="candidate")
        self.assertEqual(len(self.reopen().pending), 1)
        for fields in (
            {"targetName": "left"},
            {"targetName": "north"},
            {"end": [0, -45]},
        ):
            with (
                self.subTest(fields=fields),
                self.assertRaisesRegex(ValueError, "tee|Expected"),
            ):
                self.reopen(
                    lambda p, fields=fields: p["lines"]["supply"]["route"].update(
                        fields
                    )
                )

    def test_nozzle_midpoints_and_valve_sides(self):
        t = self.s.tank("TK", at=(100, 100))
        v = self.s.valve("V", at=(220, 100))
        sensor = self.s.instrument("PI", at=(220, 40))
        self.s.pipe(t.right, v.left, id="f")
        self.s.signal(sensor, v, id="s")
        self.reopen()
        for change in (
            lambda p: p["objects"]["TK"]["drawing"].update(width=170),
            lambda p: p["lines"]["f"]["route"].update(end=[-70, 0]),
            lambda p: p["lines"]["f"]["route"].update(end=[0, 0]),
            lambda p: p["lines"]["s"]["route"].update(end=[2, 8]),
        ):
            with self.assertRaisesRegex(ValueError, "nozzle|valve"):
                self.reopen(change)
        t.move(dx=12)
        self.assertEqual(self.reopen().drawing.route("f")[0], [142, 100])

    def test_explicit_mount_direction_and_pipe_ports(self):
        t = self.s.tank("TK", at=(100, 100))
        v = self.s.valve("V", at=(220, 90))
        inlet = t.nozzle("I", id="i", offset=(30, -10), inlet=True)
        outlet = t.nozzle("O", id="o", offset=(30, 10))
        for a, b in ((inlet, v.left), (v.left, outlet)):
            with self.assertRaisesRegex(ValueError, "nozzle direction"):
                self.s.pipe(a, b, id="bad")
            self.assertNotIn("bad", self.s.drawing.plant["lines"])
        self.s.pipe(inlet, v.left, id="uncertain", pending=True)
        self.s.pipe(v.left, inlet, id="feed")
        self.s.pipe(outlet, v.right, id="return")
        self.s.signal(self.s.instrument("PI", at=(160, 20)), outlet)
        self.assertEqual(len(self.reopen().pending), 1)
        for change in (
            lambda p: p["lines"]["bind_i"].update(start="TK", end="i"),
            lambda p: p["lines"]["bind_o"].update(targetPort="out"),
            lambda p: p["lines"]["bind_i"].update(sourcePort="in"),
            lambda p: p["lines"]["feed"].update(targetPort="out"),
            lambda p: p["lines"]["return"].update(sourcePort="in"),
            lambda p: p["objects"]["o"]["drawing"].update(axis=0),
        ):
            with self.assertRaisesRegex(ValueError, "nozzle"):
                self.reopen(change)

    def test_generated_and_corner_contacts(self):
        t = self.s.tank("TK", at=(100, 100))
        t.nozzle("edge", offset=(30, -40))
        with self.assertRaisesRegex(ValueError, "dimensions"):
            self.reopen(lambda p: p["objects"]["TK"]["drawing"].pop("width"))
        v = self.s.valve("V", at=(220, 100))
        self.s.pipe(v.left, t.right, id="pipe")
        self.reopen()
        with self.assertRaisesRegex(ValueError, "nozzle direction"):
            self.reopen(
                lambda p: p["lines"]["bind_TK_right"].update(start="TK", end="TK_right")
            )

    def test_actuator_and_signal_follow_valve(self):
        v = self.s.valve("V", at=(220, 120))
        sensor = self.s.instrument("PI", at=(100, 90))
        a = v.actuator(
            "AY", id="operator", offset=(0, -30), size=(20, 10), label=[3, -12, 5, 90]
        )
        self.s.signal(sensor, a, id="cmd")
        self.assertEqual(self.s.drawing.route("cmd")[-1], [220, 90])
        resumed = self.reopen()
        resumed["V"].move(dx=12, dy=3)
        self.assertEqual([a.id for a in resumed["V"].actuators], ["operator"])
        self.assertEqual([edge["id"] for edge in resumed["V"].connections], ["cmd"])
        self.assertEqual(resumed["operator"].position, (232, 93))
        self.assertEqual(resumed.drawing.route("cmd")[-1], [232, 93])
        obj = resumed.scene()["objects"]["operator"]
        self.assertEqual(obj["owner"], "V")
        self.assertEqual(obj["annotations"][0]["position"], [235, 81])
        dxf = self.path.with_suffix(".dxf")
        resumed.export(dxf)
        m = ezdxf.readfile(dxf).modelspace()
        entities = {
            e.get_xdata("SEMDIO")[0].value: e for e in m if e.has_xdata("SEMDIO")
        }
        self.assertEqual(entities["operator"].get_xdata("SEMDIO")[3].value, "V")
        self.assertEqual(tuple(entities["cmd"].get_points("xy")[-1]), (232, -93))
        self.assertEqual(entities["cmd"].get_xdata("SEMDIO")[6].value, "signal")
        with self.assertRaises(ValueError):
            a.move(dx=5)
        for change in (
            lambda p: p["objects"]["operator"]["drawing"].update(owner="PI"),
            lambda p: p["sheets"]["D01"]["operator"].__setitem__(0, 223),
        ):
            with self.assertRaises(ValueError):
                self.reopen(change)

    def test_actuator_ownership_pending_and_custom_shape(self):
        tank = self.s.tank("T", at=(40, 80))
        valve = self.s.valve("V", at=(200, 120))
        pending = self.s.valve("P", at=(200, 180), pending=True)
        sensor = self.s.instrument("PI", at=(100, 90))
        self.s.symbol("motorBox", [["circle", [0, 0], 10]])
        for attempt in (
            lambda: tank.actuator(offset=(0, 30)),
            lambda: pending.actuator(offset=(0, -30)),
            lambda: valve.actuator(offset=(True, 0)),
            lambda: valve.actuator(offset=(0, -30), size=[0, 8]),
            lambda: valve.actuator(offset=(0, -30), shape="missing"),
        ):
            with self.assertRaises(ValueError):
                attempt()
        self.assertEqual(len(self.s.drawing.parts), 4)
        a = valve.actuator(id="a", offset=(0, -30), shape="motorBox")
        self.s.signal(sensor, a, id="candidate", pending=True)
        self.assertIsNone(a.tag)
        self.assertEqual(self.s.scene()["objects"]["a"]["origin"], "custom")
        self.assertEqual(self.reopen().pending[-1]["line"], "candidate")
        self.assertEqual(a.connections, [])
        with self.assertRaises(ValueError):
            self.s.pipe(valve.left, a)
        with self.assertRaisesRegex(ValueError, "Resolve valve"):
            self.reopen(lambda p: p["objects"]["V"]["drawing"].update(pending=True))

    def test_instrument_pipe_needs_explicit_contact(self):
        instrument = self.s.instrument("PI", at=(180, 40))
        v = self.s.valve("V", at=(180, 120))
        for end in (instrument, "PI"):
            with self.assertRaisesRegex(ValueError, "explicit .center"):
                self.s.pipe(v.top, end)
        self.s.pipe(v.top, instrument.center, id="sense")
        self.assertEqual(self.reopen().drawing.route("sense")[-1], [180, 40])
