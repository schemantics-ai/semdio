"""The offline viewer must keep stable group identities and data-only labels."""

import json
import unittest

from viewer_demo import demo
from viewer_export import viewer_html


class Viewer(unittest.TestCase):
    def test_group_identity_after_edits(self):
        before, after = demo().values()
        old, new = (dict(rev["groups"]) for rev in (before, after))
        self.assertEqual(len(old), len(before["groups"]))
        self.assertEqual(old.keys(), new.keys())
        changes = {tuple(json.loads(k)) for k in old if old[k] != new[k]}
        self.assertEqual(
            changes,
            {
                ("object", "receiver"),
                ("object", "inA"),
                ("object", "inB"),
                ("object", "valveA"),
                ("connection", "runA3"),
                ("connection", "runB3"),
                ("annotation", "feedA", "line-tag", "0"),
                ("annotation", "feedB", "line-tag", "0"),
            },
        )
        self.assertEqual(
            after["objects"]["inA"]["contacts"]["in"][0]["position"], [461, 115]
        )

    def test_inline_data_and_no_external_dependencies(self):
        note = '</script><img src="x" onerror="alert(1)">'
        rev = demo()
        rev["Rev A"]["objects"]["valveA"]["tag"] = note
        html = viewer_html(note, rev)
        self.assertNotIn(note, html)
        self.assertNotIn("<script src", html)
        raw = html.split('id="model">')[1].split("</script>")[0]
        self.assertEqual(json.loads(raw)["title"], note)
        with self.assertRaises(ValueError):
            viewer_html("Empty", {})
