"""Detect lost text and bindings even if all line numbers survived."""

import unittest

from semdio.line_review import review_line_numbers
from semdio.native_xml import retag_many_xml
from test_compound_line import example
from test_interchange_xml import data, dexpi
from test_returned_xml import piping

IDS = {"a": "v", "b": "w"}


def text(value, owner):
    return f"""<Object type="Core/Diagram.Text">{data("Text", value)}
    <Components property="Template"><Object type="Core/Diagram.TextTemplate">
    <Components property="Fragments"><Object type="Core/Diagram.AttributeRepresentation">
    {data("AttributeName", "LineNumber")}
    <References property="Object" objects="#{owner}"/>
    </Object></Components></Object></Components></Object>"""


def returned(a="33", b="22", copies=1):
    return dexpi(
        piping("PipingNetworkSystem", "LineNumber", a)
        + piping("PipingNetworkSystem", "LineNumber", b).replace('id="v"', 'id="w"')
        + text(f"D-{a}-PB000", "v") * copies
        + text(f"D-{b}-PB000", "w")
        + '<Object type="Core/Diagram.Text"/>'
    )


class LineReview(unittest.TestCase):
    def test_propose_and_restore_on_source(self):
        source = example()
        review = review_line_numbers(source, returned(), id_map=IDS)
        self.assertEqual(
            review,
            {
                "edits": [("a", "PB", "33")],
                "unchecked_systems": ["a", "b"],
                "interior_nodes_compared": False,
                "missing_text": {"D-33-PB000": 1, "D-PB-PB000": 1},
                "extra_text": {"P10": 1},
                "missing_line_bindings": [{"system": "a", "label": "D-33-PB000"}],
            },
        )
        self.assertEqual(retag_many_xml(source, review["edits"]), example("33"))

    def test_wrong_owner_or_ambiguous_reference_does_not_count(self):
        doc = returned(a="PB", copies=2)
        result = review_line_numbers(example(), doc, id_map=IDS)
        self.assertFalse(result["edits"])
        self.assertFalse(result["missing_line_bindings"])
        ref = b'<References property="Object" objects="#v"/>'
        for changed in (
            doc.replace(ref, ref + ref),
            doc.replace(ref, ref.replace(b"#v", b"#w")),
            doc.replace(b">LineNumber<", b">Description<", 2),
        ):
            report = review_line_numbers(example(), changed, id_map=IDS)
            self.assertEqual(len(report["missing_line_bindings"]), 2)
            self.assertEqual(report["missing_text"], result["missing_text"])

    def test_stale_text_after_external_edit_and_swaps(self):
        stale = returned(copies=2).replace(b"D-33-PB000", b"D-PB-PB000")
        report = review_line_numbers(example(), stale, id_map=IDS)
        self.assertEqual(report["missing_text"], {"D-33-PB000": 2})
        self.assertEqual(report["extra_text"]["D-PB-PB000"], 1)
        self.assertEqual(len(report["missing_line_bindings"]), 2)
        swapped = review_line_numbers(example(), returned("22", "PB", 2), id_map=IDS)
        self.assertEqual(
            retag_many_xml(example(), swapped["edits"]), example("22", "PB")
        )
        self.assertEqual(swapped["missing_line_bindings"], [])

    def test_invalid_maps_and_conflicts(self):
        for mapping in (None, {"a": []}, {}, {"a": "v", "b": "v"}):
            with self.assertRaises(ValueError):
                review_line_numbers(example(), returned(), id_map=mapping)
        for bad in [
            example(),
            returned(a="22"),
            returned(a=""),
            returned().replace(b'id="w"', b""),
            returned().replace(b'property="LineNumber"', b'property="Unrelated"'),
        ]:
            with self.assertRaises(ValueError):
                review_line_numbers(example(), bad, id_map=IDS)


def networks():
    source = example().replace(
        b"</PipingNetworkSystem>",
        b"""<PipingNetworkSegment ID="run">
        <Connection FromID="valve" FromNode="1"/>
        <PipingComponent ID="valve" ComponentClass="OperatedValve"><ConnectionPoints>
        <Node/><Node ID="in" Type="process"/><Node ID="out" Type="process"/>
        </ConnectionPoints></PipingComponent>
        <CenterLine/></PipingNetworkSegment></PipingNetworkSystem>""",
        1,
    )
    converted = returned().replace(
        b'<Object id="v" type="Plant/Piping.PipingNetworkSystem">',
        b"""<Object id="v" type="Plant/Piping.PipingNetworkSystem">
        <Components property="Segments"><Object id="run" type="Plant/Piping.PipingNetworkSegment">
        <References property="SourceItem" objects="#valve"/>
        <References property="SourceNode" objects="#in"/>
        <Components property="Connections"><Object id="edge" type="Plant/Piping.Pipe">
        <References property="SourceItem" objects="#valve"/>
        <References property="SourceNode" objects="#out"/>
        </Object></Components>
        <Components property="Items"><Object id="valve" type="Plant/Piping.OperatedValve">
        <Components property="Nodes"><Object type="Plant/Piping.PipingNode" id="in"/>
        <Object type="Plant/Piping.PipingNode" id="out"/></Components></Object></Components>
        </Object></Components>""",
    )
    return source, converted


class BoundaryCheck(unittest.TestCase):
    def test_open_run_and_reviewed_aliases(self):
        raw, doc = networks()
        expected = review_line_numbers(raw, doc, id_map=IDS)
        self.assertEqual(expected["unchecked_systems"], ["b"])
        self.assertEqual(expected["edits"], [("a", "PB", "33")])
        aliases = {"run": "R", "valve": "V", "in": "N"}
        for key, new in aliases.items():
            for prefix in ('id="', 'objects="#'):
                doc = doc.replace(
                    (prefix + key + '"').encode(), (prefix + new + '"').encode()
                )
        self.assertEqual(
            review_line_numbers(raw, doc, id_map=IDS, boundary_ids=aliases), expected
        )

    def test_reject_misassigned_return(self):
        raw, doc = networks()
        for old, new in [
            (b'#in"', b'#out"'),
            (b'#in"', b'#absent"'),
            (b"SourceItem", b"TargetItem"),
            (b'property="SourceNode"', b'property="Unused"'),
            (b'id="run"', b'id="another"'),
            (b'property="Segments"', b'property="Other"'),
            (b"Plant/Piping.PipingNetworkSegment", b"Plant/Piping.Pipe"),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                review_line_numbers(raw, doc.replace(old, new), id_map=IDS)
        with self.assertRaisesRegex(ValueError, "membership"):
            review_line_numbers(raw, doc, id_map={"a": "w", "b": "v"})
        for aliases in ({"run": "v"}, {"in": "valve"}, {"in": 1}, ["in"]):
            with self.assertRaises(ValueError):
                review_line_numbers(raw, doc, id_map=IDS, boundary_ids=aliases)

    def test_reject_invalid_source_even_on_noop(self):
        raw, doc = networks()
        doc = doc.replace(b">33<", b">PB<")
        for old, new in [
            (b'FromNode="1"', b""),
            (b'FromNode="1"', b'FromNode="0"'),
            (b'FromNode="1"', b'FromNode="3"'),
            (b'FromID="valve"', b'FromID="missing"'),
            (b'ID="in"', b""),
            (b'Type="process"', b'Type="signal"'),
            (b"<Connection ", b"<Connection/><Connection "),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                review_line_numbers(raw.replace(old, new), doc, id_map=IDS)


class InteriorCheck(unittest.TestCase):
    def test_baseline_tracks_port_not_generated_edge_id(self):
        source, doc = networks()
        baseline = doc.replace(b">33<", b">PB<").replace(
            b'id="edge"', b'id="generated"'
        )
        self.assertTrue(
            review_line_numbers(source, doc, id_map=IDS, baseline=baseline)[
                "interior_nodes_compared"
            ]
        )
        rerouted = doc.replace(b'objects="#out"', b'objects="#in"')
        self.assertFalse(
            review_line_numbers(source, rerouted, id_map=IDS)["interior_nodes_compared"]
        )
        with self.assertRaisesRegex(ValueError, "Interior node"):
            review_line_numbers(source, rerouted, id_map=IDS, baseline=baseline)
        for invalid in (source, doc, baseline.replace(b'id="w"', b'id="wrong"')):
            with self.assertRaises(ValueError):
                review_line_numbers(source, doc, id_map=IDS, baseline=invalid)

    def test_changed_path_or_component_rejected(self):
        source, doc = networks()
        for old, new in [
            (b"Plant/Piping.OperatedValve", b"Plant/Piping.BallValve"),
            (b'property="Connections"', b'property="Removed"'),
            (
                b'type="Plant/Piping.Pipe"',
                b'type="Plant/Piping.DirectPipingConnection"',
            ),
            (b'<References property="SourceNode" objects="#out"/>', b""),
            (b'objects="#out"', b'objects="external"'),
            (
                b'property="Connections">',
                b'property="Connections"><Object type="Plant/Piping.Pipe"><References property="SourceItem" objects="#valve"/><References property="SourceNode" objects="#out"/></Object>',
            ),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                review_line_numbers(source, doc.replace(old, new), id_map=IDS)
        with self.assertRaisesRegex(ValueError, "consecutive"):
            review_line_numbers(
                source.replace(b"<CenterLine/>", b"<CenterLine/><CenterLine/>"),
                doc,
                id_map=IDS,
            )
        direct = doc.replace(
            b'type="Plant/Piping.Pipe"', b'type="Plant/Piping.DirectPipingConnection"'
        )
        self.assertTrue(
            review_line_numbers(
                source.replace(b"<CenterLine/>", b""), direct, id_map=IDS
            )["edits"]
        )

    def test_component_can_be_the_declared_end(self):
        raw, doc = networks()
        raw = raw.replace(b'FromID="valve" FromNode="1"', b'ToID="valve" ToNode="1"')
        raw = raw.replace(b"<CenterLine/>", b"").replace(
            b"<PipingComponent ", b"<CenterLine/><PipingComponent "
        )
        doc = doc.replace(b'property="Source', b'property="Target')
        self.assertEqual(
            review_line_numbers(raw, doc, id_map=IDS)["edits"], [("a", "PB", "33")]
        )
        with self.assertRaisesRegex(ValueError, "Segment outside"):
            review_line_numbers(
                raw.replace(
                    b"<PipingNetworkSegment ", b"<Wrapper><PipingNetworkSegment "
                ).replace(
                    b"</PipingNetworkSegment>", b"</PipingNetworkSegment></Wrapper>"
                ),
                doc,
                id_map=IDS,
            )
        with self.assertRaisesRegex(ValueError, "Expected Proteus"):
            review_line_numbers(doc, doc, id_map=IDS)
        with self.assertRaisesRegex(ValueError, "Baseline systems"):
            review_line_numbers(
                raw,
                doc,
                id_map=IDS,
                baseline=doc.replace(b'id="w"', b'id="wrong"').replace(
                    b'#w"', b'#wrong"'
                ),
            )
