"""Local DXF regression checks. No agent invocations."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from assembly import checker
from style import audit, models, render, study


class TestProfile(unittest.TestCase):
    def test_standalone_style_checker(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            model = models(4)["initial"]
            target = folder / "initial.dxf"
            render(model, target)
            (folder / "initial.json").write_text(json.dumps(model))
            (folder / "check.py").write_text(checker(styled=True))
            command = [sys.executable, "check.py", "initial"]
            self.assertEqual(
                subprocess.check_output(command, cwd=folder).strip(), b"DXF_ACCEPTED"
            )
            doc = ezdxf.readfile(target)
            doc.modelspace().query("TEXT").first.dxf.width = 0.8
            doc.saveas(target)
            run = subprocess.run(command, cwd=folder, capture_output=True, check=False)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(b"text_width", run.stderr)

    def test_all_revisions(self):
        results = list(study(styled=True))
        self.assertEqual(len(results), 9)
        for result in results:
            self.assertEqual(result["issues"], {}, result)
            self.assertEqual(
                result["counts"],
                {
                    "blocks": 18,
                    "labels": 18,
                    "pipes": 6,
                    "signals": 3,
                    "strokes": 27 if result["revision"] == "initial" else 28,
                },
            )

    def test_profile_mutations(self):
        def last(doc, query):
            return doc.modelspace().query(query)[-1]

        def last_stroke(doc):
            return doc.blocks[last(doc, "INSERT").dxf.name][0]

        mutations = {
            "dash": lambda d: d.linetypes.get("SIGNAL_DASH").setup_pattern([9, 6, -3]),
            "entity_scale": lambda d: setattr(
                last(d, 'LWPOLYLINE[layer=="SIGNAL"]').dxf, "ltscale", 2
            ),
            "continuous": lambda d: setattr(
                last(d, 'LWPOLYLINE[layer=="0"]').dxf, "linetype", "SIGNAL_DASH"
            ),
            "width_or_bulge": lambda d: setattr(
                last(d, "LWPOLYLINE").dxf, "const_width", 2
            ),
            "entity_ink": lambda d: setattr(last_stroke(d).dxf, "color", 1),
            "invisible": lambda d: setattr(last(d, "INSERT").dxf, "invisible", 1),
            "hidden_layer": lambda d: d.layers.get("SIGNAL").off(),
            "attribute_mode": lambda d: d.header.__setitem__("$ATTMODE", 2),
            "global_scale": lambda d: d.header.__setitem__("$LTSCALE", 2),
            "text_width": lambda d: setattr(last(d, "TEXT").dxf, "width", 0.83),
            "text_angle_or_mirror": lambda d: setattr(
                last(d, "TEXT").dxf, "oblique", 10
            ),
            "font": lambda d: setattr(d.styles.get("Standard").dxf, "font", "other"),
        }
        model = models(1)["initial"]
        with TemporaryDirectory() as folder:
            source = Path(folder) / "original.dxf"
            target = Path(folder) / "changed.dxf"
            render(model, source)
            for issue, change in mutations.items():
                with self.subTest(issue=issue):
                    doc = ezdxf.readfile(source)
                    change(doc)
                    doc.saveas(target)
                    self.assertIn(issue, audit(model, target)["issues"])
