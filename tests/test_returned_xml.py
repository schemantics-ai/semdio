"""Bound tag fields and empty fragment placeholders after a reader conversion."""

import unittest

from semdio.native_xml import retag_many_xml, retag_xml
from test_interchange_xml import data, dexpi, group

EMPTY = """<Components property="Template"><Object type="Core/Diagram.TextTemplate">
<Components property="Fragments"><Object id="frag" type="Core/Diagram.TextTemplateFragment"/>
</Components></Object></Components>"""


def label(kind, owner, *values):
    return group(
        owner, '</Object><Object type="Core/Diagram.Text">'.join(values)
    ).replace("EquipmentTagNameLabel", kind)


def piping(kind, field, tag):
    return f'<Object id="v" type="Plant/Piping.{kind}">{data(field, tag)}</Object>'


class ReturnedXML(unittest.TestCase):
    def test_tag_and_bar_with_empty_fragments(self):
        tag = label("EquipmentTagNameLabel", "#p", EMPTY + data("Text", "P10"))
        bar = label(
            "EquipmentBarLabel",
            "#p",
            data("Text", "Ident"),
            EMPTY.replace('id="frag"', 'id="other"') + data("Text", "P10"),
            data("Text", "10 bar"),
        )
        note = label("Note", "#p", data("Text", "P10"))
        raw = dexpi(tag + bar + note)
        out = retag_xml(raw, "p", "P10", "P11")
        self.assertEqual(out.count(b">P11<"), 4)
        self.assertIn(b"10 bar", out)
        self.assertIn(note.encode(), out)
        self.assertEqual(retag_xml(out, "p", "P11", "P10"), raw)

    def test_mixed_equipment_valve_and_system(self):
        valve = piping("OperatedValve", "PipingComponentName", "V1") + label(
            "ValveLabel", "#v", EMPTY + data("Text", "V1"), data("Text", "80")
        )
        line = piping("PipingNetworkSystem", "LineNumber", "N3").replace(
            'id="v"', 'id="s"'
        )
        raw = dexpi(valve + line)
        edits = [("v", "V1", "V2"), ("s", "N3", "N4"), ("p", "P10", "P30")]
        out = retag_many_xml(raw, edits)
        self.assertEqual(out.count(b">V2<"), 2)
        self.assertIn(b">N4<", out)
        self.assertEqual(retag_many_xml(out, [(k, b, a) for k, a, b in edits]), raw)

    def test_mixed_owner_order_cannot_hide_a_bound_label(self):
        valve = piping("OperatedValve", "PipingComponentName", "V1")
        edits = [("p", "P10", "P20"), ("v", "V1", "V2")]
        for name, tag in [("ValveLabel", "V1"), ("EquipmentTagNameLabel", "P10")]:
            for owner in ("#p #v", "#v #p"):
                body = label(name, owner, data("Text", tag))
                split = body.replace(
                    owner,
                    '" /><References property="Represents" objects="'.join(
                        owner.split()
                    ),
                )
                for group_xml in (body, split):
                    raw = dexpi(valve + group_xml)
                    for batch in (edits, edits[::-1]):
                        with (
                            self.subTest(name=name, owner=owner, batch=batch),
                            self.assertRaisesRegex(ValueError, "Ambiguous label owner"),
                        ):
                            retag_many_xml(raw, batch)

    def test_uncertain_labels(self):
        for kind, fields in [
            ("EquipmentTagNameLabel", [data("Text", "P10")] * 2),
            ("EquipmentBarLabel", [data("Text", "P10"), data("Text", "P30")]),
            ("EquipmentTagNameLabel", [EMPTY + data("Text", "STALE")]),
            ("EquipmentBarLabel", [data("Text", "P10")] * 2),
            ("EquipmentBarLabel", [data("Text", "P10 / P11")]),
            (
                "EquipmentTagNameLabel",
                [EMPTY.replace("/>", "><Data/></Object>") + data("Text", "P10")],
            ),
        ]:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                retag_xml(dexpi(label(kind, "#p", *fields)), "p", "P10", "P30")

    def test_mixed_piping_label_rejected(self):
        for kind, field, name in [
            ("OperatedValve", "PipingComponentName", "ValveLabel"),
            ("PipingNetworkSystem", "LineNumber", "PipingNetworkSystemLabel"),
        ]:
            obj = piping(kind, field, "N3")
            with self.assertRaises(ValueError):
                retag_xml(
                    dexpi(obj + label(name, "#v", data("Text", "DN80 N3"))),
                    "v",
                    "N3",
                    "N4",
                )
