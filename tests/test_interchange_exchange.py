"""Projection checks independent of sidecar fingerprints."""

import hashlib
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from semdio.cad_review import propose_edits
from semdio.exchange import _dexpi, _dxf, export_drawing, open_drawing
from semdio.proteus import project
from test_interchange_review import feed

try:
    import ezdxf
except ImportError:
    ezdxf = None


class Projections(unittest.TestCase):
    def test_proteus_record_constraints(self):
        def part(records, key):
            return next(p for p in records["parts"] if p["id"] == key)

        def repeat(records, **changes):
            line = records["connections"][0]
            records["connections"].append(dict(line, id="parallel", **changes))

        for reason, mutate in [
            ("UNSUPPORTED: t", lambda r: part(r, "t").update(kind="other")),
            ("nozzle owner", lambda r: part(r, "n")["drawing"].update(owner="v")),
            ("signal", lambda r: r["connections"][0].update(mode="signal")),
            ("direct equipment", lambda r: r["connections"][0].update(start="t")),
            ("line names", lambda r: repeat(r, tag="Return")),
            ("port positions", lambda r: repeat(r, vertices=[[150, 100], [400, 100]])),
            (
                "Inconsistent Proteus",
                lambda r: part(r, "t").update(position=[float("nan"), 10]),
            ),
        ]:
            records = feed().records()
            mutate(records)
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(ValueError, reason),
            ):
                project(records)

    def test_dexpi_reports_all_unsupported_references(self):
        d = feed()
        records = d.records()
        nozzle = next(p for p in records["parts"] if p["id"] == "n")
        nozzle["drawing"]["owner"] = "v"
        pipe = records["connections"][0]
        pipe["start"] = "t"
        records["connections"].append(dict(pipe, id="s", mode="signal"))
        with self.assertRaisesRegex(
            ValueError, "endpoint:equipment=1, mode:signal=1, nozzle:owner=1"
        ):
            _dexpi(d.plant, records, "synthetic")


class ExchangeFiles(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.d = feed()

    def update_digest(self, path):
        side = path.with_name(path.name + ".json")
        meta = json.loads(side.read_text())
        meta["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        side.write_text(json.dumps(meta))

    def test_sidecar_structure_and_payload_limit(self):
        path = self.folder / "drawing.dxf"
        side = self.folder / "drawing.dxf.json"
        for raw, reason in [
            ('{"plant":{},"plant":{}}', "duplicate key"),
            ("[]", "invalid"),
        ]:
            side.write_text(raw)
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(ValueError, reason),
            ):
                open_drawing(path)
        side.write_text('{"sha256":"","plant":{}}')
        with path.open("wb") as stream:
            stream.truncate(128 * 1024**2 + 1)
        with self.assertRaisesRegex(ValueError, "OVERSIZED"):
            open_drawing(path)

    def test_xml_canonical_check(self):
        export_drawing(self.d, self.folder, "dexpi")
        path = self.folder / "drawing.dexpi.xml"
        path.write_bytes(path.read_bytes().replace(b">Feed<", b">Return<"))
        self.update_digest(path)
        with self.assertRaisesRegex(ValueError, "CONFLICT: XML"):
            open_drawing(path)

    def test_existing_directory_blocks_entire_export(self):
        (self.folder / "drawing.svg").mkdir()
        with self.assertRaisesRegex(ValueError, "OUTPUT_DIRECTORY_COLLISION"):
            export_drawing(self.d, self.folder, ("csv", "svg"))
        self.assertEqual(list(self.folder.iterdir()), [self.folder / "drawing.svg"])

    def test_staged_pair_substituted_before_readback(self):
        other = self.folder / "other"
        revised, _ = self.d.edit("rename", "water", "Return")
        export_drawing(revised, other, "dexpi")
        target = self.folder / "target"
        write_text = Path.write_text

        def substitute(path, *args, **kwargs):
            size = write_text(path, *args, **kwargs)
            if path.name == "drawing.dexpi.xml.json":
                for source in other.iterdir():
                    (path.parent / source.name).write_bytes(source.read_bytes())
            return size

        with (
            patch.object(Path, "write_text", substitute),
            self.assertRaisesRegex(ValueError, "CONFLICT: round trip"),
        ):
            export_drawing(self.d, target, "dexpi")
        self.assertEqual(list(target.iterdir()), [])

    def test_dxf_dependency(self):
        with (
            patch.dict(sys.modules, {"ezdxf": None}),
            self.assertRaisesRegex(ImportError, "Install semdio"),
        ):
            export_drawing(self.d, self.folder, "dxf")
        self.assertEqual(list(self.folder.iterdir()), [])

    @unittest.skipUnless(ezdxf, "install semdio[exchange]")
    def test_empty_route(self):
        records = self.d.records()
        records["connections"][0]["vertices"] = []
        path = self.folder / "drawing.dxf"
        with self.assertRaisesRegex(ValueError, "empty route"):
            _dxf(path, records, "synthetic")
        self.assertFalse(path.exists())

    @unittest.skipUnless(ezdxf, "install semdio[exchange]")
    def test_dxf_no_change_and_empty_copy(self):
        export_drawing(self.d, self.folder, "dxf")
        path = self.folder / "drawing.dxf"
        other = self.folder / "copy.dxf"
        other.write_bytes(path.read_bytes())
        self.assertEqual(propose_edits(path, other, review_line_tags=True), [])
        other.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "CAD_CONFLICT"):
            propose_edits(path, other)

    @unittest.skipUnless(ezdxf, "install semdio[exchange]")
    def test_dxf_semantic_conflicts(self):
        export_drawing(self.d, self.folder, "dxf")
        path = self.folder / "drawing.dxf"
        lines = path.read_bytes().splitlines()
        for old, new, reason in [
            (b"Semdio", b"Unrelated", "DXF"),
            (b"V1", b"V2", "blocks"),
            (b"Feed", b"Return", "lines"),
        ]:
            for newline in (b"\n", b"\r\n"):
                with self.subTest(reason=reason, newline=newline):
                    self.assertIn(old, lines)
                    raw = newline.join(new if line == old else line for line in lines)
                    path.write_bytes(raw + newline)
                    self.update_digest(path)
                    with self.assertRaisesRegex(ValueError, "CONFLICT: " + reason):
                        open_drawing(path)
