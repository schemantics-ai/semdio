"""A displayed pipe number must agree with its complete bound label."""

import unittest

from semdio.native_xml import retag_many_xml, retag_xml
from test_interchange_xml import proteus


def line(key, number):
    return f"""<PipingNetworkSystem ID="{key}">
    <GenericAttributes>
    <GenericAttribute Name="LineNumberAssignmentClass" Value="{number}"/>
    <GenericAttribute Name="FluidCodeAssignmentClass" Value="PB"/>
    <GenericAttribute Name="InsulationThickness" Units="Millimetre" Value="0.0"/>
    </GenericAttributes></PipingNetworkSystem>"""


def label(key, number):
    return f"""<Text String="D-{number}-PB000">
    <TextStringFormatSpecification>
    <ObjectAttributesReference ItemID="area" DependantAttribute="AreaIdentificationCodeAssignmentClass" DependantAttributeContents="Value"/>
    <ObjectAttributesReference DependantAttribute="-"/>
    <ObjectAttributesReference ItemID="{key}" DependantAttribute="LineNumber" DependantAttributeContents="Value"/>
    <ObjectAttributesReference DependantAttribute="-"/>
    <ObjectAttributesReference ItemID="{key}" DependantAttribute="FluidCode" DependantAttributeContents="Value"/>
    <ObjectAttributesReference ItemID="{key}" DependantAttribute="InsulationThickness" DependantAttributeContents="Value"/>
    </TextStringFormatSpecification></Text>"""


def example(a="PB", b="22"):
    return proteus(
        """<PlantStructureItem ID="area" ComponentClass="AreaIsa95"><GenericAttributes>
    <GenericAttribute Name="PlantAreaIdentificationCodeAssignmentClass" Value="D"/>
    </GenericAttributes></PlantStructureItem>"""
        + line("a", a)
        + line("b", b)
        + label("a", a) * 2
        + label("b", b)
        + '<Text String="D-PB-PB000"/>'
    )


class CompoundLine(unittest.TestCase):
    def test_swap_duplicate_displays_and_preserve_same_literal(self):
        raw = example()
        swaps = [("a", "PB", "22"), ("b", "22", "PB")]
        for version in (b"4.1", b"4.1.1"):
            page = raw.replace(b"4.1.1", version)
            out = retag_many_xml(page, swaps)
            self.assertEqual(out, example("22", "PB").replace(b"4.1.1", version))
            self.assertEqual(out, retag_many_xml(page, reversed(swaps)))
            self.assertEqual(
                retag_many_xml(out, [(k, y, x) for k, x, y in swaps]), page
            )
        self.assertEqual(retag_xml(raw, "a", "PB", "P&1"), example("P&amp;1"))

    def test_literal_separators_survive_xml_attribute_normalization(self):
        for char in (b"&#13;", b"&#10;", b"&#9;"):
            raw = (
                example()
                .replace(
                    b'DependantAttribute="-"', b'DependantAttribute="' + char + b'"'
                )
                .replace(b"D-22-PB000", char.join((b"D", b"22", b"PB000")))
            )
            out = retag_xml(raw, "b", "22", "33")
            self.assertIn(char.join((b"D", b"33", b"PB000")), out)
            self.assertEqual(retag_xml(out, "b", "33", "22"), raw)

    def test_segment_fields_belong_to_the_edited_system(self):
        segment = b"""<PipingNetworkSegment ID="s"><GenericAttributes>
        <GenericAttribute Name="FluidCode" Value="PB"/>
        </GenericAttributes></PipingNetworkSegment>"""
        raw = (
            example()
            .replace(b"</PipingNetworkSystem>", segment + b"</PipingNetworkSystem>", 1)
            .replace(
                b'ItemID="a" DependantAttribute="FluidCode"',
                b'ItemID="s" DependantAttribute="FluidCode"',
            )
        )
        self.assertEqual(retag_xml(raw, "a", "PB", "33").count(b"D-33-PB000"), 2)

    def test_reject_unverifiable_final_label(self):
        raw = example()
        for old, new in [
            (b"D-22-PB000", b"D-22-PB000X"),
            (b'ComponentClass="AreaIsa95"', b'ComponentClass="Wrong"'),
            (
                b'ItemID="b" DependantAttribute="FluidCode"',
                b'ItemID="a" DependantAttribute="FluidCode"',
            ),
            (
                b'ItemID="b" DependantAttribute="FluidCode"',
                b'ItemID="b" DependantAttribute="FluidCode" Format="weird"',
            ),
            (b"D-22-PB000", b"D-22-XX000"),
            (
                b'ItemID="b" DependantAttribute="FluidCode"',
                b'ItemID="missing" DependantAttribute="FluidCode"',
            ),
            (
                b'ItemID="b" DependantAttribute="FluidCode"',
                b'ItemID="b" DependantAttribute="LineNumber"',
            ),
            (
                b'ItemID="b" DependantAttribute="FluidCode"',
                b'ItemID="b" DependantAttribute="Unknown"',
            ),
            (
                b'ItemID="b" DependantAttribute="FluidCode" DependantAttributeContents="Value"',
                b'ItemID="b" DependantAttribute="FluidCode" DependantAttributeContents="Units"',
            ),
            (
                b'DependantAttribute="-"',
                b'DependantAttribute="-" DependantAttributeContents="Value"',
            ),
            (b'Units="Millimetre"', b'Units="Inch"'),
            (b'Value="0.0"', b'Value="1.0"'),
            (
                b"<TextStringFormatSpecification>",
                b"<TextStringFormatSpecification><Unknown/>",
            ),
            (b'Name="PlantAreaIdentificationCodeAssignmentClass"', b'Name="Unknown"'),
            (
                b"</GenericAttributes></PlantStructureItem>",
                b'<GenericAttribute Name="AreaIdentificationCode" Value="X"/></GenericAttributes></PlantStructureItem>',
            ),
        ]:
            self.assertIn(old, raw)
            with self.subTest(new=new), self.assertRaises(ValueError):
                retag_many_xml(
                    raw.replace(old, new), [("a", "PB", "23"), ("b", "22", "24")]
                )
