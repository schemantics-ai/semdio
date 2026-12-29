# From a drawing revision to a reviewed handoff

Start with the [synthetic change exercise](../examples/review.py). Run `python examples/review.py` after installing the exchange extra. It checks a specific expected change set, applies it to a copy, and simulates review of five known fixture records. Real approvals require human review of the corresponding source.

## Review a source

Keep the scan, drawing, observations and prior decisions under access control. Supply the complete set of unmatched asset observations from the extraction step. Coordinates are top-left x, y, width and height in the same sheet units as the scan.

```python
from semdio import Review
from semdio.review import source_digest

digest = source_digest("original.png")
labels = [
    dict(id="label-7", tag="PI-210", group="instrument", box=[50, 90, 42, 20])
]
review = Review(drawing, digest, labels=labels)
for item in review.report()["items"]:
    print(item["kind"], item["id"], item["status"], item["flags"])
```

Each object, stream and external connection starts pending. Review the actual source, including the named ports, line group and both endpoints. Submit an explicit decision using `review.decide(kind, id, status, reviewer, evidence)`. Model items accept approved, rejected and pending. Temporary identifiers require resolution first.

Candidate labels use equipment, valve or instrument. Existing matches by category and normalized tag, placeholders and blank observations are filtered out. Identical candidates at different positions remain separate. This filter can miss repeated occurrences. Keep the raw observations available for audit. Candidates accept needs_model, dismissed and pending. Dismiss only a verified non-asset. When the source contains a missing asset, correct the model and start a new review. No candidate automatically creates a component or infers a connection.

## Save and issue

```python
from pathlib import Path
from semdio.handoff import issue

Path("decisions.json").write_text(review.dumps(), encoding="utf-8")
saved = Review.loads(Path("decisions.json").read_bytes(), drawing, digest, labels=labels)
receipt = issue(drawing, saved, "original.png", "revision-2.zip", labels=labels)
```

Issue fails until every model item is approved and every remaining candidate dismissed. It rechecks the source, model and candidate list. The ZIP contains Plant JSON, decisions, hashes, limitations, registers, SVG and a DXF with its companion. The source scan stays outside the ZIP. Keep the returned SHA-256 separately. Existing destinations are never replaced. Ordinary export_drawing remains available for unapproved working copies.

The local decision log preserves superseded decisions. Hashes detect revision mismatches. They do not authenticate a reviewer or prevent a privileged editor from rewriting the record. Protect the input set and approval log in the customer's document system. The library cannot detect omitted observations or certify engineering correctness.

For a subsequent revision, [compare a separate DXF copy](cad_review.md) with the trusted baseline. Review the proposed commands before committing them. Check the [Rust revision report](../rust/README.md#review-a-revision) and restart source review. Keep [partial conceptual XML](dexpi_review.md) outside handoff packages.
