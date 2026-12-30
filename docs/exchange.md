# Python drawing exchange

Use `semdio.exchange` on a validated single-sheet `Drawing`. Install the
`exchange` extra for DXF. The other projections use the standard library.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio import Drawing
from semdio.exchange import export_drawing, open_drawing

drawing = Drawing.create("Water supply")
drawing.add("tank", "T-101", "tank", 100, 100, "equipment", width=80, height=100)
drawing.nozzle("outlet", "tank", "N1", [40, 0])
drawing.add("valve", "HV-101", "gate_valve", 400, 100, "valve")
drawing.connect("feed", "outlet", "valve", "water", "Feed")
edited, _ = drawing.edit("move", "tank", [140, 100])

with TemporaryDirectory() as folder:
    report = export_drawing(edited, folder)
    print(report["files"], report["limitations"])
    for name in ("drawing.dxf", "drawing.dexpi.xml"):
        reopened = open_drawing(Path(folder) / name)
        assert reopened.plant == edited.plant
        assert reopened.route("feed")[0] == [180, 100]
```

Choose a subset with `formats=("csv", "svg")`. The default requests all
four projections. A failing format prevents publication of the entire set.
Successful exports replace the requested filenames in the destination.
Files from earlier exports of other formats remain there. Use a fresh
directory for each revision.

## What survives a position edit

The DEXPI 2.0.1 writer projects the conceptual model. Moving a tank can
change only the model URI in standalone XML. Keep the matching JSON for
sheet positions, line vertices and subsequent edits. For example, after
the move above the verified pair restores the new outlet position.
Reading the XML alone cannot recover that position.

Use the [XML profile guide](interop.md) for inspection and selected edits
of external DEXPI 2.0.1 or Proteus 4.1 and 4.1.1 files. Those operations
do not establish full Drawing reconstruction or strict schema conformance
for every profile. A Proteus version number does not identify a DEXPI edition.

## Checking for loss before handoff

`export_drawing(edited, folder, formats=("dxf", "dexpi"), require_reopen=True)`
accepts only formats with an integrity-checked JSON companion. Requesting
CSV, SVG or Proteus in this mode fails before writing. The return value
includes three checks for a handoff.

- `report["companion"]` maps each requested format to the file to keep, or
  `None` if that projection has no checked recovery path.
- `report["limitations"]` describes known losses by format.
- `report["review"]` lists fields to inspect, grouped by JSON Pointer.
  For example, `/objects/pi/drawing` may include `fieldLayout`. This shared
  inventory includes extension fields. It does not certify that unlisted
  fields survive a standalone export.

Keep the original model. Reopening the pair restores Semdio data and does
not import arbitrary third-party changes. The optional [experimental
renderer](../experiments/README.md) writes a different DXF with custom
artwork and has no automatic JSON companion.

### Preview before creating files

```python
from semdio.exchange import projection_report

preview = projection_report(edited, formats=("csv", "dexpi"))
assert "/lines/feed/route" in preview["losses"]["dexpi"]
assert "/objects/tank/drawing/width" in preview["losses"]["csv"]
```

This validates the input and runs the same field inventory as export.
It does not run the file writers, verify installed dependencies or guarantee
that a particular format supports every component. See also the
[external CAD move review](external-edit.md).

### What a standalone file drops

`report["losses"]` maps a requested format to specific source paths and
reasons. The inventory now includes unmapped extension keys, approval history,
source references, design values, ports and route controls. A path can
identify an entire omitted subtree. Vertices drawn in a file cannot restore
every source offset or routing constraint. A nozzle mount can survive as
ownership while losing its original attachment record. Only loop data is
in scope for the dedicated loop register.

The checks cover known type collapses such as vertical and
horizontal vessels becoming Vessel, instrument subtypes, valve state,
loop references, positioner targets and selected display fields. For
legacy loop membership the path uses the logical loop ID even if the input
had no registry. Pass `reject_known_losses=True` to abort before creating
the destination when this inventory is nonempty. This conservative mode can now reject
even ordinary drawings that earlier versions accepted. For workflows
that retain the checked companion, use `require_reopen=True` and review
standalone losses separately. Read `review` and
`limitations` as well. An empty inventory cannot certify full fidelity.

### Read object and connection identities without a companion

The Python proxy exporter attaches a small JSON record to each part and
external connection. A valve replacement updates its kind. A nozzle rename
updates the contact label while the physical port ID stays stable.

| Output | Where to read the record |
| --- | --- |
| CSV | Parse the final `binding` column in both tables as JSON. Existing columns retain their order. |
| SVG | Parse the `data-semdio` attribute on each part rectangle, route polyline or joint circle. |
| DXF | Read `SEMDIO_V1` XDATA on each INSERT, LWPOLYLINE or POINT. Concatenate the group 1000 strings in order and decode Base64 as UTF-8 JSON. |

For example, with ezdxf installed and a current proxy export available:

```python
import base64
import json
import ezdxf

doc = ezdxf.readfile("drawing.dxf")
for entity in doc.modelspace().query("INSERT LWPOLYLINE POINT"):
    chunks = entity.get_xdata("SEMDIO_V1")
    encoded = "".join(tag.value for tag in chunks)
    row = json.loads(base64.b64decode(encoded, validate=True))
    print(row["id"], row["group"])
```

Part records store the ID, kind, group, port list and any owner and name.
Connection records store the ID, group, mode, endpoint IDs, `sourcePort`,
`targetPort` and `direct`. The nested `route` holds the start and end offsets
in Semdio sheet coordinates, optional contact names and any explicit
`joint` marker. A physical port such as `out` and its visible name such as
`N1` are separate. A [point joint](edit-safety.md) alone does not imply
a registered direct connection.

These records describe the export revision. A CAD tool can change the
geometry independently or strip metadata. Review changes against the
trusted source before applying them. Preserve the original JSON for
waypoints, constraints, engineering properties and the full edit history.
The DXF exporter rejects encoded records larger than 8,192 bytes per
entity before publishing any files. Old proxy pairs without these records
can still reopen when the drawing passes current validation.

### Extract a loop register

```python
report = export_drawing(drawing, "registers", formats=["csv", "loops"])
```

The optional `loops` projection writes `loops.csv`. Each row has a stable
ID, a tag, a JSON array of member IDs and a status of named or unresolved.
For machine joins, decode `id_json` and `tag_json` with `json.loads` to
avoid spreadsheet escaping of names such as `-F`. The regular `objects.csv`
also contains a JSON array in `loop_ids` and a `positions_valve` ID.
Each output is assessed on its own. A loop definition missing from
`objects.csv` is flagged even when the separate loop register is requested.
The loop register intentionally covers loop records only.

Standalone DEXPI 2.0.1 exports loop IDs, optional numbers and references
to instrument functions. Empty loops remain present. Valve, actuator and
other non-instrument memberships require the companion JSON. Inspect
`losses` before sharing standalone files. The diagnostic subset from
`review_dexpi` omits loops entirely. See the [external edit tests](loop-exchange.md).

## Reopening a pair

Keep `drawing.dxf.json` beside `drawing.dxf` and
`drawing.dexpi.xml.json` beside `drawing.dexpi.xml`. Each companion contains
the **complete plant**, including metadata and history. Treat it as sensitive
whenever the model is sensitive. Reopening restores this JSON after checking
the native file digest, its embedded model fingerprint and drawing integrity.
DXF is reread with ezdxf. The reader compares block identities, tags,
placements, polylines, line references, versioned bindings and label text. For XML the reader
regenerates the conceptual projection and compares its bytes.

Use these pairs only with trusted local data. The fingerprints detect accidental
changes and do not authenticate the producer. The reader caps the primary file
at 128 MiB and its companion at 64 MiB. Missing companions, arbitrary third-party
files and native resaves are unsupported. Even a formatting-only change can
raise `CONFLICT`. To continue editing, reopen the original pair, apply
`Drawing.edit` and export a new pair. Native CAD edits cannot be merged in this
release.

## What each projection carries

- **DXF R2013** uses unitless, Y-up coordinates. Every part, including a
  nozzle, becomes an axis-aligned rectangular block with a visible TAG and
  hidden ID. Missing dimensions default to 16 sheet units. Each external
  connection becomes a polyline with Semdio XDATA for ID, endpoints and
  group, plus text at the start. A direct connection whose endpoints
  coincide uses a POINT with the same XDATA fields and a tag. It has no
  line length or direction. The returned limitations include the count.
  A CAD viewer may hide points depending on its display settings. Nozzle mounts are excluded. Symbol artwork,
  rotation and the full process model require the JSON companion.
- **Experimental DEXPI XML** uses the Core and Plant import URIs for 2.0.1.
  The conceptual projection nests named nozzles under equipment, groups pipe
  segments by stream, references endpoint items and nodes and places each
  valve on its first connected segment. Instruments map to generic process
  instrumentation functions. The supported equipment kinds are tank,
  centrifugal pump, horizontal and vertical vessel, filter and heat exchanger.
  Supported valve kinds are gate, ball, check, globe, butterfly and control.
  Explicit couplings and reducers in the fitting group map to piping items.
  [Flow elements](loop-exchange.md#a-physical-flow-element-and-a-loop)
  require an explicit FE function. An orifice loses its subtype.
  Unclassified boundaries and junctions remain unsupported. A junction
  inferred from line geometry alone does not establish a physical tee.
  Unsupported kinds, isolated inline items, signals and endpoints other than
  valves, supported fittings and nozzles raise `DEXPI_UNSUPPORTED`. The error
  gives counts by object class, connection mode and endpoint category.
  Counts can overlap and should not be summed as distinct failed objects. Sheet geometry, route changes,
  named port semantics, original identifiers and advanced properties are
  recovered from the companion. This profile has no diagram layer, schema
  certification or verified third-party interoperability.
- **SVG** shows schematic rectangles, tag text and connection vertices in
  sheet coordinates. Labels can overlap. This preview omits detailed glyphs,
  rotation, annotation layout and engineering properties.
- **CSV** writes UTF-8 `objects.csv` with IDs, categories, owner IDs, nozzle
  names, positions, kind_status and review_note, and `connections.csv` with endpoint IDs, port names,
  stream IDs, tags, modes and JSON vertex arrays. It excludes mount links.
  Strings beginning with spreadsheet formula characters after whitespace
  receive an apostrophe prefix. The tables omit geometry details, auxiliary
  annotations and history. SVG and CSV are export-only.

## Additional XML tools

Use the opt-in [Proteus export and standalone XML review](interop.md) for a bounded 4.1.1 projection or the [4.1 profile](proteus-schema.md), or for inspection of a third-party sheet. The default export set and the integrity requirements for reopening a complete Semdio drawing are unchanged.

### Internal and derived labels

In the development tree, the final `objects.csv` column `tag_origin`
distinguishes model labels from observed nozzle tags. The raw tag column
retains computed names so that consumers can join an older table by the
same identifiers. Prefer the object ID for joins. Use the
[Sheet register](../experiments/REGISTERS.md#distinguish-a-label-from-its-evidence)
for a list that withholds unresolved items. A declared or source label
does not certify the type or the connection.

The DEXPI 2.0.1 writer omits tag properties for objects explicitly marked
untagged. It omits the nozzle subtag for generated contacts, placeholder
names and observed contacts without a matching full source tag. The
objects and their references stay in the model. The loss report identifies
the omitted fields. A native Drawing nozzle with a declared name and no
observation marker still exports its subtag. Separate source review notes
require the JSON and can coexist with a DEXPI label.

An unchanged XML and JSON pair from the previous writer can still reopen
when its bytes match the old projection exactly. Semdio warns when that
projection used internal labels. Export again to apply the new rules.
Changing the XML label independently still raises a conflict.
