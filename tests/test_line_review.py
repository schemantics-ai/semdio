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
