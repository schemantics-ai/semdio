# Query a drawing and review a revision

Use Python 3.12+ from this checkout. The published 0.1.0a1 package predates this API.

```sh
python -m pip install ./python
python examples/query.py
```

Start with the repository's small feed line. A tank owns one nozzle, connected to a valve.

```python
from pathlib import Path
from semdio import Drawing

pid = Drawing.from_json(Path("rust/examples/tank.json").read_text(encoding="utf-8"))
print(pid.summary())
print(pid.valves.filter(kind="gate_valve").tags)     # ('HV-101',)
print(pid.nozzles.filter(owner="tank").ids)          # ('outlet',)
print(pid.path("T-101", "HV-101").tags)             # ('T-101', 'HV-101')
print(pid.pipes.from_to)                            # (('T-101-N1', 'HV-101'),)

valve = pid.get("HV-101")
after, _ = pid.edit("rename", valve.id, "HV-102")
delta = pid.diff(after)
assert delta.renamed[0].before.tag == "HV-101"
assert delta.renamed[0].after.tag == "HV-102"
assert not delta.added
```

## Choose a lookup

| Intent | Expression | Result |
|---|---|---|
| Require one exact display tag | `pid.get("HV-101")` | Part or LookupError with matching IDs |
| Find any number of occurrences | `pid.find("HV-*")` | Case-sensitive glob on tags |
| Match a tag containing literal brackets | `pid.selection.filter(tag="X[1]")` | Exact match |
| Limit a search | `pid.valves.filter(state="FC")` | Selection |
| Check a register | `pid.valves.match_tags({"HV-101"}, exclude=True)` | Occurrences absent from the supplied tag set |
| Inspect missing drawing metadata | `pid.missing("size").filter(group="valve")` | Missing, null or empty string |
| Apply a custom predicate | `pid.equipment.where(lambda p: p.x > 50)` | Selection in original order |

Selections are tuple snapshots. Use `.one()` to require one occurrence, `.ids` for edit keys and `.tags` for display. Re-query after editing. The `added` field reflects the stored marker on a part. Use `diff` to establish what was added since a particular revision.

## Check the drawing before use

`pid.check()` returns errors, warnings, review candidates and uncertain segment IDs. Resolve errors before relying on the other fields. A repeated tag can pass structural validation while appearing in `report.review`. For a failing operation, use `validate()` to raise or `semdio.check(pid.plant)` to see rule codes and paths.

`pid.pipes` includes uncertain pipe segments, preserves nozzle IDs and excludes mounts and signals. Its length is the sum of route lengths in drawing units. Endpoint order does not determine flow.

`pid.path(start, end)` uses exact tags. To disambiguate repeated labels, use `pid.graph().path(start_id, end_id)`. Both include the endpoints, return an empty selection for disconnected nodes and allow an `exclude` tuple in the same identifier space. They traverse valves, fittings and junctions regardless of valve state. They stop at equipment or boundaries. Use the owner for a nozzle endpoint. A missing tag raises LookupError. Unknown IDs raise KeyError.

For repeated queries, keep a graph snapshot. By default it omits segments marked pending or inferred. `pid.graph(include_uncertain=True)` includes them for review. Install `python -m pip install "./python[graph]"` for `pid.graph().to_networkx()`. The exported MultiGraph uses occurrence IDs and segment keys, with `part` and `pipe` attributes. It includes nodes incident to exported edges. NetworkX algorithms can traverse equipment unless you constrain them. No path result establishes actual flow or safe isolation.

## Export and compare

```python
pid.valves.to_csv("valves.csv", columns=["id", "tag", "kind"])
```

Both CSV and XLSX require a new file. CSV prefixes formula-like strings with an apostrophe. Excel writes strings as text. Install `python -m pip install "./python[tables]"` for `pid.valves.to_excel("valves.xlsx")` and `pid.valves.to_dataframe()`.

Compare revisions of the same drawing with stable IDs. `added` and `removed` contain parts. `renamed`, `moved` and `replaced` contain before/after pairs for tags, positions and kinds. `reconnected` compares ordered endpoints and ports by segment ID. Connection pairs preserve duplicate counts. `unchanged_routes` covers geometry only. The segment lists include external signals and exclude nozzle mounts. Stable IDs require shared lineage across revisions.

## Audit fields and view changes

```python
from pathlib import Path

review = pid.diff(after)
print(review.backend, review.tables.objects.changed)
print(review.tables.routes.changed)
for change in review.review_changes:
    print(change.path, change.before_json, change.after_json)
with Path("revision.svg").open("x", encoding="utf-8") as output:
    output.write(review.to_svg())
with Path("valves.svg").open("x", encoding="utf-8") as output:
    output.write(pid.highlight("valve", color="red").to_svg())
```

The optional Rust core and Python fallback compare the same five tables.
Each of `objects`, `coordinates`, `streams`, `lines` and `routes` exposes
`added`, `changed` and `removed` IDs. Stored lines include mounts. Coordinates
and resolved routes use numeric equality. A review edit can change a line
without moving its route.

Use `fields` for the complete document comparison, including project name,
history and arbitrary metadata. Paths are tuples of literal keys. Arrays and
new or deleted subtrees are returned as units. Values are canonical JSON
strings. Python `None` means absent and the string `"null"` means present.
Treat the report as sensitive. The `review_changes` shortcut selects known
review and source keys on existing records. Inspect `fields` for custom data.
These reports compare snapshots and cannot establish reviewer approval.

The SVG preview shows the revised layout, prior tags and removed objects at
their former positions. It uses simplified symbols. Dashed lines include
signals, review candidates and removals. Inspect `data-mode`, `data-review`
and `data-status` on the segments to distinguish them. Hover for line tags.
Dense labels may overlap. Project-only changes have no graphic representation.
Use the field audit for complete comparisons. Highlight accepts an exact
group name and a basic color name or six-digit hex color.

## Development

Use pip 25.1+ from the repository root.

```sh
python -m pip install --group ./python/pyproject.toml:dev "./python[tables,graph]"
python tools/check_query.py
python -m unittest discover -s tests -p test_query.py
```

The wheel includes py.typed. The check runs Ruff lint and format checks on the query changes, mypy on the query and editing modules, and a strict typed example against the installed API. See [examples/query.py](../examples/query.py) for the full runnable workflow.

## Repeat queries and triage candidates

Build one index and one graph per revision. Both are detached snapshots.
Install the optional matching Rust extension with `python -m pip install ./fast`
from this checkout. Check `index.backend` or `graph.backend` for the active implementation.

```python
index = pid.index()
matches = index.lookup("HV-101")  # all exact matches in drawing order
graph = pid.graph()
route = graph.trace(index.get("T-101").id, matches.one().id)
print(route.status, route.segments, route.uncertain)
print(pid.selection.filter(kind_status="unconfirmed").ids)
```

A trace searches modeled pipes first, then allows uncertain segments if necessary.
Its status is `modeled`, `candidate` or `not_found`. A candidate needs review.
Use `path` for a strict search under the graph's configured policy.
The register includes `review_note` and `kind_status`. An unspecified status
carries no approval. Source flags for unconfirmed kinds also appear in `pid.check().review`.

Use `Drawing.rust_transaction(drawing_json, commands_json)` to apply a nonempty
JSON command array through Rust. It returns a validated Drawing and raises
if the extension is unavailable or the batch fails. The regular Python
`transaction` method still accepts a list of dictionaries.

## Place new symbols without changing imported coordinates

```python
from semdio import Drawing

d = Drawing.create("Draft")
d.add("a", "V1", "gate_valve", group="valve")
d.add("b", "V2", "gate_valve", group="valve")
slots = d.layout()
assert slots["a"] != slots["b"]
assert d.check().draft_positions == ("a", "b")
```

Omit both coordinates to create a draft. The drawing stores its generated
coordinates in `drawing.draftPosition`. A manual move clears that marker.
Use explicit coordinates for mapped symbols and `nozzle()` for owner offsets.

`layout()` updates the drawing in place and returns the eligible IDs and positions.
Rust assigns connected drafts to grid slots with a Python fallback.
Nozzles follow their owners. Existing fixed symbols and route waypoints stay put.
The layout is a schematic starting point. Check labels, crossings and clearance
before use. XML preflight flags generated coordinates as `generated_position`
on supported parts because XML export loses the draft marker.

## Check source evidence

Install the optional adapter with `python -m pip install './python[evidence]'`.
The PDF reader uses embedded text. It does not run OCR on scanned PDF pages.

```python
from semdio import open_source

sheet = open_source("issue-A.pdf")
hit = sheet.find("HV-101")
print(hit.page, hit.bbox)
hit.crop(padding=12).save("label.png")
observation = hit.record()
assert sheet.resolve(observation) == hit
```

Use `find_all` for repeated labels. `find` requires a single exact, case-sensitive
occurrence. Pages start at 1. Boxes give left, top, right and bottom from the
displayed top left in PDF user units or original raster pixels. A crop is
a preview. Verify that the visible content agrees with the PDF text layer.

For a single raster image, install Tesseract with English data locally and use
`open_source("sheet.jpg", ocr_scale=4)`. The first query runs sparse-text OCR
once per snapshot. The scale is an integer from 1 to 8, subject to a 50 million
pixel limit. OCR confidence is a raw engine score. A label box identifies text.
Schemantics or a reviewer must still associate it with an engineering symbol.

A new part can take `sourceObservation=hit.record()` in `Drawing.add`.
The observation includes a content hash, page, box and method. It remains
unresolved and participates in review and revision comparisons. Keep the
source file separately. Reopen it and call `resolve` to check both the hash
and the extracted occurrence before reuse. XML preflight reports
`source_observation` for projected parts. The Semdio sidecar retains the record.

### Locate a pump candidate in a scan

```python
scan = open_source("sheet.jpg", ocr_scale=5)
candidate = scan.find_pump("P-17")
print(candidate.label.bbox, candidate.bbox)
candidate.crop().save("candidate.png")
assert scan.resolve_symbol(candidate.record()) == candidate
```

This probe looks directly above and below a unique OCR label for a circle
with a chevron and horizontal pipe stubs on both sides. It requires a label
at least four original pixels tall. Zero or multiple matches raise
`LookupError`. Other conventions, clipped symbols and noisy scans may fail.

The record keeps the OCR evidence under `label`. The outer box locates
the candidate symbol. `direction` describes the chevron only. Verify flow,
connectivity and tag association separately. `contrast` measures grayscale
difference in pixel intensity units. The record stays unresolved even after
`resolve_symbol` reproduces it.
