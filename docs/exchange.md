# Python drawing exchange

Use `semdio.exchange` on a validated single-sheet `Drawing`. Install the
`exchange` extra for DXF. The other three projections use the standard library.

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

## Reopening a pair

Keep `drawing.dxf.json` beside `drawing.dxf` and
`drawing.dexpi.xml.json` beside `drawing.dexpi.xml`. Each companion contains
the **complete plant**, including metadata and history. Treat it as sensitive
whenever the model is sensitive. Reopening restores this JSON after checking
the native file digest, its embedded model fingerprint and drawing integrity.
DXF is reread with ezdxf. The reader compares block identities, tags,
placements, polylines, line references and label text. For XML the reader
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
  rotation, process relationships and ownership require the JSON model.
- **Experimental DEXPI XML** uses the Core and Plant import URIs for 2.0.1.
  The conceptual projection nests named nozzles under equipment, groups pipe
  segments by stream, references endpoint items and nodes and places each
  valve on its first connected segment. Instruments map to generic process
  instrumentation functions. The supported equipment kinds are tank,
  centrifugal pump, horizontal and vertical vessel, filter and heat exchanger.
  Supported valve kinds are gate, ball, check, globe, butterfly and control.
  Explicit couplings and reducers in the fitting group map to piping items.
  Strict export rejects boundaries and junctions. See the explicit open-end option below. A junction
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
  rotation, annotation layout and model semantics.
- **CSV** writes UTF-8 `objects.csv` with IDs, categories, owner IDs, nozzle
  names, positions, kind_status and review_note, and `connections.csv` with endpoint IDs, port names,
  stream IDs, tags, modes and JSON vertex arrays. It excludes mount links.
  Strings beginning with spreadsheet formula characters after whitespace
  receive an apostrophe prefix. The tables omit geometry details, auxiliary
  annotations and history. SVG and CSV are export-only.

## Additional XML tools

Use the opt-in [Proteus export and standalone XML review](interop.md) for a bounded 4.1.1 projection, or for inspection of a third-party sheet. The default export set and the integrity requirements for reopening a complete Semdio drawing are unchanged.

## Check XML losses before writing

```python
from semdio.exchange import export_drawing, review_exchange

report = review_exchange(drawing, "dexpi")
print(report["blocked_parts"], report["blocked_connections"])
print(report["part_losses"], report["connection_risks"])
```

The preflight runs locally. It uses the Rust topology checks when the matching
extension is installed. The Python fallback accepts the same records.
`can_project` covers the mapping rules. File integrity, schema and independent
reader checks remain separate. Inspect `outside_profile`, `asset_risks` and
`omitted_signals` even when mapping succeeds. Multiple reasons can apply to
one object. The returned export report includes the preflight under
`projections` for each requested XML format.

Strict export rejects off-page boundaries by default. If the recipient
accepts open segments, explicitly opt in for that revision.

```python
preview = review_exchange(drawing, "dexpi", open_boundaries=True)
print(preview["open_ends"])
if preview["can_project"]:
    result = export_drawing(drawing, "handoff", "dexpi", open_boundaries=True)
    print(result["projections"]["dexpi"]["xml_sha256"])
```

This option keeps the pipe segment and omits its boundary object and the
corresponding endpoint references. It requires a single incident pipe with
a nozzle, valve or fitting at the other end. Unsupported classes, signals
and ambiguous junctions still block export. No flow direction or physical
coupling is inferred. See the [DEXPI segment references](https://dexpi.org/specification/2.0.1/html/models/Plant/Piping/PipingNetworkSegment.html),
[off-page connector classes](https://dexpi.org/specification/2.0.1/html/models/Plant/Piping/PipeOffPageConnector.html)
and the [Proteus Connection attributes](https://github.com/ProteusXML/proteusxml/blob/master/ProteusPIDSchema%204.1.1%20release%20candidate%201.xsd#L911-L928).

When an end is omitted, keep the generated `drawing.dexpi.audit.json` or
`drawing.proteus.audit.json` with the XML. Each entry in `open_ends` names
the original boundary ID, segment and side. The report records the source
and XML digests. A subsequent export to the same folder refreshes an
existing audit for that format. The standalone XML reader reports the
open end as unresolved. Only the DEXPI companion restores the complete
original model. Keep the original Semdio file for Proteus.

For a conservative subset of a drawing with other blockers, use the
[diagnostic DEXPI export](dexpi_review.md). The audit lists
`included_part_losses` even for retained objects.
