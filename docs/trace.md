# Review equipment and valve adjacency

```python
from semdio.trace import trace_adjacency

direct = trace_adjacency(drawing)
review = trace_adjacency(drawing, through_inline_filters=True)
print(review["filters"], review["added"])
assert set(review["pairs"]) == set(direct["pairs"]) | set(review["added"])
```

Each pair contains two occurrence IDs from the same drawing. The query follows pipe segments in either direction. It resolves nozzles to their owners, traverses junctions and fittings, and stops at equipment and valves. Signals and ownership links are excluded. Crossing lines have no connection unless the model explicitly links them.

A recovered Y-strainer can appear as filter equipment and interrupt a trace. The optional view continues through a narrow subset while retaining every original pair. Candidates require all of the following.

- Filter equipment with a tag beginning with `TMP` and an aspect ratio of at least 1.5.
- Exactly two nozzles on opposite sides along the long axis, with equal offsets from the center.
- One pipe per nozzle, no direct pipe on the parent, and no signal edges at the parent or its nozzles.

The `filters` dictionary lists each candidate ID with both nozzle IDs. The `added` list identifies every pair introduced by this traversal. Review the underlying symbol and port roles before accepting a suggested path. A placeholder can describe real equipment that must remain a stopping point.

This query preserves the model and existing connections. It does not infer missing lines, determine flow or account for valve state. A shared manifold can produce many pairs, so check branch counts when evaluating results.
