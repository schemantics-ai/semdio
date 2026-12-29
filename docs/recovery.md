# Validate a visual reader's corrections

Run `python examples/recovery.py` to replay a synthetic retry with no model dependency. A caller supplies a function that reads a local scan or stored predictions. Semdio sends no files and never invokes an AI provider.

```python
from semdio import Drawing, Review, recover
from semdio.review import source_digest

digest = source_digest("source.png")
drawing, log = recover(Drawing.create("Plant"), digest, [3000, 2400], read, attempts=3)
review = Review(drawing, digest)
```

Use sheet coordinates with the origin at upper left and an axis-aligned box in x, y, width, height order. Provide the same registration for all readings. The caller is responsible for selecting the right source and preserving the returned log.

The reader receives source and revision digests, sheet size, attempt number and earlier errors. Return those digests unchanged plus an observations array. Resubmit the entire intended batch on retry. The example shows the exact dictionary layout. The library validates the returned proposals. It cannot check whether a reader omitted a symbol or actually inspected its evidence.

| Operation | Required fields in addition to op, id, group, tag, box and evidence |
| --- | --- |
| observe | kind from a compatible equipment, valve or instrument family |
| retag | previous displayed tag of an existing occurrence at the given location |

A batch may propose one change per ID. Missing fields, an out-of-bounds box, a conflicting symbol or failed model validation discard the batch. A stale digest immediately stops processing. The proximity guard uses a radius of 30% of the larger box dimension for objects in the same group. Nearby distinct symbols can require manual review.

All recovered occurrences remain provisional. Check the [review process](review.md) before issuing any deliverable. An observed label does not imply a physical asset, confirmed subtype or pipe connection. Use [adjacency tracing](trace.md) to examine existing paths. This API adds no pipes and preserves the original route coordinates. The returned drawing is a copy. Keep the original revision for rollback.

## RC.2 migration

The Plant v1 model stays compatible. The objects CSV appends kind_status and review_note. Use header names when importing it. A status of unconfirmed flags provisional symbols or review metadata. Unspecified carries no assurance of approval. A symbol's kind can be a graphical proxy, so check the source against the engineering register before using it for procurement.
