# Model coverage and limits

This matrix covers the development tree. Each row names a concrete operation.
A test establishes behavior for its fixtures. It cannot establish that an
upstream reader found every component on a scan.

## Reference questions

| Public reference | Question for Semdio |
| --- | --- |
| [DEXPI 2.0.1 reference drawing](https://dexpi.org/specification/2.0.1/html/_static/reference_pid.xml) | Do equipment references and associated labels agree after a tag edit? |
| [Autodesk Plant 3D and P&ID API](https://aps.autodesk.com/developer/overview/autocad-plant-3d-and-pid) | Can an application manipulate a component and its attachments as identifiable objects? |
| [pnb PID Verificator and Toolbox](https://www.plants-and-bytes.de/en/p-id-and-dexpi) | Can a reviewer see both the conceptual data and its graphical representation? |
| [CADMATIC object mapping](https://docs.cadmatic.com/plant/2026H1/Content/Diagram/Interfaces/objects_from_to_file.htm) | Can a caller distinguish an explicit mapping from an inferred symbol? |

These are design references. No vendor API compatibility is implied. The pnb
Verificator example targets DEXPI 1.3. It provides no evidence of 2.0.1 support.

## Current evidence

The [industrial inventory](industrial-coverage.md) checks every explicit
conceptual ID in one public DEXPI drawing. It reports native indexing,
partial projection, editable records and tested values separately.


| Capability | What the check establishes | Boundary | Check |
| --- | --- | --- | --- |
| Object identity | Change tags while retaining references | Single sheet in the shared engines | [Edit parity](../tests/test_parity.py) |
| Equipment and nozzles | Move an owner, slide a nozzle and reject conflicts | Attachment is distinct from a pipe | [Validation](../tests/test_validation_editable.py) |
| Ports and pipe segments | Reconnect, split, branch and regroup by stable ID | A crossing alone creates no junction | [Edit parity](../tests/test_parity.py) |
| Pipe and signal paths | Trace physical adjacency separately | No flow calculation or valve-state simulation | [Tracing](../tests/test_trace.py) |
| Mounted valve actuators | Edit a mount, move the valve and retain the actuator tag, owner and signal endpoint | Sheet offsets only. No mechanical simulation. | [Assembly parity](../tests/test_parity.py) and [DXF](../experiments/test_cli.py) |
| Positioners and loops | Retain the valve reference on rename and reject invalid targets and duplicate memberships | No mechanical constraints or control logic | [Control relationships](../tests/test_parity.py) |
| Control loop register | Rename a loop, edit membership, extract members and reject deletion while in use | Cross-sheet associations require Python and explicit evidence. Null tags require review. | [Command parity](../tests/test_parity.py) and [CSV](../tests/test_exchange_rc.py) |
| Owned annotations | Translate a bubble with its owner or attach a tag to a fraction of a pipe route | Fixed labels stay on the sheet. Splitting keeps the original segment ID. | [Annotation checks](../experiments/test_dense.py) |
| Instrument fields | Bind field placement to an object and preserve it through a rename | Optional positions indexed by field order | [Python and Rust](../tests/test_parity.py) |
| Equipment across sheets | Link occurrences and confirm off-page references | Python project API | [Project](../tests/test_project.py) |
| Unknown identity | Keep temporary IDs and unbound labels in review | Requires evidence to confirm | [Review](../tests/test_review.py) |
| Failed edits and writes | Protect previous state, redo history and published files | See filesystem assumptions in [reliability](reliability.md) | [Failure injection](../tests/test_reliability.py) |
| Custom geometry | Move an outline and reuse symbol blocks | Experimental DXF, SVG curves use chords | [Export](../experiments/test_export.py) |
| Original artwork | Identify custom, outline and schematic sources, reject implicit fallback on request | Origin alone says nothing about visual accuracy | [Export](../experiments/test_export.py) |
| Field labels | Reopen an edited drawing without stale matched text | Free captions and arrowheads remain independent | [Label tests](../experiments/test_export.py) |
| Standalone XML | Inspect and reverse selected tag edits | Supported versions and object types only | [XML probes](../tools/check_xml.py) |
| Extension fields | Inventory keys that need review and recover exact JSON with companions | No universal standalone mapping | [Exchange](../tests/test_exchange_rc.py) |

## Gaps to keep visible

- A mounted actuator has a valve owner. Its operating principle, declared fail action,
  travel limits and mechanical feasibility still require engineering review.
  Both XML writers reject the actuator when they cannot represent it.
- An instrument tag and a signal edge do not establish loop membership or
  control logic. Avoid deriving those relationships from text alone.
- A project link carries evidence. It does not imply that two off-page
  connectors are a confirmed pair unless the link is confirmed.
- Text near an instrument can belong to another object. Review inferred
  matches before committing them. Arbitrary leaders, notes and title blocks
  have no general persistent ownership contract.
- Extension data can survive JSON round trips without a typed interpretation.
  Retain the original source. The export review is a conservative inventory,
  not a field-by-field certification of a third-party format.

## Control relationships

```python
from semdio import Drawing

d = Drawing.create("Flow control")
d.add("v", "FV-1", "control_valve", 200, 100, "valve", loopIds=["F-1"])
d.add("p", "FY-1", "positioner", 200, 60, "instrument",
      positionsValve="v", loopIds=["F-1"])
d.validate()
changed, _ = d.edit("rename", "v", "FV-101")
assert changed.parts["p"]["positionsValve"] == "v"
assert changed.connections() == []
```

A positioner in the instrument group can name one valve by object ID.
Several positioners can reference the same valve. Their sheet placements
are independent. The relationship creates no pipe or signal line.
An instrument, control, actuator or valve can declare one or more distinct loop IDs.
An orifice or venturi with drawing group `fitting` and an explicit `function` of
`FE` may also participate. This retains its physical pipe ports. A printed FE
tag alone does not grant loop membership. See the [exchange limits](loop-exchange.md).
IDs are case-sensitive and use ASCII letters, digits, underscores, dots
and hyphens. Omit `loopIds` if membership is unknown. Membership groups
records by ID without asserting that the loop is complete or functional.
Neither relationship requires a tag naming convention. Keep the JSON
when exchanging these records with other tools.

### Document properties

```python
from semdio import Drawing

sheet = Drawing.create("Feed sheet")
sheet.add("tank", "T-007A", "tank", 100, 100, "equipment", width=80, height=100)
sheet = sheet.with_document(
    "meta_1",
    {"ProjectName": "North", "DrawingSubTitle": {"en": "Feed", "ko": "공급"},
     "BlockName": None, "TotalNumberOfSheets": 1},
    {"tank": ["T-", "007", "A"]},
    model_id="model_1",
)
edited, _ = sheet.edit("rename", "tank", "T-012A")
assert edited.plant["document"]["tagParts"]["tank"] == ["T-", "012", "A"]
```

`with_document` replaces the entire document on a copy. A missing property,
an explicit undefined value (`None`) and an empty string remain distinct.
The [field list](../python/semdio/_document.py) accepts two-letter lowercase
language codes for translated fields and the classification
`ConfidentialInformation`. DEXPI uses the declared project name. When the
local drawing name differs, the projection report flags `/name`. Other
standalone formats flag `/document` for recovery from Semdio JSON.

Equipment tag components concatenate exactly. Renaming keeps the declared
prefix and suffix and changes the nonempty middle string. A change of
boundaries requires a new declaration. The standalone native XML retag
operation is more restrictive and accepts numeric sequence edits only.
This API does not update literal title block text in a source graphic.

### Instrumentation paths

The [pressure control fixture](../tests/test_instrumentation.py) uses
`with_instrumentation` to bind a sensing point and an actuator to a
process function through explicit signals. Run this from the checkout
with `PYTHONPATH=python:tests:.` in a development environment.

```python
from test_instrumentation import example

d = example()
changed = d.transaction([
    {"op": "retarget_sensor", "id": "sensor", "value": "n"},
    {"op": "set_fail_action", "id": "system", "value": "FailOpen"},
])
path, = changed.control_paths()
assert path["inputs"][0]["sensing"] == "n"
assert path["outputs"][0]["valve"] == "v"
assert path["outputs"][0]["fail"] == "FailOpen"
```

This profile supports field and central locations and open or closed
failure positions. A displayed valve state must agree with the declared
failure position. Changing it through the system updates an existing
state label. Missing input or output signals stay absent. Paths describe
references only and imply neither wire geometry nor control logic.
External readers can replace anonymous identities, so compare the
operated valve reference through its parent.

### Mounted actuator

Continue the example above with a distinct, tagged drive and a signal.

```python
changed.actuator("a", "v", "AY-1", [0, -30], loopIds=["F-1"])
changed.connect("wire", "p", "a", "sig", "Command", mode="signal")
moved, _ = changed.edit("move", "v", [260, 140])
assert moved.position("a") == moved.route("wire")[-1] == [260, 110]
adjusted, _ = moved.edit("mount_offset", "a", [0, -40])
assert adjusted.route("wire")[-1] == [260, 100]
assert adjusted.parts["a"]["tag"] == "AY-1"
```

Each actuator has one valve owner. A valve may have several drives. The
offset is measured in sheet axes. Moving the owner translates all drives.
Use `mount_offset` to change one drive's attachment. A direct drive move
fails. Valve rename and replacement preserve the drive's ID and tag.
Only signal lines may terminate at an actuator. Mechanical ownership
does not add a line, and a positioner reference does not imply a signal.

CSV includes the owner. The experimental DXF writer stores it with the
block reference and checks it on readback through the CLI. The fallback
symbol draws a stem to the valve. Custom artwork supplies its own stem.
Keep the original JSON to reconstruct the full assembly. Standalone DEXPI
and Proteus exports reject this assembly in the current exchange profile.

## Control loop register

The sheet's optional `controlLoops` map stores an ID and a mutable tag.
An object's `loopIds` list is the only source of membership. Objects may
belong to several loops. Each ID must exist in the map once it is present.
A null tag means the ID is known and the name still needs review.

Continue the example above to name the existing loop and change its tag.

```python
named = adjusted.transaction([
    {"op": "define_loop", "id": "F-1", "value": "FC-101"},
    {"op": "define_loop", "id": "S-2", "value": "Safety 2"},
    {"op": "set_loops", "id": "p", "value": ["F-1", "S-2"]},
    {"op": "rename_loop", "id": "F-1", "value": "FC-201"},
])
assert named.loop_records() == [
    {"id": "F-1", "tag": "FC-201", "members": ["a", "p", "v"]},
    {"id": "S-2", "tag": "Safety 2", "members": ["p"]},
]
```

Older sheets with only `loopIds` remain readable. The first `define_loop`
keeps every other existing ID with a null tag. Define at least one loop
before using `set_loops`. Pass an empty list to clear an object's memberships.
`remove_loop` accepts an unused ID. A command that would leave dangling
references fails before replacing the previous revision.

Use the ID to join tables. Loop names may repeat. This register does not
describe controller tuning, signal direction, interlocks or safety logic.
The [exchange guide](exchange.md) covers CSV joins and standalone losses.

## Field placement contract

An object's optional `drawing.fieldLayout` is an array indexed like
`drawing.displayFields`. A slot is `null` for automatic placement or
`[dx, dy, height, angle]`. Offsets are relative to the owning object in
sheet coordinates, with positive Y down. Angles are clockwise degrees in
sheet axes. Positions translate with the owner. They do not rotate with it.
Height must be positive. Each number is finite and has magnitude at most
2⁵³. Missing slots use defaults. Slots beyond the current field count are
retained but draw no text. The displayed strings come only from the fields.

```json
{
  "tag": "PI441",
  "displayFields": ["PI", "441"],
  "fieldLayout": [[0, -7, 7, 0], [0, 7, 7, 0]]
}
```

This fragment belongs inside an object's drawing record. A rename to
`PT442` changes the strings while retaining both placements. See the
[renderer example](../experiments/README.md) for importing existing labels.

## Cross-sheet loops

Use a project ID for reviewed associations. Equal tags alone never join
records. Each sheet retains its local loop ID and its own members.

```python
from semdio import Drawing, Project

def page(title, local):
    drawing = Drawing.create(title)
    drawing.add("ft", "FT-101", "flow_transmitter", 100, 100,
                "instrument", loopIds=[local])
    return drawing.transaction([
        {"op": "define_loop", "id": local, "value": "FC-101"}
    ])

project = Project({"A": page("Feed", "F"), "B": page("Control", "L")})
project.identify_loop("feed", [("A", "F"), ("B", "L")], evidence="Index row 7")
project.rename_loop("feed", "FC-201")
restored = Project.loads(project.dumps())
assert [r["tag"] for r in restored.loop_records()] == ["FC-201", "FC-201"]
```

A project rename validates every affected sheet before committing any change.
An individual sheet edit cannot remove or rename an associated loop.
Use `unlink_loop("feed")` to withdraw the association while keeping both
definitions. Unresolved and unassigned rows remain visible in the register.

Python writes `semdio/project/2` when associations exist. Otherwise it keeps
the original `semdio/project/1` archive. Older readers need an upgrade for
version 2. Single-sheet JSON and the Rust edit contract are unchanged.

## Piping identity

A node identifies a socket on a component. A segment groups physical pipes
within one stream. Bind these IDs once and read the current endpoints after
a move or a reconnect.

```python
from semdio import Drawing

d = Drawing.create("Transfer")
d.add("t", "T-1", "tank", 100, 100, "equipment", width=80, height=100)
d.nozzle("n", "t", "N1", [40, 0])
d.add("v", "HV-1", "gate_valve", 320, 100, "valve")
d.connect("p", "n", "v", "feed", "Supply")
d = d.with_piping_identity(
    nodes={"Node1": {"object": "n", "port": "out"},
           "Node2": {"object": "v", "port": "in"}},
    segments={"Segment1": {"stream": "feed", "lines": ["p"], "sourceCount": 1}},
)
edited, _ = d.edit("move", "t", [120, 100])
assert edited.piping_records() == d.piping_records()
assert edited.piping_records()[0]["sourceNode"] == "Node1"
```

Each socket can have one node ID. Unused nodes are allowed. Each identified
pipe belongs to one segment and requires a known socket at both ends.
Python and Rust reject a reconnect to an unknown socket. A mount or a
signal cannot be a segment member.

Supply the original connection count in `sourceCount` when projecting a
subset. Omitting it declares that the listed pipes are complete. Standalone
DEXPI export rejects a partial segment or a chain whose consecutive pipes
do not meet at the same component. Other projections report omitted IDs.
Keep the Semdio companion and source XML for information outside the projection.

The [reference inventory](industrial-coverage.md) describes the subset.
To check a synthetic chain through a separate reader, run the following
from the repository root. Add `--dexpi PATH_TO_XSD` for schema checks.

```sh
PYTHONPATH=python uv run --no-project --python 3.12 --with pydexpi==2.3.0 \
  python tools/check_piping_exchange.py
```

### Edit and extract piping properties

Continue the example above to add a class and fluid code, change just the
class and extract the updated line list.

```python
rated, _ = edited.edit("update_piping", "Segment1", {
    "PipingClassCode": "C1", "FluidCode": "W"
})
revised, _ = rated.edit("update_piping", "Segment1", {"PipingClassCode": "C2"})
row, = revised.piping_records(include_properties=True)
assert row["segmentProperties"] == {"PipingClassCode": "C2", "FluidCode": "W"}
```

An update targets one node or segment ID. The command merges a nonempty
map and validates the result before the next command runs. A failed
transaction leaves the input unchanged. Returned rows include detached
copies of the segment and both node property maps. Missing maps yield
empty dictionaries. Unused sockets have no pipe row.

The optional `properties` map uses [DEXPI names](industrial-coverage.md).
A DN needs four consistent fields in the same revision. The example below
changes the source node only. Adjacent sizes are never inferred.

```python
sized, _ = revised.edit("update_piping", "Node1", {
    "NominalDiameterNumericalValueRepresentation": "50",
    "NominalDiameterTypeRepresentation": "DN",
    "NominalDiameterRepresentation": "DN 50",
    "NominalDiameterStandard":
        "Plant/Enumerations.NominalDiameterStandardClassification.Din2448ObjectDn50",
})
assert sized.piping_records(include_properties=True)[0]["sourceNodeProperties"][
    "NominalDiameterRepresentation"
] == "DN 50"
```

The supported enumeration subset comes from pyDEXPI 2.3.0. It includes
12 DIN 2448 and 26 ISO 6708 DN entries. Segment codes accept 1 to 128
printable ASCII characters without leading or trailing spaces. Primary
and secondary classification use the full DEXPI enumeration references.
Validation checks representation consistency. Material selection, size
compatibility and design suitability still require engineering review.

The [external probe](../tools/check_piping_exchange.py) distributes the
38 entries over 48 synthetic equipment and inline component pairs. It
checks 25 values per file at export, after a class edit, move and retags,
and after pyDEXPI changes the line number and saves the file. These are
144 documents with one shared topology. The probe does not test every
combination of size and equipment.

### Direct connections and segment boundaries

A terminal blind flange shares a contact point with its valve. The direct
connection is a member of the segment. It has no pipe length. Both engines
move the flange with the valve and reject an independent flange move.

```python
from semdio import Drawing

d = Drawing.create("Terminal connection")
d.add("v", "V-1", "swing_check_valve", 100, 100, "valve", width=40, height=24)
d.add("f", "F-1", "blind_flange", 124, 100, "fitting", width=8, height=24)
d.connect("j", "v", "f", "s", "Feed", start_offset=[20, 0], end_offset=[-4, 0])
d = d.with_piping_identity(
    nodes={"A": {"object": "v", "port": "out"}, "B": {"object": "f", "port": "in"}},
    segments={"S": {"stream": "s", "lines": ["j"], "direct": ["j"], "items": ["v", "f"]}},
)
moved, _ = d.edit("move", "v", [200, 120])
assert moved.position("f") == [224, 120]
assert moved.route("j") == [[220, 120]]
assert moved.piping_records()[0]["direct"]
```

- The `direct` list identifies valve-to-blind-flange joints. A joint must
  have no bends. Endpoint coordinates must agree within 1e-7 sheet units
  on each axis. CSV marks the connection mode as `direct` and DEXPI uses
  `DirectPipingConnection`. A coincident route alone does not imply this type.
- The optional `items` list gives an ordered set of inline objects owned
  by a segment. Once any segment supplies it, every identified valve,
  fitting, junction and resolved boundary must belong to exactly one
  incident segment. Equipment owns its nozzles separately.
- Segment `sourceNode` and `targetNode` default to the first and last
  connection sockets on export. An explicit boundary must belong to the
  same endpoint item. It can name a different socket on that item.
  `piping_records()` returns the connection sockets.
- An off-page boundary requires an explicit `offPage` class and direction.
  With explicit item lists, an unresolved boundary is a local placeholder.
  The DEXPI writer omits its object, node and endpoint references and reports
  the loss. Keep the JSON to resume reviewing the open end.

## Equipment internals and quantities

A process nozzle belongs to its equipment. Its optional chamber reference
identifies which part of that equipment it serves. The following synthetic
fixture edits a limit and moves a tank, then extracts the revised values.

```python
import json
from semdio import Drawing

metre = "Core/PhysicalQuantities.LengthUnit.Metre"
bar = "Core/PhysicalQuantities.PressureGaugeUnit.Bar"
d = Drawing.create("Storage")
d.add("tank", "T-1", "tank", 100, 100, "equipment", width=80, height=100)
d.nozzle("outlet", "tank", "N1", [40, 0])
d = d.with_engineering(
    equipment={"tank": {
        "type": "Tank",
        "properties": {"CylinderLength": {"value": 4, "unit": metre}},
    }},
    internals={"shell": {
        "type": "Chamber", "owner": "tank",
        "properties": {
            "LowerLimitDesignPressure": {"value": -1, "unit": bar},
            "UpperLimitDesignPressure": {"value": 6, "unit": bar},
        },
    }},
    nozzles={"outlet": "shell"},
)
edited = d.transaction([
    {"op": "move", "id": "tank", "value": [130, 100]},
    {"op": "update_engineering", "table": "internals", "id": "shell",
     "value": {"UpperLimitDesignPressure": {"value": 7, "unit": bar}}},
])
reopened = Drawing.from_json(json.dumps(edited.plant))
data = reopened.engineering_records()
assert reopened.position("outlet") == [170, 100]
assert data["nozzles"]["outlet"] == "shell"
assert data["internals"]["shell"]["properties"]["UpperLimitDesignPressure"] == {
    "value": 7, "unit": bar
}
```

`with_engineering` installs a complete registry on a copy. Omitted tables
start empty. Use `update_engineering` to merge a nonempty property patch
into an existing record. Read the detached registry with `engineering_records()`.
Python and Rust reject a command that would invalidate the graph, even if
a later command in the same transaction could repair it.

| Table | Key and value | Constraints |
| --- | --- | --- |
| `equipment` | Drawing ID to type and properties | Tank, centrifugal or reciprocating pump, plate or tubular heat exchanger. Both exchangers share a generic drawing symbol. |
| `internals` | Internal ID to owner, type and properties | Chambers belong to equipment. A tube bundle needs a chamber on the same tubular exchanger. Impellers belong to centrifugal pumps and displacers to reciprocating pumps. |
| `nozzles` | Nozzle ID to chamber ID | The nozzle and chamber must have the same owner. Property updates cannot change ownership. |
| `systems` | Piping stream ID to properties | Fluid, class, DN and insulation. Attachment and signal streams are excluded. |
| `components` | Inline object ID to properties | Codes and insulation depend on component type. The spring-loaded safety valve profile accepts fluid code and high set pressure. |

A quantity is one pair of numeric value and exact DEXPI unit identifier.
The [supported fields](../python/semdio/_engineering.py) use the units
encountered in the [reference drawing](industrial-coverage.md). For example,
pump pressure head uses metres and gauge pressure uses bar. The API does
not convert units. This bounded profile accepts finite magnitudes up to
10¹², allows negative gauge pressures and Celsius temperatures, and rejects
reversed design limits. These checks cannot establish safe operating limits.

Standalone DEXPI includes the typed records and references. Other projections
report omitted engineering records by table and ID. Keep the JSON for
editing. The simplified diagnostic DEXPI subset omits engineering records.
