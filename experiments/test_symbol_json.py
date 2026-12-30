import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from symbol_json import load_shapes


class SymbolJSON(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "symbols.json"

    def test_draw(self):
        self.path.write_text(
            json.dumps(
                {
                    "p": [
                        ["polygon", [0, 0], [1, 0], [1, 2]],
                        ["line", [0, 0], [1, 2]],
                        ["circle", [1, 1], 1],
                        ["arc", [0, 0], 3, -90, 90],
                    ],
                    "t": [["text", [1, 2], "A"], ["text", [2, 3], "밸브", 4]],
                }
            )
        )
        shapes = load_shapes(self.path)
        block = ezdxf.new().blocks.new("sample")
        shapes["p"].draw(block)
        shapes["t"].draw(block)
        self.assertEqual(
            [e.dxftype() for e in block],
            ["LWPOLYLINE", "LINE", "CIRCLE", "ARC", "TEXT", "TEXT"],
        )
        self.assertTrue(block[0].closed)
        self.assertEqual(
            [(e.dxf.text, e.dxf.height) for e in block.query("TEXT")],
            [("A", 3), ("밸브", 4)],
        )

    def test_open_path_matches_consecutive_segments(self):
        self.path.write_text(
            json.dumps({"panel": [["polyline", [1, 2], [1, 4], [6, 4]]]})
        )
        parts = load_shapes(self.path)["panel"].parts
        self.assertEqual(parts, [("line", [1, 2], [1, 4]), ("line", [1, 4], [6, 4])])

    def test_invalid_catalog(self):
        for raw in (
            "[]",
            "{}",
            '{"a":null}',
            '{"a":[]}',
            '{"a":[["circle",[0,0],1]],"a":[["circle",[0,0],2]]}',
            '{"a":[["circle",[0,0],NaN]]}',
            '{"a":[["circle",[0,0],1e999]]}',
            *(
                json.dumps({name: [["circle", [0, 0], 1]]})
                for name in ("", "a ", "a\nb", "밸" * 86)
            ),
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.path.write_text(raw)
                load_shapes(self.path)

    def test_invalid_primitive(self):
        for part in (
            None,
            [],
            ["draw"],
            ["__init__"],
            ["line", [1], [0, 1]],
            ["circle", [0, True], 1],
            ["circle", [0, 1], False],
            ["circle", [0, 1], 10**400],
            ["arc", [1, 2], 1, 0, "90"],
            ["arc", [0, 1], 0, 0, 90],
            ["circle", [0, 1], 1, 2],
            ["polyline", [0, 1]],
            ["polyline", [0, 1], [0, 1]],
            ["polyline", [0, 1], [True, 1]],
            ["polygon", [0, 1], [2, 3]],
            ["polygon", [0, 1], [1, 2], {}],
            ["text", [1, 1], 42],
            ["text", [0, 0], "A\nB"],
            ["text", [0, 0], "A", -1],
        ):
            with self.subTest(part=part), self.assertRaisesRegex(ValueError, "index 0"):
                self.path.write_text(json.dumps({"badge": [part]}))
                load_shapes(self.path)
