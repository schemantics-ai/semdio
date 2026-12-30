import unittest
from importlib.util import find_spec


@unittest.skipUnless(
    all(find_spec(m) for m in ("ezdxf", "resvg_py", "PIL")),
    "requires visual audit dependencies",
)
class VisualTests(unittest.TestCase):
    def setUp(self):
        from tools.probe_dwg import visual_compare

        self.compare = visual_compare

    def test_zero_scope(self):
        from tools.probe_dwg import _path_zero

        self.assertEqual(
            _path_zero('<path d="M -0 -0.2 l -1 -0" x="-0"/>'),
            '<path d="M 0 -0.2 l -1 0" x="-0"/>',
        )

    def test_matching_and_changed_labels(self):
        from test_remap import source

        from tools.probe_dwg import compare

        raw = source()
        same = compare(raw, raw, pixels=1024)["visual"]
        self.assertEqual(same["status"], "match")
        self.assertEqual(same["changed_pixels"], 0)
        revised = raw.replace(b"\nHV-101\n", b"\nHV-901\n")
        changed = compare(raw, revised, pixels=1024)["visual"]
        self.assertEqual(changed["status"], "different")
        self.assertGreater(changed["delta_gt_8"], 0)
        self.assertIsNotNone(changed["bbox"])

    def test_shared_view_and_hidden_layers(self):
        import ezdxf

        a, b = ezdxf.new(), ezdxf.new()
        for doc in (a, b):
            doc.modelspace().add_line((0, 0), (60, 0))
        b.layers.add("OFF").off()
        b.modelspace().add_line((50, 100), (55, 120), dxfattribs={"layer": "OFF"})
        self.assertEqual(self.compare(a, b, 512)["status"], "match")
        b.modelspace().query("LINE").first.translate(100, 0, 0)
        shifted = self.compare(a, b, 512)
        self.assertEqual(shifted["status"], "different")
        self.assertGreater(shifted["changed_pixels"], 0)
        self.assertEqual(shifted["size"][0], 512)
        self.assertEqual(shifted["path_changes"], {"LINE": 1})
        b.modelspace().add_line((0, 1), (1, 1))
        self.assertIsNone(self.compare(a, b, 512)["path_changes"])

    def test_blank_and_skipped(self):
        import ezdxf

        a = ezdxf.new()
        with self.assertRaises(ValueError):
            self.compare(a, a, 0)
        self.assertEqual(self.compare(a, a, 512)["status"], "inconclusive")
        a.modelspace().add_line((0, 0), (20, 20))
        ref = a.add_image_def(filename="missing.png", size_in_pixel=(10, 10))
        a.modelspace().add_image(ref, (1, 2), (1, 2))
        report = self.compare(a, a, 512)
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(report["skipped"][0], {"IMAGE": 1})
