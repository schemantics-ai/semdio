"""Independent synthetic checks for the optional Semdio DXF exporter."""

import tempfile
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path

import ezdxf
from label_links import bind_labels
from semdio import Drawing
from semdio_render import Shape, export


def bleed():
    d = Drawing.create("Bleed")
    d.add("drum", "D-9", "tank", 80, 100, "equipment", width=52, height=84)
    d.nozzle("outlet", "drum", "N5", [26, 0])
    d.add("iso", "V-4", "ball_valve", 195, 130, "valve")
    d.connect("tube", "outlet", "iso", "g", "Bleed")
    d.add(
        "pi",
        "PI441",
        "pressure_indicator",
        195,
        70,
        "instrument",
        width=26,
        height=26,
        shape="square_circle",
        displayFields=["PI", "441"],
    )
    d.validate()
    return d


def meta(entity):
    return [tag.value for tag in entity.get_xdata("SEMDIO")]


def reopen(doc):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "bleed.dxf"
        doc.saveas(path)
        return ezdxf.readfile(path)


class LenientAdapter(Drawing):
    def validate(self):
        pass


class Export(unittest.TestCase):
    def test_reopen_after_move_replacement_and_rename(self):
        original = bleed()
        updated, _ = original.edit("move", "drum", [90, 110])
        updated, _ = updated.edit("replace", "iso", "gate_valve")
        updated, _ = updated.edit("rename", "iso", "V-7")
        for source in (original.plant, updated):
            drawing = source if isinstance(source, Drawing) else Drawing(source)
            before = deepcopy(drawing.plant)
            doc = reopen(export(source))
            self.assertEqual(drawing.plant, before)
            self.assertFalse(doc.audit().errors)
            inserts = doc.modelspace().query("INSERT")
            refs = {meta(e)[0]: e for e in inserts if e.has_xdata("SEMDIO")}
            self.assertEqual(len(refs), len(inserts))
            self.assertEqual(refs.keys(), drawing.parts.keys())
            for key, ref in refs.items():
                obj = before["objects"][key]
                part = obj["drawing"]
                x, y = drawing.position(key)
                self.assertEqual(tuple(ref.dxf.insert)[:2], (x, -y))
                self.assertEqual(ref.get_attrib_text("TAG"), part["tag"])
                self.assertEqual(
                    meta(ref),
                    [
                        key,
                        obj["kind"],
                        part.get("shape", obj["kind"]),
                        part.get("owner", ""),
                        *obj["ports"],
                    ],
                )
            (line,) = [
                e for e in doc.modelspace().query("LWPOLYLINE") if e.has_xdata("SEMDIO")
            ]
            self.assertFalse(line.closed)
            self.assertEqual(
                meta(line), ["tube", "g", "outlet", "out", "iso", "in", "pipe"]
            )
            self.assertEqual(
                list(map(tuple, line.get_points("xy"))),
                [(x, -y) for x, y in drawing.route("tube")],
            )

    def test_custom_shape_uses_local_coordinates_without_changing_kind(self):
        d = bleed()
        d.parts["iso"]["shape"] = "crescent"
        shape = Shape().arc((2, -1), 7, 30, 150).line((-3, 0), (3, 0))
        doc = reopen(export(d, shapes={"crescent": shape}))
        (ref,) = [r for r in doc.modelspace().query("INSERT") if meta(r)[0] == "iso"]
        self.assertEqual(meta(ref)[1:3], ["ball_valve", "crescent"])
        (arc,) = doc.blocks[ref.dxf.name].query("ARC")
        self.assertEqual(tuple(arc.dxf.center)[:2], (2, -1))
        self.assertEqual(
            (arc.dxf.radius, arc.dxf.start_angle, arc.dxf.end_angle), (7, 30, 150)
        )

    def test_tag_visibility_is_separate_from_identity(self):
        d = bleed()
        d.parts["iso"]["showTag"] = True
        doc = reopen(export(d))
        refs = {meta(r)[0]: r for r in doc.modelspace().query("INSERT")}
        self.assertFalse(refs["iso"].get_attrib("TAG").is_invisible)
        self.assertTrue(refs["drum"].get_attrib("TAG").is_invisible)
        self.assertEqual(refs["drum"].get_attrib_text("TAG"), "D-9")

    def test_symbol_dimensions_follow_each_instance(self):
        d = Drawing.create("Pressure")
        for i, diameter in enumerate((12, 18, 12)):
            d.add(
                f"pi{i}",
                f"PI{i}",
                "pressure_indicator",
                30 * (i + 1),
                50,
                "instrument",
                shape="circle",
                width=diameter,
                height=diameter,
            )
        doc = reopen(export(d))
        radii, blocks = {}, {}
        for ref in doc.modelspace().query("INSERT"):
            (circle,) = [e for e in ref.virtual_entities() if e.dxftype() == "CIRCLE"]
            radii[meta(ref)[0]] = circle.dxf.radius
            blocks[meta(ref)[0]] = ref.dxf.name
        self.assertEqual(radii, {"pi0": 6, "pi1": 9, "pi2": 6})
        self.assertEqual(blocks["pi0"], blocks["pi2"])

    def test_outline_geometry_tracks_move_after_reopen(self):
        def strokes(d):
            refs = reopen(export(d)).modelspace().query("INSERT")
            (drum,) = [r for r in refs if meta(r)[0] == "drum"]
            return [
                list(map(tuple, e.get_points("xy"))) for e in drum.virtual_entities()
            ]

        for outline, origin, starts in (
            ([[54, 58], [106, 58], [106, 142], [54, 142]], None, [(54, -58)]),
            ([[3, 4], [14, 3], [2, 11]], [7, 6], [(76, -98)]),
            ("M-3 0a3 3 0 0 1 6 0Z M0 0Q1 3 2 0", None, [(77, -100), (80, -100)]),
        ):
            with self.subTest(outline=outline):
                d = bleed()
                d.parts["drum"]["outline"] = outline
                if origin:
                    d.parts["drum"]["outlineOrigin"] = origin
                initial = strokes(d)
                self.assertEqual([points[0] for points in initial], starts)
                self.assertEqual(initial[0][0], initial[0][-1])
                if isinstance(outline, str):
                    self.assertGreater(len(initial[0]), 3)
                    self.assertGreater(len(initial[1]), 2)
                    self.assertEqual(initial[1][-1], (82, -100))
                moved, _ = d.edit("move", "drum", [90, 110])
                shifted = strokes(moved)
                self.assertEqual(list(map(len, initial)), list(map(len, shifted)))
                for old, new in zip(initial, shifted):
                    for (x, y), (u, v) in zip(old, new):
                        self.assertAlmostEqual(u, x + 10)
                        self.assertAlmostEqual(v, y - 10)

    def test_annotation_matching_is_local_and_keeps_machine_tag(self):
        d = bleed()
        near = [[195, 66, 4, "PI", 0], [195, 74, 4, "441", 0]]
        far = [[480, 26, 4, "PI", 0], [480, 34, 4, "441", 0]]
        for labels in (far, near + far):
            with self.subTest(labels=labels):
                extras = {"texts": labels, "arrows": [[154, 100, 0]]}
                snapshot = deepcopy((d.plant, extras))
                doc = reopen(export(d.plant, extras))
                self.assertEqual(snapshot, (d.plant, extras))
                space = doc.modelspace()
                (ref,) = [
                    r
                    for r in space.query("INSERT")
                    if r.has_xdata("SEMDIO") and meta(r)[0] == "pi"
                ]
                self.assertTrue(ref.get_attrib("TAG").is_invisible)
                self.assertEqual(ref.get_attrib_text("TAG"), "PI441")
                texts = Counter(t.dxf.text for t in space.query("TEXT"))
                self.assertEqual((texts["PI"], texts["441"], texts["PI441"]), (2, 2, 0))

    def test_bound_fields_follow_edits_without_stale_sheet_text(self):
        d = bleed()
        far = [480, 34, 4, "441", 0]
        extras = {
            "texts": [[195, 66, 4, "PI", 0], [195, 74, 3, "441", 20], far],
            "arrows": [[116, 90, 15]],
        }
        initial = deepcopy(extras)
        update = bind_labels(d.plant, extras)
        moved, _ = d.edit("move", "pi", [295, 80])
        renamed, _ = moved.edit("rename", "pi", "PT442")
        labels = update(renamed)
        self.assertEqual(
            labels["texts"], [[295, 76, 4, "PT", 0], [295, 84, 3, "442", 20], far]
        )
        doc = reopen(export(renamed, labels))
        self.assertCountEqual(
            [text.dxf.text for text in doc.modelspace().query("TEXT")],
            ["PT", "442", "441"],
        )
        compact, _ = renamed.edit("rename", "pi", "LEVEL")
        self.assertEqual(
            update(compact.plant)["texts"], [[295, 76, 4, "LEVEL", 0], far]
        )
        labels["arrows"].clear()
        self.assertEqual(extras, initial)
        self.assertEqual(update(d), initial)

    def test_ambiguous_annotations_stay_on_sheet(self):
        d = bleed()
        d.add(
            "pi2",
            "PI442",
            "pressure_indicator",
            225,
            70,
            "instrument",
            width=26,
            height=26,
            displayFields=["PI", "442"],
        )
        extras = {"texts": [[210, 70, 3, "PI", 0], [225, 75, 3, "442", 0]]}
        update = bind_labels(d, extras)
        moved, _ = d.edit("move", "pi2", [305, 70])
        self.assertEqual(
            update(moved)["texts"], [[210, 70, 3, "PI", 0], [305, 75, 3, "442", 0]]
        )

    def test_invalid_source_rejected_even_with_lenient_adapter(self):
        for issue in ("owner", "port", "offset", "tag"):
            d = bleed()
            if issue == "owner":
                d.parts["outlet"]["owner"] = "missing"
            elif issue == "port":
                d.plant["lines"]["tube"]["targetPort"] = "missing"
            elif issue == "offset":
                d.plant["sheets"]["D01"]["outlet"][0] += 10
            else:
                d.plant["objects"]["iso"]["tag"] = "CONFLICT"
            for source in (d.plant, LenientAdapter(d.plant)):
                with (
                    self.subTest(issue=issue, source=type(source).__name__),
                    self.assertRaises(ValueError),
                ):
                    export(source)


class Appearance(unittest.TestCase):
    def test_restylings_clear_original_outline_without_changing_process(self):
        from semdio_render import restyle

        source = bleed()
        source.parts["iso"]["outline"] = "M -10 0 H 10"
        result = restyle(source, "iso", "ball_valve")
        self.assertEqual(list(result.connections()), list(source.connections()))
        self.assertIn("outline", source.parts["iso"])
        self.assertNotIn("outline", result.parts["iso"])
        doc = reopen(export(result))
        valve = next(e for e in doc.modelspace().query("INSERT") if meta(e)[0] == "iso")
        self.assertEqual(meta(valve)[1:3], ["ball_valve", "ball_valve"])
        self.assertTrue(any(e.dxftype() == "CIRCLE" for e in valve.virtual_entities()))

    def test_rejects_bad_sheet_annotations(self):
        for extras in (
            {"texts": [[0, 0, 0, "test", 0]]},
            {"arrows": [[3, float("inf"), 0]]},
            {"textWidth": -1},
        ):
            with self.subTest(extras=extras), self.assertRaises(ValueError):
                export(bleed(), extras)


class PersistentLayout(unittest.TestCase):
    def test_move_rename_and_reopen_without_inference(self):
        import json

        from label_links import embed_labels

        source = bleed()
        extras = {
            "texts": [
                [195, 66, 4, "PI", 0],
                [195, 74, 3, "441", 30],
                [550, 70, 2, "441", 0],
            ]
        }
        before = deepcopy(extras)
        linked, remaining = embed_labels(source, extras)
        self.assertEqual(extras, before)
        self.assertNotIn("fieldLayout", source.parts["pi"])
        self.assertEqual(remaining["texts"], before["texts"][2:])
        self.assertEqual(embed_labels(linked, remaining)[0].plant, linked.plant)
        revised = Drawing.from_json(json.dumps(linked.plant))
        revised, _ = revised.edit("rename", "pi", "PT442")
        revised, _ = revised.edit("move", "pi", [295, 70])
        doc = reopen(export(Drawing.from_json(json.dumps(revised.plant)), remaining))
        texts = {e.dxf.text: e.dxf for e in doc.modelspace().query("TEXT")}
        self.assertEqual(set(texts), {"PT", "442", "441"})
        self.assertEqual(tuple(texts["442"].align_point), (295, -74, 0))
        self.assertEqual(tuple(texts["441"].align_point), (550, -70, 0))
        self.assertEqual(texts["442"].height, 3)
        self.assertEqual(texts["442"].rotation, -30)

    def test_explicit_label_ownership(self):
        from label_links import embed_labels

        source = bleed()
        extras = {"texts": [[195, 74, 3, "441", 0], [550, 70, 2, "441", 0]]}
        linked, rest = embed_labels(source, extras, assignments={1: ("pi", 1)})
        self.assertEqual(rest["texts"], extras["texts"][:1])
        self.assertEqual(linked.parts["pi"]["fieldLayout"], [None, [355, 0, 2, 0]])
        for bad in (
            {0: ("pi", 0)},
            {0: ("pi", -1)},
            {-1: ("pi", 1)},
            {1: ("missing", 1)},
            {0: ("pi", 1), 1: ("pi", 1)},
        ):
            with self.assertRaises(ValueError):
                embed_labels(source, extras, assignments=bad)
        with self.assertRaises(ValueError):
            embed_labels(linked, rest, assignments={0: ("pi", 1)})
        self.assertNotIn("fieldLayout", source.parts["pi"])

    def test_require_artwork_distinguishes_fallback(self):
        from semdio_render import symbol_sources

        d = Drawing.create("Detail")
        d.add("filter", "F1", "filter", 144, 240, "fitting", shape="mesh")
        d.add("tank", "T1", "tank", 400, 110, "equipment", outline="M-4 -5 H4 V5 H-4 Z")
        self.assertEqual(symbol_sources(d), {"filter": "schematic", "tank": "outline"})
        with self.assertRaisesRegex(ValueError, "Missing explicit artwork for filter"):
            export(d, require_artwork=True)
        shapes = {"mesh": Shape().circle((0, 0), 7)}
        self.assertEqual(symbol_sources(d, shapes=shapes)["filter"], "custom")
        doc = reopen(export(d, shapes=shapes, require_artwork=True))
        self.assertEqual(len(doc.modelspace().query("INSERT")), 2)
