import json
import unittest

from semdio import Drawing, edit_json


class DispatchTests(unittest.TestCase):
    def test_unencodable_source_is_rejected_even_with_native_dispatch(self):
        with self.assertRaises(ValueError):
            edit_json('{"name":"\udfff"}', [{"op": "move", "id": "x", "value": [1, 2]}])

    def test_no_accidental_acceptance_of_coerced_commands(self):
        text = json.dumps(Drawing.create("Test").plant, separators=(",", ":"))
        with self.assertRaisesRegex(ValueError, "nonempty"):
            edit_json(text, None)
        for cmd in [
            {"op": None, "id": "a", "value": "b"},
            {"op": "rename", "id": 1, "value": "b"},
            {"op": "rename", "id": "a"},
            {"op": "move", "id": "a", "value": 1},
        ]:
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                edit_json(text, [cmd])
