import base64
import io
import json
import unittest
import zlib
from importlib.util import find_spec
from pathlib import Path

from semdio.hybrid import Hybrid

APP = "SEMDIO_RC3"


def fixture(mode="ok"):
    import ezdxf

    doc = ezdxf.new()
    doc.appids.add(APP)
    doc.blocks.new(APP)
    m = doc.modelspace()
    m.add_blockref(APP, (1, 2))
    insert = m.add_blockref(APP, (1, 2))
    insert.set_xdata(APP, [(1000, "valve")])
    insert.add_attrib("TAG", "HV-101")
    text = m.add_text("HV-101")
    text.set_xdata(APP, [(1000, "valve"), (1071, 1)])
    plant = json.loads(
        (Path(__file__).resolve().parents[1] / "rust/examples/tank.json").read_text()
    )
    links = {
        "valve": [{"handles": [text.dxf.handle], "label": 2 if mode == "stale" else 1}],
        "tank": [{"handles": ["FFFF"], "label": 3}],
        "outlet": [],
    }
    if mode in ("multi", "stale_nozzle"):
        for key, tag in (("tank", "T-101"), ("outlet", "T-101-N1")):
            ref = m.add_blockref(APP, (5, 6))
            ref.set_xdata(APP, [(1000, key)])
            ref.add_attrib(
                "TAG", "stale" if key == "outlet" and mode == "stale_nozzle" else tag
            )
        tank = m.add_text("T-101")
        tank.set_xdata(APP, [(1000, "tank"), (1071, 3)])
        links["tank"][0]["handles"] = [tank.dxf.handle]
        del links["outlet"]
    if mode == "shared":
        links["tank"][0]["handles"] = [text.dxf.handle]
    if mode == "split":
        from semdio import Drawing

        plant = Drawing(plant).edit("rename", "valve", "HV 101")[0].plant
        insert.get_attrib("TAG").dxf.text = "HV 101"
        text.dxf.text = "HV"
        num = m.add_text("101")
        num.set_xdata(APP, [(1000, "valve"), (1071, 1)])
        links["valve"][0]["handles"].append(num.dxf.handle)
    data = json.dumps(dict(plant=plant, links=links, extra="retained"))
    blob = base64.b64encode(zlib.compress(data.encode())).decode()
    if mode != "missing":
        record = doc.rootdict.add_xrecord(APP)
        record.reset(
            [
                (1, blob[:100]),
                *([(90, 9)] if mode == "gap" else []),
                (1, blob[100:-4] if mode == "truncated" else blob[100:]),
            ]
        )
    out = io.StringIO()
    doc.write(out)
    return out.getvalue().encode()


@unittest.skipUnless(find_spec("ezdxf"), "requires exchange extra")
class HybridTests(unittest.TestCase):
    def test_sync(self):
        raw = fixture()
        h = Hybrid(raw)
        self.assertEqual(h.editable_ids, ("valve",))
        self.assertEqual(h.sync("valve", cad=raw), raw)
        idx = raw.rindex(b"\nHV-101\n")
        cad = raw[:idx] + raw[idx:].replace(b"HV-101", b"HV-102", 1)
        after = h.sync("valve", cad=cad)
        self.assertEqual(after, h.sync("valve", cad=raw, tag="HV-102"))
        self.assertEqual(after, h.sync("valve", cad=cad, tag="HV-102"))
        updated = Hybrid(after)
        self.assertEqual(updated.editable_ids, ("valve",))
        self.assertEqual(updated.snapshot().get("HV-102").id, "valve")
        self.assertEqual(updated._data["extra"], "retained")
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            h.sync("valve", cad=cad, tag="HV-103")
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            h.sync("valve", cad=cad + b"\n")
        with self.assertRaisesRegex(ValueError, "Unsupported tag"):
            h.sync("valve", cad=raw, tag="A\nB")
        with self.assertRaisesRegex(ValueError, "binding"):
            h.sync("tank", cad=raw, tag="A")
        self.assertFalse(Hybrid(fixture("stale")).editable_ids)

    def test_split(self):
        raw = fixture("split")
        h = Hybrid(raw)
        cad = raw.replace(b"\n101\n", b"\n102\n", 1)
        result = h.sync("valve", cad=raw, tag="HV 102")
        self.assertEqual(result, h.sync("valve", cad=cad))
        self.assertEqual(Hybrid(result).editable_ids, ("valve",))
        with self.assertRaisesRegex(ValueError, "split"):
            h.sync("valve", cad=raw, tag="COMBINED")

    def test_concurrent(self):
        import ezdxf

        raw = fixture("multi")
        h = Hybrid(raw)
        self.assertEqual(set(h.editable_ids), {"tank", "valve"})
        doc = ezdxf.read(io.StringIO(raw.decode()))
        doc.modelspace().query("TEXT").first.dxf.text = "HV-201"
        out = io.StringIO()
        doc.write(out)
        cad = out.getvalue().encode().replace(b"\n", b"\r\n")
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            h.merge(cad=cad, tags={})
        merged = h.merge(cad=cad, tags={"tank": "T-201"}, allow_resave=True)
        self.assertEqual(merged.agent_ids, ("tank",))
        self.assertEqual(merged.cad_ids, ("valve",))
        self.assertEqual(merged.derived_ids, ("outlet",))
        self.assertIn("line_endings", merged.resaved)
        self.assertIn("version_guid", merged.resaved)
        self.assertEqual(merged.data.count(b"\n"), merged.data.count(b"\r\n"))
        r = Hybrid(merged.data)
        self.assertEqual(set(r.editable_ids), set(h.editable_ids))
        self.assertEqual(r.snapshot().get("HV-201").id, "valve")
        self.assertIn(b"\r\nT-201-N1\r\n", merged.data)
        self.assertEqual(r.merge(cad=merged.data, tags={}).data, merged.data)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            h.merge(
                cad=cad, tags={"tank": "T-202", "valve": "HV-202"}, allow_resave=True
            )
        self.assertEqual(h.snapshot().get("T-101").id, "tank")
        self.assertNotIn("tank", Hybrid(fixture("stale_nozzle")).editable_ids)
        self.assertFalse(Hybrid(fixture("shared")).editable_ids)

    def test_review_changes(self):
        import ezdxf

        raw = fixture()
        h = Hybrid(raw)
        for action in ("move", "copy", "explode", "delete", "stale"):
            doc = ezdxf.read(io.StringIO(raw.decode()))
            m = doc.modelspace()
            text = m.query("TEXT").first
            if action == "move":
                text.translate(5, 0, 0)
            elif action == "copy":
                m.add_entity(text.copy())
            elif action == "explode":
                m.query("INSERT")[-1].explode()
            elif action == "delete":
                m.delete_entity(text)
            else:
                text.set_xdata(APP, [(1000, "other"), (1071, 1)])
            out = io.StringIO()
            doc.write(out)
            with (
                self.subTest(action=action),
                self.assertRaisesRegex(ValueError, "Unreviewed"),
            ):
                h.merge(
                    cad=out.getvalue().encode(), tags={"valve": "X"}, allow_resave=True
                )
        lines = raw.split(b"\n")
        lines[lines.index(b"$TDUPDATE") + 2] = b"2461234.25"
        self.assertIn(
            "timestamp",
            h.merge(cad=b"\n".join(lines), tags={}, allow_resave=True).resaved,
        )
        owner = lines.index(b"ATTRIB") + 4
        lines[owner] = lines[lines.index(b"SEQEND", owner) + 4]
        with self.assertRaisesRegex(ValueError, "partial owner"):
            h.merge(cad=b"\n".join(lines), tags={}, allow_resave=True)
        lines[owner] = b"FFFF"
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            h.merge(cad=b"\n".join(lines), tags={}, allow_resave=True)
        from unittest.mock import patch

        with patch.object(ezdxf.document.Drawing, "write", return_value=None):
            with self.assertRaisesRegex(ValueError, "Control write"):
                h.merge(cad=b"\n".join(lines), tags={}, allow_resave=True)

    def test_malformed(self):
        for raw in (b"\r", fixture("missing"), fixture("gap"), fixture("truncated")):
            with self.assertRaises(ValueError):
                Hybrid(raw)


@unittest.skipUnless(find_spec("ezdxf"), "requires exchange extra")
class DwgAuditTests(unittest.TestCase):
    def test_difference_scope(self):
        from tools.probe_dwg import compare

        raw = fixture("multi")
        same = compare(raw, raw)
        self.assertTrue(same["record_equal"])
        self.assertEqual(same["changed"], {})
        self.assertEqual(same["header_changes"], 0)
        header = raw.split(b"\n")
        header[header.index(b"$DIMSTYLE") + 2] = b"Different"
        changed_header = compare(raw, b"\n".join(header))
        self.assertEqual(changed_header["changed_settings"], ["$DIMSTYLE"])
        self.assertEqual(changed_header["changed"], {})
        changed = raw.replace(b"\nHV-101\n", b"\nHV-201\n")
        report = compare(raw, changed)
        self.assertTrue(report["model_equal"])
        self.assertFalse(report["bindings_equal"])
        self.assertEqual(report["differences"]["text_or_name"], 2)
        self.assertFalse(compare(raw, fixture("missing"))["record_equal"])

    def test_group_code_counts(self):
        from tools.probe_dwg import field_counts

        a = {
            "1": ("TEXT", [(1, "private"), (10, 1), (20, 1)]),
            "2": ("TEXT", [(1, "other")]),
        }
        b = {"1": ("TEXT", [(1, "updated"), (10, 2), (40, 1), (40, 2)]), "2": a["2"]}
        self.assertEqual(
            field_counts(a, b), {"added": {"TEXT/40": 2}, "removed": {"TEXT/20": 1}}
        )

    def test_dwg_versions(self):
        from shutil import which

        if not all(which(cmd) for cmd in ("dxf2dwg", "dwg2dxf")):
            self.skipTest("LibreDWG command line tools required")
        from tools.probe_dwg import VERSIONS, probe

        raw = fixture("multi")
        merged = Hybrid(raw).merge(cad=raw, tags={"tank": "T-220", "valve": "HV-202"})
        for version in VERSIONS:
            with self.subTest(version=version):
                report = probe(merged.data, version)
                for field in ("model_equal", "bindings_equal", "record_equal"):
                    self.assertTrue(report[field])
                self.assertEqual(report["missing"] + report["added"], 0)
                self.assertEqual(report["errors"], 0)


@unittest.skipUnless(find_spec("ezdxf"), "requires exchange extra")
class AutoCADTests(unittest.TestCase):
    def test_reject(self):
        from unittest.mock import patch

        from semdio.autocad import plan, proposal

        raw = fixture()
        a = proposal(raw, {"valve": "HV-202"})
        for request in (
            proposal(b"stale", {}),
            proposal(raw, {}),
            proposal(raw, {"valve": 1}),
            "[]",
            '{"base":"test","base":"test","tags":{}}',
        ):
            with self.assertRaises(ValueError):
                plan(raw, raw, request)
        with patch("semdio.autocad.Drawing.rust_transaction") as transaction:
            transaction.return_value.plant = {}
            with self.assertRaisesRegex(ValueError, "Divergent"):
                plan(raw, raw, a)

    def test_plan(self):
        from contextlib import redirect_stdout
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from semdio import Drawing
        from semdio.autocad import proposal, run

        if (
            Drawing.from_json(
                (
                    Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
                ).read_text()
            )
            .index()
            .backend
            != "rust"
        ):
            self.skipTest("requires Rust binding")
        raw = fixture("multi")
        i = raw.rindex(b"\nHV-101\n")
        current = raw[:i] + raw[i:].replace(b"HV-101", b"HV-205", 1)
        with TemporaryDirectory() as directory:
            paths = [
                Path(directory) / name
                for name in ("base.dxf", "current.dxf", "proposal.json")
            ]
            paths[0].write_bytes(raw)
            paths[1].write_bytes(current)
            paths[2].write_text(proposal(raw, {"tank": "T-205"}))
            output = io.StringIO()
            with patch("sys.argv", ["run", *map(str, paths)]), redirect_stdout(output):
                run()
            response = json.loads(output.getvalue())
            self.assertEqual(paths[1].read_bytes(), current)
        cells = response["Cells"]
        self.assertEqual(len(cells), 5)
        self.assertEqual(
            {c["Id"]: c["After"] for c in cells if c["Overlay"]},
            {"valve": "HV-205", "tank": "T-205", "outlet": "T-205-N1"},
        )
        self.assertEqual(sum(c["Before"] == c["After"] for c in cells), 1)
        for name, desired in [("Before", "T-101"), ("After", "T-205")]:
            payload = json.loads(
                zlib.decompress(base64.b64decode("".join(response[name])))
            )
            self.assertEqual(payload["extra"], "retained")
            self.assertEqual(Drawing(payload["plant"]).get(desired).id, "tank")


@unittest.skipUnless(find_spec("ezdxf"), "requires exchange extra")
class ConflictTests(unittest.TestCase):
    def test_reviewed_batch(self):
        from semdio.autocad import plan, proposal, verify_export
        from semdio.hybrid import TagConflicts

        raw = fixture("multi")
        h = Hybrid(raw)
        tags = {"valve": "HV-606", "tank": "T-606"}
        lines = raw.split(b"\n")
        for k, tag in (("valve", b"HV-707"), ("tank", b"T-707")):
            lines[h._fields[h._bindings[k].text[0]][0]] = tag
        cad = b"\n".join(lines)
        with self.assertRaises(TagConflicts) as error:
            h.merge(cad=cad, tags=tags)
        conflicts = {c.id: c for c in error.exception.conflicts}
        self.assertEqual(set(conflicts), set(tags))
        a = conflicts["valve"].choose("cad")
        b = conflicts["tank"].choose("agent")
        with self.assertRaises(TagConflicts) as partial:
            h.merge(cad=cad, tags=tags, decisions=(b,))
        self.assertEqual(partial.exception.conflicts, (a.conflict,))
        ds = (a, b)
        merged = h.merge(cad=cad, tags=tags, decisions=ds)
        self.assertEqual(merged.agent_ids, ("tank",))
        self.assertEqual(merged.derived_ids, ("outlet",))
        updated = Hybrid(merged.data)
        self.assertEqual(updated.snapshot().get("HV-707").id, "valve")
        self.assertEqual(updated.snapshot().get("T-606-N1").id, "outlet")
        request = proposal(raw, tags, decisions=ds)
        if h.snapshot().index().backend == "rust":
            report = verify_export(
                raw, cad, request, merged.data.replace(b"\n", b"\r\n"), state="applied"
            )
            self.assertEqual(report["resaved"], ("line_endings",))
            self.assertEqual(report["decisions"], 2)
            undo = verify_export(raw, cad, request, cad, state="undone")
            self.assertEqual(undo["before"], undo["exported"])
            for state, bad in [
                ("applied", merged.data + b"\n"),
                ("applied", merged.data.replace(b"T-606-N1", b"T-607-N1")),
                ("undone", raw),
                ("bad", raw),
            ]:
                with self.assertRaises(ValueError):
                    verify_export(raw, cad, request, bad, state=state)
            result = plan(raw, cad, request)
            self.assertEqual([d["Side"] for d in result["Decisions"]], ["cad", "agent"])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            h.merge(cad=cad, tags=tags, decisions=(a, a))
        for current, agent in [
            (cad.replace(b"HV-707", b"HV-708"), tags),
            (cad, dict(tags, tank="T-608")),
            (raw, tags),
        ]:
            with self.assertRaisesRegex(ValueError, "Stale"):
                h.merge(cad=current, tags=agent, decisions=ds)
        with self.assertRaisesRegex(ValueError, "Stale"):
            Hybrid(raw.replace(b"\n", b"\r\n")).merge(
                cad=cad.replace(b"\n", b"\r\n"), tags=tags, decisions=ds
            )
        for invalid in [
            None,
            [{"id": 1}],
            [dict(r, side="force") for r in json.loads(request)["decisions"]],
        ]:
            with self.assertRaisesRegex(ValueError, "decision"):
                plan(raw, cad, json.dumps(dict(json.loads(request), decisions=invalid)))
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            h.merge(
                cad=cad.replace(b"\nT-101-N1\n", b"\nBAD\n"), tags=tags, decisions=ds
            )
        self.assertEqual(h.snapshot().get("T-101").id, "tank")

    def test_preserve_split_and_no_unreviewed_revert(self):
        from semdio.hybrid import TagConflicts

        raw = fixture("split")
        h = Hybrid(raw)
        with self.assertRaisesRegex(ValueError, "split"):
            h.merge(cad=raw.replace(b"\n101\n", b"\n10 1\n"), tags={})
        cad = raw.replace(b"\n101\n", b"\n105\n")
        tags = {"valve": "HV 101"}
        with self.assertRaises(TagConflicts) as error:
            h.merge(cad=cad, tags=tags)
        (c,) = error.exception.conflicts
        with self.assertRaisesRegex(ValueError, "Revert"):
            h.merge(cad=cad, tags=tags, decisions=(c.choose("agent"),))


def review_copy(*, visible=False, plot=False, duplicate=False, extra=False):
    import ezdxf

    doc = ezdxf.read(io.StringIO(fixture("multi").decode()))
    m = doc.modelspace()
    for e in list(m.query("TEXT")):
        m.delete_entity(e)
    layer = doc.layers.add("SEMDIO_REVIEW", plot=plot)
    if not visible:
        layer.off()
    for e in m.query("INSERT"):
        if not e.has_xdata(APP):
            continue
        key = e.get_xdata(APP)[0].value
        group = {"tank": "equipment", "valve": "valve", "outlet": "nozzle"}[key]
        e.set_xdata(APP, [(1000, key), (1000, group)])
        e.dxf.layer = layer.dxf.name
        e.get_attrib("TAG").dxf.layer = layer.dxf.name
        if duplicate and key == "valve":
            e.add_attrib("TAG", "HV-101")
    if extra:
        m.add_mtext("Unrelated text")
    m.add_line((0, 0), (100, 200))
    record = doc.rootdict[APP]
    data = json.loads(
        zlib.decompress(base64.b64decode("".join(t.value for t in record.tags)))
    )
    data["links"] = {}
    blob = base64.b64encode(zlib.compress(json.dumps(data).encode())).decode()
    record.reset([(1, blob[i : i + 200]) for i in range(0, len(blob), 200)])
    buffer = io.StringIO()
    doc.write(buffer)
    return buffer.getvalue().encode()


@unittest.skipUnless(find_spec("ezdxf"), "requires exchange extra")
class OverlayTests(unittest.TestCase):
    def test_review_only(self):
        import hashlib

        from semdio import Review
        from semdio.exchange import review_exchange
        from semdio.hybrid import TagConflicts

        raw = review_copy()
        h = Hybrid(raw)
        self.assertFalse(h.editable_ids)
        self.assertEqual(set(h.overlay_ids), {"valve", "tank"})
        self.assertEqual(
            h.binding_status(),
            {
                "tank": "no_modelspace_text",
                "outlet": "dependent",
                "valve": "no_modelspace_text",
            },
        )
        with self.assertRaisesRegex(ValueError, "binding"):
            h.merge(cad=raw, tags={"valve": "HV-202"})
        cad = raw.replace(b"\nHV-101\n", b"\nHV-202\n")
        with self.assertRaises(TagConflicts) as e:
            h.stage_overlay(cad=cad, tags={"valve": "HV-303"})
        (c,) = e.exception.conflicts
        result = h.stage_overlay(
            cad=cad,
            tags={"valve": "HV-303", "tank": "T-404"},
            decisions=(c.choose("cad"),),
        )
        self.assertEqual(result.derived_ids, ("outlet",))
        draft = Hybrid(result.data)
        self.assertEqual(draft.pending_ids, result.pending_ids)
        self.assertEqual(set(draft.pending_ids), {"tank", "valve", "outlet"})
        self.assertEqual(
            set(draft.binding_status().values()), {"pending_source_update"}
        )
        self.assertFalse(draft.overlay_ids or draft.editable_ids)
        with self.assertRaisesRegex(ValueError, "Pending"):
            draft.merge(cad=result.data, tags={})
        d = draft.snapshot()
        self.assertEqual(d.get("T-404-N1").id, "outlet")
        self.assertEqual(d.get("HV-202").id, "valve")
        self.assertEqual(d.routes(), h.snapshot().routes())
        self.assertEqual(set(d.check().review.ids), set(result.pending_ids))
        self.assertEqual(
            sum("pendingCadTag" in c.path for c in h.snapshot().diff(d).review_changes),
            3,
        )
        digest = hashlib.sha256(raw).hexdigest()
        self.assertEqual(
            d.parts["tank"]["pendingCadTag"],
            dict(
                before="T-101",
                proposed="T-404",
                overlay=h._overlay["tank"],
                cad="T-101",
                agent="T-404",
                derivedFrom=None,
                baseline=digest,
            ),
        )
        gate = Review(d, digest)
        rows = {r["id"]: r for r in gate.report()["items"] if r["kind"] == "object"}
        self.assertEqual(rows["valve"]["pendingCadTag"]["agent"], "HV-303")
        self.assertEqual(rows["valve"]["pendingCadTag"]["cad"], "HV-202")
        self.assertEqual(rows["outlet"]["pendingCadTag"]["derivedFrom"], "tank")
        only = h.stage_overlay(cad=raw, tags={"valve": "HV-402"})
        self.assertEqual(only.pending_ids, ("valve",))
        self.assertEqual(Hybrid(only.data).snapshot().get("T-101").id, "tank")
        with self.assertRaisesRegex(ValueError, "Reconcile"):
            gate.decide("object", "tank", "approved", "reviewer", "review")
        self.assertIn(
            "pending_source_update", review_exchange(d, "dexpi")["part_losses"]["tank"]
        )
        self.assertEqual(h.stage_overlay(cad=raw, tags={}).data, raw)
        self.assertEqual(h.snapshot().get("T-101").id, "tank")
        self.assertEqual(draft._data["extra"], "retained")

    def test_reject_unsafe_or_visible(self):
        self.assertFalse(Hybrid(review_copy(visible=True)).overlay_ids)
        self.assertFalse(Hybrid(review_copy(plot=True)).overlay_ids)
        dup = Hybrid(review_copy(duplicate=True))
        self.assertNotIn("valve", dup.overlay_ids)
        self.assertEqual(dup.binding_status()["valve"], "missing_or_stale_overlay")
        self.assertEqual(
            Hybrid(review_copy(extra=True)).binding_status()["valve"], "unmapped"
        )
        self.assertEqual(Hybrid(fixture()).binding_status()["valve"], "native_text")
        self.assertEqual(
            Hybrid(fixture("shared")).binding_status()["valve"], "unsafe_binding"
        )
        raw = review_copy()
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            Hybrid(raw).stage_overlay(
                cad=raw.replace(b"\nT-101-N1\n", b"\nT-202-N1\n"),
                tags={"tank": "T-202"},
            )
