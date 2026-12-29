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

Compare revisions of the same drawing with stable IDs. `added` and `removed` contain parts. `renamed`, `moved` and `replaced` contain before/after pairs for tags, positions and kinds. `reconnected` compares ordered endpoints and ports by segment ID. Connection pairs preserve duplicate counts. `unchanged_routes` covers geometry only. This comparison includes external signal segments and omits nozzle mounts. It does not compare arbitrary metadata, line labels or operating states. It cannot infer identity across independently digitized drawings.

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
