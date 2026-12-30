"""Document-wide tag changes must resolve against one original snapshot."""

import unittest

from semdio.native_xml import retag_many_xml, retag_xml
from test_interchange_xml import proteus
from test_native_xml import sample


def sheets():
    for version in (b"4.1", b"4.1.1"):
        yield proteus("""<Equipment ID="p" TagName="P10"/>
        <Equipment ID="q" TagName="P20"/>
        <Text String="P10"><TextStringFormatSpecification>
        <ObjectAttributesReference ItemID="p" DependantAttribute="TagName"/>
        </TextStringFormatSpecification></Text>
        <Text String="P20"><TextStringFormatSpecification>
        <ObjectAttributesReference ItemID="q" DependantAttribute="TagNameAssignmentClass"/>
        </TextStringFormatSpecification></Text><!-- P10 untouched -->""").replace(
            b"4.1.1", version
        )
    base = sample()
    extra = (
        base[base.index(b'<Object id="p"') : base.index(b"<!--")]
        .replace(b'id="p"', b'id="q"')
        .replace(b"#p", b"#q")
        .replace(b"10", b"20")
    )
    # Put both pieces of equipment in the same conceptual model.
    item, label = extra.split(b"</Components></Object></Components>", 1)
    yield base.replace(
        b"</Object></Components>", b"</Object>" + item + b"</Components>", 1
    ).replace(b"<!--", label + b"<!--")


class RetagMany(unittest.TestCase):
    def test_swap_and_reverse(self):
        swap = [("p", "P10", "P20"), ("q", "P20", "P10")]
        for raw in sheets():
            with self.assertRaisesRegex(ValueError, "Duplicate tag"):
                retag_xml(raw, *swap[0])
            out = retag_many_xml(raw, swap)
            self.assertEqual(retag_many_xml(raw, reversed(swap)), out)
            self.assertIn(b"<!-- P10 untouched -->", out)
            head, comment = raw.split(b"<!--")
            swapped = (
                head.replace(b"10", b"XX").replace(b"20", b"10").replace(b"XX", b"20")
            )
            self.assertEqual(out, swapped + b"<!--" + comment)
            self.assertEqual(retag_many_xml(out, [(k, b, a) for k, a, b in swap]), raw)

    def test_same_as_single_edits(self):
        edits = [("p", "P10", "P103"), ("q", "P20", "P5")]
        for raw in sheets():
            expected = retag_xml(retag_xml(raw, *edits[0]), *edits[1])
            self.assertEqual(retag_many_xml(raw, edits), expected)
            self.assertEqual(expected.count(b"P103"), 2)
            self.assertEqual(expected.count(b"P5"), 2)

    def test_reserve_tags_without_an_id_and_secondary_names(self):
        for raw in sheets():
            if raw.startswith(b"<PlantModel"):
                extra = [
                    b'<Equipment TagName="P30"/>',
                    (
                        b'<Equipment ID="s" TagName="P30"><GenericAttributes>'
                        b'<GenericAttribute Name="TagNameAssignmentClass" Value="P40"/>'
                        b"</GenericAttributes></Equipment>"
                    ),
                ]
            else:
                tag = b'<Data property="TagName"><String>P30</String></Data>'
                extra = [
                    b'<Object type="Plant/ProcessEquipment.Pump">' + tag + b"</Object>",
                    b'<Object id="s" type="Plant/ProcessEquipment.Pump">'
                    + tag.replace(b"P30", b"P40")
                    + tag
                    + b"</Object>",
                ]
            for unit in extra:
                page = raw.replace(b"<!--", unit + b"<!--")
                with (
                    self.subTest(unit=unit, version=page[:60]),
                    self.assertRaisesRegex(ValueError, "Duplicate tag"),
                ):
                    retag_many_xml(page, [("q", "P20", "P50"), ("p", "P10", "P30")])

    def test_unrelated_attribute_does_not_reserve_a_tag(self):
        page = proteus("""
        <Equipment ID="p" TagName="P10"/>
        <Equipment TagName="P20"><GenericAttributes>
          <GenericAttribute Name="Description" Value="P30"/>
        </GenericAttributes></Equipment>""")
        self.assertEqual(
            retag_xml(page, "p", "P10", "P30"), page.replace(b"P10", b"P30")
        )

    def test_reject_batch(self):
        first = ("p", "P10", "P111")
        for raw in sheets():
            for edits in [
                [],
                [first, first],
                [first, ("q", "P20", "P111")],
                [first, ("q", "stale", "P5")],
                [first, ("missing", "P20", "P5")],
                [first, ("q", "P20", "")],
                [first, ("q", "P20")],
                [first, "abc"],
                [first, ("", "P20", "P5")],
            ]:
                with self.subTest(edits=edits), self.assertRaises(ValueError):
                    retag_many_xml(raw, edits)
            self.assertEqual(retag_many_xml(raw, [first]), retag_xml(raw, *first))
