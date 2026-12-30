import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from dxf_export import publish, verify
from test_export import bleed


class CommandLine(unittest.TestCase):
    def test_publish_and_compare(self):
        d = bleed()
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "sheet.json"
            dst = src.with_suffix(".dxf")
            src.write_text(json.dumps(d.plant), encoding="utf-8")
            with self.assertRaises(ValueError):
                publish(d, dst, require_artwork=True)
            self.assertFalse(dst.exists())
            report = json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        str(Path(__file__).with_name("dxf_export.py")),
                        str(src),
                        str(dst),
                    ]
                )
            )
            self.assertEqual(report["objects"], len(d.parts))
            self.assertIn("iso", report["schematic"])
            self.assertEqual(report["connections"], len(d.connections()))
            with self.assertRaises(FileExistsError):
                publish(d, dst)
            renamed, _ = d.edit("rename", "iso", "HV-123")
            with self.assertRaisesRegex(ValueError, "tag mismatch"):
                verify(renamed, dst)
            shifted, _ = d.edit("move", "pi", [210, 72])
            with self.assertRaisesRegex(ValueError, "tag mismatch"):
                verify(shifted, dst)
            doc = ezdxf.readfile(dst)
            for entity in doc.modelspace().query("LWPOLYLINE"):
                entity.translate(1, 0, 0)
            doc.saveas(dst)
            with self.assertRaisesRegex(ValueError, "Connection mismatch"):
                verify(d, dst)
            doc = ezdxf.readfile(dst)
            for entity in doc.modelspace().query("LWPOLYLINE"):
                entity.discard_xdata("SEMDIO")
            doc.saveas(dst)
            with self.assertRaisesRegex(ValueError, "Connection mismatch"):
                verify(d, dst)

    def test_wrong_owner_with_unchanged_geometry(self):
        d = bleed()
        d.actuator("a", "iso", "AY-1", [0, -36])
        with TemporaryDirectory() as tmp:
            dst = Path(tmp) / "assembly.dxf"
            publish(d, dst)
            doc = ezdxf.readfile(dst)
            for entity in doc.modelspace().query("INSERT"):
                tags = list(entity.get_xdata("SEMDIO"))
                if tags[0].value == "a":
                    self.assertEqual(tags[3].value, "iso")
                    tags[3] = (1000, "drum")
                    entity.set_xdata("SEMDIO", tags)
            doc.saveas(dst)
            with self.assertRaisesRegex(ValueError, "tag mismatch"):
                verify(d, dst)

    def test_block_cli_with_custom_symbol(self):
        from semdio import Drawing
        from semdio_render import Shape, block_cli

        drawing = Drawing.create("Block import")
        drawing.add("v", "HV-1", "gate_valve", 10, 20, "valve")
        drawing.add("t", "F-1", "filter", 100, 20, "fitting", shape="badge")
        drawing.connect("l", "v", "t", "g", "Water")
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "sheet.json"
            source.write_text(json.dumps(drawing.plant), encoding="utf-8")
            target = source.with_suffix(".dxf")
            argv = [str(source), str(target)]
            with self.assertRaises(ValueError):
                block_cli(argv=argv)
            self.assertFalse(target.exists())
            custom = {"badge": Shape().circle((0, 0), 5)}
            block_cli(custom, argv=argv)
            self.assertEqual(verify(drawing, target), {"objects": 2, "connections": 1})
            before = target.read_bytes()
            with self.assertRaises(FileExistsError):
                block_cli(custom, argv=argv)
            self.assertEqual(target.read_bytes(), before)

    def test_explicit_style_and_corruptions(self):
        d = bleed()
        d.connect("cmd", "pi", "iso", "ctrl", "Trip", mode="signal")
        d.plant["lines"]["cmd"]["route"]["style"] = "dashed"
        style = {"text_width": 1, "signal_dash": [4, 2]}
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "style.json"
            dst = src.with_suffix(".dxf")
            src.write_text(json.dumps(d.plant))
            subprocess.check_output(
                [
                    sys.executable,
                    str(Path(__file__).with_name("dxf_export.py")),
                    str(src),
                    str(dst),
                    "--text-width",
                    "1",
                    "--signal-dash",
                    "4",
                    "2",
                ]
            )
            self.assertEqual(verify(d, dst, **style)["connections"], 2)
            with self.assertRaisesRegex(ValueError, "pattern mismatch"):
                verify(d, dst, text_width=1)
            original = dst.read_bytes()
            for fault in ("width", "line", "scale", "drawing scale", "gap", "missing"):
                with self.subTest(fault=fault):
                    dst.write_bytes(original)
                    doc = ezdxf.readfile(dst)
                    text = doc.modelspace().query("TEXT").first
                    line = doc.modelspace().query('LWPOLYLINE[layer=="SIGNAL"]').first
                    self.assertEqual(text.dxf.width, 1)
                    self.assertEqual(line.dxf.linetype, "SIGNAL_DASH")
                    if fault == "width":
                        text.dxf.width = 0.9
                    elif fault == "line":
                        line.dxf.linetype = "BYLAYER"
                    elif fault == "scale":
                        line.dxf.ltscale = 2
                    elif fault == "drawing scale":
                        doc.header["$LTSCALE"] = 2
                    elif fault == "gap":
                        doc.linetypes.get("SIGNAL_DASH").setup_pattern([7, 4, -3])
                    else:
                        doc.linetypes.remove("SIGNAL_DASH")
                    doc.saveas(dst)
                    with self.assertRaises(ValueError):
                        verify(d, dst, **style)

    def test_bad_dash_lengths(self):
        from semdio_render import export

        for value in (
            None,
            [],
            [1],
            [1, 0],
            [-1, 1],
            [1, True],
            [1, float("nan")],
            [1e308, 1e308],
        ):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "dash"):
                export(bleed(), {"signalDash": value})

    def test_checked_cli_with_custom_artwork(self):
        from contextlib import redirect_stdout
        from io import StringIO

        from dxf_export import export_cli
        from semdio_render import Shape

        d = bleed()
        d.parts["pi"]["shape"] = "ring"
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "device.json"
            src.write_text(json.dumps(d.plant))
            dst = src.with_suffix(".dxf")
            output = StringIO()
            with redirect_stdout(output):
                export_cli(
                    {"ring": Shape().circle((0, 0), 7)},
                    text_width=0.7,
                    signal_dash=[5, 2],
                    argv=[str(src), str(dst), "--text-width", "1"],
                )
            self.assertNotIn("pi", json.loads(output.getvalue())["schematic"])
            verify(d, dst, text_width=1, signal_dash=[5, 2])
            doc = ezdxf.readfile(dst)
            ref = next(
                e
                for e in doc.modelspace().query("INSERT")
                if e.get_attrib_text("TAG") == "PI441"
            )
            self.assertEqual(doc.blocks[ref.dxf.name][0].dxf.radius, 7)
