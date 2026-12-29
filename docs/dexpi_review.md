# Review a partial conceptual projection

Use the review API to locate unsupported objects and edges before arranging a DEXPI handoff. It creates a diagnostic subset. A high object count can coexist with very low connection coverage. Keep the source Plant v1 JSON as the editable master.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio import Drawing
from semdio.dexpi_review import export_dexpi_review, review_dexpi

d = Drawing.create("Cooling water")
d.add("tank", "TK-01", "tank", 100, 100, "equipment", width=80, height=100)
d.nozzle("out", "tank", "N1", [40, 0])
d.add("v", "HV-01", "gate_valve", 350, 100, "valve")
d.add("edge", "E-01", "pipe_boundary", 550, 100, "boundary")
d.connect("pipe", "out", "v", "g", "Cooling water")
d.connect("tail", "v", "edge", "g", "Cooling water")

preview = review_dexpi(d)
assert preview["connections"]["included"] == 1
assert preview["partial_streams"] == ["g"]
with TemporaryDirectory() as folder:
    report = export_dexpi_review(d, folder)
    assert report == preview
    assert (Path(folder) / "review.audit.json").is_file()
    assert (Path(folder) / "review.partial.xml").is_file()
```

## Read the audit

Use a fresh output folder per revision. Existing review filenames cause a conflict. The report records SHA-256 checksums for canonical source JSON and emitted XML. If no parts survive, only the audit is written, with a null XML checksum.

- Each of `parts`, `connections` and `streams` contains a total count, an included count and an omitted list with source IDs and reasons. A single exclusion can have multiple reasons.
- Connections cover routed pipe and signal records. Mount relationships belong to nozzle ownership. The separate omitted signal list uses signal IDs and includes embedded links. Signals may already appear in the connection count.
- A retained stream may be incomplete. Check `partial_streams` for a lost segment even when every stream appears in XML.
- Exclusions propagate from ambiguous or placeholder assets to their nozzles and dependent segments. Unsupported or unresolved endpoints, inferred pipes, explicit route or stream review flags, signal paths and isolated inline items are excluded. A geometrical junction does not establish a physical tee.
- Included entries count occurrences. Instruments retain only a function label. Geometry, named ports, review metadata and complete engineering properties remain in the original model. Inclusion alone conveys no engineer approval.

The XML identifies itself as `SemdioPartialReview` and has no editable companion. Keep it with its audit. Never use it to infer complete paths or as a customer deliverable. For the existing strict conceptual profile use [drawing exchange](exchange.md). Schema certification and third-party interoperability remain unverified.
