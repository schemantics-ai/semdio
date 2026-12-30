import json
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from semdio import Drawing, open_source
from semdio.core import dump
from semdio.exchange import export_drawing, open_drawing


def pdf(labels, *, size=400):
    # Synthetic PDF with a nonzero CropBox and independently rotated pages.
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {len(labels)} /Kids ["
        + " ".join(f"{4 + 2 * i} 0 R" for i in range(len(labels)))
        + "] >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, label in enumerate(labels):
        content = f"BT /F1 15 Tf 70 85 Td ({label}) Tj ET"
        objects.extend(
            [
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size} {size}] /CropBox [20 35 {size} {size - 20}] /Rotate {i * 90} /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>",
                f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
            ]
        )
    data = "%PDF-1.4\n"
    offsets = "0000000000 65535 f \n"
    for i, obj in enumerate(objects, 1):
        offsets += f"{len(data):010} 00000 n \n"
        data += f"{i} 0 obj\n{obj}\nendobj\n"
    n = len(objects) + 1
    return (
        data
        + f"xref\n0 {n}\n{offsets}trailer\n<< /Root 1 0 R /Size {n} >>\nstartxref\n{len(data)}\n%%EOF\n"
    ).encode()


@unittest.skipUnless(
    find_spec("pypdfium2") and find_spec("PIL"), "requires evidence extra"
)
class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.folder / "sheet.PDF"
        self.path.write_bytes(pdf(["HV-101"] * 4))

    def test_pdf(self):
        source = open_source(self.path)
        self.assertEqual(source.text.split("\f"), ["HV-101"] * 4)
        with self.assertRaises(LookupError):
            source.find("HV-101")
        with self.assertRaises(ValueError):
            source.find("")
        with self.assertRaises(ValueError):
            open_source(self.path, ocr_scale=1)
        for tag in ["HV", "101", "hv-101", "HV-10", "absent"]:
            self.assertFalse(source.find_all(tag))
        hits = source.find_all("HV-101")
        self.assertEqual([h.page for h in hits], [1, 2, 3, 4])
        for h in hits:
            crop = h.crop().convert("L")
            self.assertLess(crop.getextrema()[0], 50)
            self.assertEqual(crop.width > crop.height, h.page % 2 == 1)
        with self.assertRaises(ValueError):
            h.crop(-1)
        self.path.write_bytes(pdf(["V1"], size=3000))
        with self.assertRaises(ValueError):
            open_source(self.path).find("V1").crop(3000)
        self.assertEqual(source.resolve(h.record()), h)
        with self.assertRaises(ValueError):
            open_source(self.path).resolve(h.record())
        with self.assertRaises(ValueError):
            source.resolve(dict(h.record(), page=99))

    def test_invalid_hit(self):
        self.path.write_bytes(pdf(["HV-101"], size=90))
        with self.assertRaisesRegex(ValueError, "outside displayed"):
            open_source(self.path).find("HV-101")
        with patch("pypdfium2.PdfTextPage.get_text_range", return_value="HV-102"):
            self.assertFalse(open_source(self.path).find_all("HV-101"))

    @unittest.skipUnless(find_spec("ezdxf"), "requires exchange extra")
    def test_link(self):
        self.path.write_bytes(pdf(["HV-101"]))
        source = open_source(self.path)
        h = source.find("HV-101")
        text = (
            Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
        ).read_text()
        original = Drawing.from_json(text)
        d = Drawing.from_json(text)
        d.parts["valve"]["sourceObservation"] = h.record()
        m = Drawing.from_json(dump(d.plant))
        self.assertIn("valve", m.check().review.ids)
        self.assertTrue(original.diff(m).review_changes)
        self.assertEqual(source.resolve(m.parts["valve"]["sourceObservation"]), h)
        self.assertNotIn(str(self.folder), json.dumps(h.record()))
        result = export_drawing(m, self.folder, ["dexpi", "proteus", "dxf"])
        for fmt in ("dexpi", "proteus"):
            flags = result["projections"][fmt]["part_losses"]["valve"]
            self.assertIn("source_observation", flags)
        for suffix in ("dexpi.xml", "dxf"):
            restored = open_drawing(self.folder / f"drawing.{suffix}")
            self.assertEqual(
                source.resolve(restored.parts["valve"]["sourceObservation"]), h
            )

    @patch("semdio.evidence.subprocess.run")
    def test_scan(self, run):
        from PIL import Image

        path = self.folder / "image.png"
        im = Image.new("L", (50, 40))
        im.save(path)
        with self.assertRaises(ValueError):
            open_source(path)
        run.return_value.stdout = (
            b"header\n1\n5\t1\t1\t1\t1\t1\t8\t4\t20\t12\t42.75\tV1\n"
        )
        s = open_source(path, ocr_scale=2)
        self.assertEqual(s.text, "V1")
        hit = s.find("V1")
        self.assertEqual(hit.bbox, (4, 2, 14, 8))
        self.assertEqual(hit.crop(0).size, (10, 6))
        self.assertEqual(hit.record()["confidence"], 42.75)
        self.assertEqual(s.resolve(hit.record()), hit)
        run.assert_called_once()
        Image.new("L", (1000, 1000)).save(path)
        with self.assertRaises(ValueError):
            open_source(path, ocr_scale=8).find("V1")
        im.save(path, save_all=True, append_images=[Image.new("L", (50, 40), 255)])
        with self.assertRaises(ValueError):
            open_source(path, ocr_scale=1).find("V1")
