# Reviewing an omitted flange

Use this experiment only when a drawing legend establishes the vertical level-tap convention. A direct nozzle-to-instrument signal can hide a flange and a short pipe. Two horizontal strokes alone cannot prove that interpretation.

```python
from PIL import Image
from semdio_easy import Sheet
from inline_review import propose_flanges, apply_flange

sheet = Sheet.load("model.json")
image = Image.open("registered.png")
options = propose_flanges(sheet, image, convention="level_tap")
for item in options:
    print(item["line"], item["at"], item["pipe"], item["signal"])
```

Inspect the original symbol, the legend, both connections and their orientation. After a reviewer selects one proposal and supplies their identity and evidence, apply that decision to a new sheet.

```python
draft = apply_flange(sheet, image, selected, reviewer=name, evidence=reference)
print(draft.review_connections())
draft.save("revised.json")
```

The returned copy contains the new pipe and flange. It retains the signal ID and group and keeps signal medium verification separate. Only call `draft.verify_medium` with independent evidence for the line type. The untagged pipe group still needs identification. The original model stays unchanged. Recompute proposals after each edit.

The operation compares a regenerated proposal against the supplied JSON, including the model digest, image dimensions and pixel digest. The JSON history in `inlineReviews` records the original line, proposal and review details. It provides context for later review and offers no authentication. Never treat old history as current approval.

## Limits

This screen requires registered pixels at the sheet scale, a visible vessel contact, a capsule and an unbranched vertical stem. It skips competing nozzle connections and existing components at the split. It can confuse lookalike symbols, including a rectangular enclosure with similar markings. Application rejects conflicting port directions and registered references requiring migration. The DXF carries a signal review flag. Keep the JSON for the review record and edit history.

Run `PYTHONPATH=python:experiments python -m unittest test_inline_review test_source_review` from the repository root.
