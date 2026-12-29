"""Plant v1 findings for malformed imports and incomplete engineering data."""

import unittest

from semdio import check, core


def reference(**changes):
    return {
        "title": "Valve",
        "revision": "A",
        "url": "manual/v.pdf",
        "category": "manual",
        "model": "V",
        "status": "applicable",
    } | changes


class ValidationRules(unittest.TestCase):
    def assertFindings(self, plant, errors="", warnings=""):
        rows = check(plant)
        self.assertCountEqual(
            [(r["level"], r["code"]) for r in rows],
            [("error", code) for code in errors.split()]
            + [("warning", code) for code in warnings.split()],
        )
        return {r["code"]: r["path"] for r in rows}

    def test_import_shape_and_pointer_escaping(self):
        self.assertEqual(self.assertFindings([], "PROJECT_TYPE"), {"PROJECT_TYPE": ""})
        p = core.new(" ")
        p.update(version=True, history={}, streams=[])
        self.assertFindings(p, "VERSION PROJECT_NAME HISTORY_TYPE GROUP_TYPE")
        for table in ("objects", "refs", "streams", "sheets", "lines"):
            with self.subTest(table=table):
                p = core.new("Demo")
                p[table]["~/1"] = None
                paths = self.assertFindings(p, "RECORD_ID RECORD_TYPE")
                self.assertEqual(set(paths.values()), {f"/{table}/~0~11"})

    def test_issue_requires_immediately_preceding_approval(self):
        p = core.new("Demo")
        approve = {"action": "approve", "actor": "QA", "base": "a" * 64}
        issue = dict(approve, action="issue")
        p["history"] = [approve, issue]
        self.assertFindings(p)
        p["history"] = [approve, None, issue, {}]
        paths = self.assertFindings(
            p,
            "HISTORY_ENTRY HISTORY_ISSUE_ORDER HISTORY_ACTION HISTORY_ACTOR HISTORY_BASE",
        )
        self.assertEqual(paths["HISTORY_ISSUE_ORDER"], "/history/2/action")

    def test_reference_paths_and_calendar_boundaries(self):
        p = core.new("Demo")
        for url in ("manual/valve.pdf", "https://example.org:443/v"):
            p["refs"]["r"] = reference(url=url, effective="2024-02-29", page=1)
            self.assertFindings(p)
        for url in (
            "a b",
            "https://example.org:65536",
            "https://user@host",
            "%2E%2E/file",
            "/file",
            "//host/file",
            "ftp://host/file",
        ):
            with self.subTest(url=url):
                p["refs"]["r"] = reference(url=url)
                self.assertFindings(p, "REF_URL")
        for date in ("20240229", "2023-02-29"):
            p["refs"]["r"] = reference(effective=date)
            self.assertFindings(p, "REF_EFFECTIVE")

    def test_reference_scope(self):
        p = core.new("Demo")
        p["refs"] = {"empty": {"page": True, "model": 0, "jurisdiction": " "}}
        self.assertFindings(
            p,
            "REF_TITLE REF_REVISION REF_URL REF_CATEGORY REF_STATUS "
            "REF_PAGE REF_MODEL REF_JURISDICTION",
        )
        p["refs"] = {
            "law": reference(category="law"),
            "manual": reference(model=None),
            "pending": reference(status="unknown"),
        }
        self.assertFindings(
            p, warnings="REF_LAW_SCOPE REF_MANUAL_SCOPE REF_APPLICABILITY_UNKNOWN"
        )

    def test_object_schema_and_references(self):
        p = core.new("Demo")
        p["refs"] = {"manual": reference(), "correct": reference(model="X")}
        core.add(
            p,
            "a",
            "HV",
            "gate_valve",
            model="X",
            refs=["manual", "manual", "correct", "missing", None],
        )
        core.add(p, "b", "HV", "gate_valve", x=180)
        p["objects"]["b"].update(ports=["in", "in"], refs="r", values=[])
        p["objects"]["c"] = {}
        paths = self.assertFindings(
            p,
            "OBJECT_REF_DUPLICATE OBJECT_REFS OBJECT_REF_MISSING OBJECT_TAG_DUPLICATE "
            "OBJECT_PORT_DUPLICATE OBJECT_SYMBOL_PORTS OBJECT_REFS OBJECT_VALUES "
            "OBJECT_TAG OBJECT_KIND OBJECT_MODEL OBJECT_PORTS",
            "OBJECT_MANUAL_MODEL OBJECT_UNCONNECTED OBJECT_UNCONNECTED "
            "OBJECT_UNCONNECTED OBJECT_UNPLACED",
        )
        self.assertEqual(paths["OBJECT_REF_MISSING"], "/objects/a/refs/3")
        self.assertEqual(paths["OBJECT_MANUAL_MODEL"], "/objects/a/refs/0")

    def test_design_values(self):
        p = core.new("Demo")
        core.add(p, "v", "V", "gate_valve")
        p["refs"] = {"r": reference()}
        values = p["objects"]["v"]["values"]
        verified = {
            "value": 4.5,
            "unit": "bar",
            "status": "verified",
            "source": "r",
            "required": True,
        }
        values["P"] = verified
        self.assertFindings(p, warnings="OBJECT_UNCONNECTED")
        for patch, error, warning in [
            ({"value": True}, "VALUE_NUMBER", ""),
            ({"value": 10**400}, "VALUE_NUMBER", ""),
            ({"value": float("inf")}, "VALUE_NUMBER", ""),
            ({"unit": "bars", "status": "ok"}, "VALUE_UNIT VALUE_STATUS", ""),
            ({"source": "absent"}, "VALUE_SOURCE_MISSING", ""),
            (
                {"value": None, "source": None},
                "VALUE_VERIFIED_EMPTY VALUE_VERIFIED_SOURCE VALUE_REQUIRED",
                "",
            ),
            ({"status": "draft", "required": 1}, "VALUE_REQUIRED_FLAG", ""),
            ({"status": "unknown"}, "VALUE_REQUIRED", "VALUE_UNKNOWN"),
            ({"status": "conflict"}, "VALUE_REQUIRED", "VALUE_CONFLICT"),
        ]:
            with self.subTest(patch=patch):
                values["P"] = verified | patch
                self.assertFindings(p, error, "OBJECT_UNCONNECTED " + warning)
        values["P"] = verified
        p["refs"]["r"]["status"] = "not_applicable"
        self.assertFindings(p, "VALUE_SOURCE_NOT_APPLICABLE", "OBJECT_UNCONNECTED")
        p["refs"]["r"]["status"] = "unknown"
        self.assertFindings(
            p,
            warnings="OBJECT_UNCONNECTED REF_APPLICABILITY_UNKNOWN "
            "VALUE_SOURCE_SCOPE_UNKNOWN",
        )
        values.clear()
        values[""] = None
        self.assertFindings(
            p,
            "VALUE_FIELD VALUE_RECORD",
            "OBJECT_UNCONNECTED REF_APPLICABILITY_UNKNOWN",
        )

    def test_exclusive_connections(self):
        p = core.new("Demo")
        core.add(p, "b", "B", "pipe_boundary")
        core.add(p, "t", "T", "pipe_tee", x=200)
        core.connect(p, "a", "b", "t")
        self.assertFindings(p)
        core.connect(p, "b", "b", "t", mode="signal")
        self.assertFindings(p, "BOUNDARY_MODE BOUNDARY_REUSED TEE_MODE TEE_PORT_REUSED")

    def test_line_endpoints_and_stream_mapping(self):
        p = core.new("Demo")
        core.add(p, "v", "V", "gate_valve")
        core.connect(p, "a", "v", "v", target_port="out")
        edge = p["lines"]["a"]
        edge.update(streams=[], medium=None)
        self.assertFindings(
            p, "LINE_SELF_PORT LINE_MEDIUM", "STREAM_UNMAPPED LINE_STREAM_UNMAPPED"
        )
        p["streams"]["bad"] = {}
        edge.update(
            mode="other",
            medium="oil",
            streams=["S1", "S1", "x"],
            sourcePort="bad",
            targetPort=None,
        )
        self.assertFindings(
            p,
            "LINE_MODE LINE_SOURCE_PORT LINE_TARGET_PORT "
            "LINE_STREAM_MEDIUM LINE_STREAM_DUPLICATE LINE_STREAM_MISSING "
            "STREAM_MEDIUM",
            "STREAM_UNMAPPED",
        )

    def test_bad_placement_does_not_occupy_sheet(self):
        p = core.new("Demo")
        p["sheets"]["Process"] = {"x": [0, False, 45], "y": [0, 60]}
        paths = self.assertFindings(
            p,
            "SHEET_NAME SHEET_OBJECT_MISSING SHEET_OBJECT_MISSING "
            "SHEET_COORDINATE SHEET_COORDINATE SHEET_ROTATION SHEET_POSITION",
        )
        self.assertEqual(paths["SHEET_ROTATION"], "/sheets/Process/x/2")
