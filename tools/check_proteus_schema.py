"""Strict Proteus 4.1 probe with an optional separate upstream schema audit."""

import argparse
import hashlib
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

import xmlschema
from check_reader import EQUIPMENT, INLINE, fixture, identities, read
from lxml import etree
from semdio.exchange import export_drawing
from semdio.native_xml import inspect_xml, retag_xml
from semdio.proteus import project

# Original bytes from ProteusXML/proteusxml at d00e5b55f6720aa7b47501c61fd62675c4538a8d.
PINS = {
    "4.0.1": "32eb7299bbb2af233b3a4f4b8b8e19f32ab148c3421d99c9c211c3ffaee69ef3",
    "4.1": "f14652c0f3ff79eea6bb1c92f276c79f41ebad2945324f70b348c377c00385ff",
    "4.1.1": "09864b15ef81dca3334bcdda78088602bf22d9d5c0bb1d2d54b058241b39eecb",
    "4.2": "5aa98d078d1768a9f89756c5ac5673d6a85224bb45d0ec74a49060f0098ade33",
}


def source(folder, version):
    raw = (folder / f"{version}.xsd").read_bytes()
    if hashlib.sha256(raw).hexdigest() != PINS[version]:
        raise ValueError(f"Unexpected upstream bytes for Proteus {version}")
    return raw


def compile_xsd(raw):
    parser = etree.XMLParser(no_network=True, resolve_entities=False)
    return etree.XMLSchema(etree.fromstring(raw, parser))


def audit(folder, legacy):
    """Report schema compilation separately from document validation."""
    for version in ("4.0.1", "4.1.1", "4.2"):
        raw = source(folder, version)
        for name, compile_schema in (
            ("libxml2", compile_xsd),
            ("xmlschema", lambda data: xmlschema.XMLSchema10(data, allow="none")),
        ):
            try:
                validator = compile_schema(raw)
            except (etree.XMLSchemaParseError, xmlschema.XMLSchemaException) as exc:
                print(
                    version, name, "schema failed to compile", str(exc).splitlines()[0]
                )
                continue
            print(version, name, "compiled")
            if version == "4.0.1":
                if (
                    validator.validate(etree.fromstring(legacy))
                    if name == "libxml2"
                    else validator.is_valid(legacy)
                ):
                    raise ValueError("Wrong schema version accepted")
                print("4.1.1 file rejected by 4.0.1 as expected")


def check(folder, work):
    raw = source(folder, "4.1")
    first = compile_xsd(raw)
    second = xmlschema.XMLSchema10(raw, allow="none")
    sample = fixture()
    legacy = project(sample.records())
    if (
        etree.fromstring(legacy).find("PlantInformation").get("SchemaVersion")
        != "4.1.1"
    ):
        raise ValueError("Unexpected default profile")
    for equipment, inline in product(EQUIPMENT, INLINE):
        d = fixture(equipment, inline)
        edited = d.transaction(
            [
                {"op": "rename", "id": "tank", "value": "T-111"},
                {"op": "rename", "id": "v", "value": "V-43"},
                {"op": "rename", "id": "s", "value": "Return"},
                {"op": "move", "id": "tank", "value": [100, 120]},
            ]
        )
        ids = []
        for i, model in enumerate((d, edited)):
            export_drawing(model, work, formats="proteus", proteus_version="4.1")
            path = work / "drawing.proteus.xml"
            data = path.read_bytes()
            root = etree.fromstring(data)
            first.assertValid(root)
            second.validate(data)
            source_nozzle = root.find(
                f"./Equipment[@TagName='{model.parts['tank']['tag']}']/Nozzle"
            )
            node = source_nozzle.find(
                "ConnectionPoints/Node[@Type='process']/Position/Location"
            )
            if (float(node.get("X")), -float(node.get("Y"))) != tuple(
                model.position("n")
            ):
                raise ValueError("Source nozzle did not follow equipment")
            index = inspect_xml(path)
            if index["profile"] != "Proteus 4.1" or index["issues"]:
                raise ValueError(
                    f"Unexpected inspection {index['profile']} {index['issues']}"
                )
            tags = ("T-111", "V-43", "Return") if i else ("T-101", "V-42", "Feed")
            ids.append(
                identities(
                    read(path, warn=False),
                    source=EQUIPMENT[equipment],
                    inline=INLINE[inline],
                    tags=tags,
                )
            )
        # Patch the exported XML itself without rebuilding it from Semdio JSON.
        component = ids[1]["inline"]
        system = ids[1]["system"]
        changed = retag_xml(data, component, "V-43", "HV-44")
        changed = retag_xml(changed, system, "Return", "Supply & Return")
        first.assertValid(etree.fromstring(changed))
        second.validate(changed)
        path.write_bytes(changed)
        idx = inspect_xml(path)
        tags = ("T-111", "HV-44", "Supply & Return")
        if (
            idx["issues"]
            or tuple(
                idx["objects"][ids[1][role]]["tag"]
                for role in ("source", "inline", "system")
            )
            != tags
        ):
            raise ValueError("Native XML edit left conflicting names")
        ids.append(
            identities(
                read(path, warn=False),
                source=EQUIPMENT[equipment],
                inline=INLINE[inline],
                tags=tags,
            )
        )
        if ids[0] != ids[1] or ids[1] != ids[2]:
            raise ValueError(f"Identity drift for {equipment} and {inline}")
        undo = retag_xml(changed, system, "Supply & Return", "Return")
        if retag_xml(undo, component, "HV-44", "V-43") != data:
            raise ValueError("Native XML reversal changed original bytes")
    print(
        "Proteus 4.1 passed both XSD validators and both readers for",
        len(EQUIPMENT) * len(INLINE),
        "cases across three revisions each",
    )
    data = project(sample.records(), version="4.1")
    bad = etree.fromstring(data)
    del bad.find("PlantInformation").attrib["OriginatingSystem"]
    wrong_port = etree.fromstring(data)
    wrong_port.find(".//Connection").set("FromNode", "0")
    for damaged in (legacy, etree.tostring(bad), etree.tostring(wrong_port)):
        if first.validate(etree.fromstring(damaged)) or second.is_valid(damaged):
            raise ValueError("Invalid document passed a strict validator")
    print("Both validators rejected 4.1.1 input, missing origin and zero port index")
    # A positive index beyond the number of actual ports passes the XSD.
    wrong_port.find(".//Connection").set("FromNode", "999")
    invalid = etree.tostring(wrong_port)
    first.assertValid(wrong_port)
    second.validate(invalid)
    path = work / "bad-port.proteus.xml"
    path.write_bytes(invalid)
    if not any(
        i["reason"] == "invalid_node_index" for i in inspect_xml(path)["issues"]
    ):
        raise ValueError("Semantic audit failed to detect nonexistent port")
    print("Both validators accepted index 999. Semdio flagged the nonexistent port.")
    return legacy


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--schema-dir", type=Path, required=True)
    cli.add_argument(
        "--audit",
        action="store_true",
        help="Also inspect the three other pinned schemas",
    )
    args = cli.parse_args()
    with TemporaryDirectory() as tmp:
        original = check(args.schema_dir, Path(tmp))
    if args.audit:
        audit(args.schema_dir, original)
