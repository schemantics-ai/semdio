# Control loops in DEXPI 2.0.1

A Semdio control loop has a stable ID, an optional tag and a set of members.
The standalone DEXPI projection preserves instrument membership. Keep the
Semdio JSON companion when a valve or other equipment belongs to the loop.

## A physical flow element and a loop

A pipe can pass through a flow element. The loop can refer to a process
function that senses at that element. Model the function and the sensing
link only when the source records them. This small example uses a venturi
with two pipe connections and an explicit indicator.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from semdio import Drawing
from semdio.exchange import export_drawing, open_drawing

d = Drawing.create("Flow example")
for uid, x, side in (("a", 100, 1), ("b", 500, -1)):
    d.add(uid, f"T-{x}", "tank", x, 100, "equipment", width=80, height=100)
    d.nozzle("n" + uid, uid, "N1", [40 * side, 0], side < 0)

d.add("fe", "FE-12", "venturi", 300, 100, "fitting", function="FE")
d.connect("feed", "na", "fe", "s", "Feed")
d.connect("out", "fe", "nb", "s", "Feed")
d.add("fi", "12", "process_function", 300, 40, "instrument")
d = d.transaction([
    {"op": "define_loop", "id": "loop", "value": "F-12"},
    {"op": "set_loops", "id": "fi", "value": ["loop"]},
])
d = d.with_instrumentation(
    functions={"fi": {"location": "Field", "category": "F", "functions": "I"}},
    generators={"g": {"function": "fi", "number": "G-12", "sensing": "fe"}},
    signals={"measure": {"source": "g", "target": "fi"}},
)
with TemporaryDirectory() as folder:
    result = export_drawing(d, folder, formats=["dexpi", "csv", "loops"])
    print(result["losses"]["dexpi"])
    reopened = open_drawing(Path(folder) / "drawing.dexpi.xml")
    assert reopened.control_paths()[0]["inputs"][0]["sensing"] == "fe"
    assert reopened.loop_records()[0]["members"] == ["fi"]
```

The example reopens the XML with its matching JSON. For a standalone test,
[check_reader.py](../tools/check_reader.py) reads and edits the XML with
pyDEXPI, then checks the pipe sockets, sensing reference and loop again.

| Explicit input | Standalone DEXPI 2.0.1 output |
| --- | --- |
| Connected venturi with FE function | [VenturiTube](https://dexpi.org/wp-content/uploads/2026/09/DEXPI_Specification_2.0.1.pdf#page=413) |
| Connected orifice with FE function | [FlowMeasuringElement](https://dexpi.org/wp-content/uploads/2026/09/DEXPI_Specification_2.0.1.pdf#page=323). The orifice subtype requires JSON. A restriction duty cannot be inferred. |
| Physical tag | [PipingComponentNumber](https://dexpi.org/wp-content/uploads/2026/09/DEXPI_Specification_2.0.1.pdf#page=333). A conflicting component number stops export. |
| Generator sensing at the fitting | [SensingLocation](https://dexpi.org/wp-content/uploads/2026/09/DEXPI_Specification_2.0.1.pdf#page=286) points to that physical item. |
| Loop membership on the physical fitting | Preserved in Semdio JSON and CSV. The standalone [loop references](https://dexpi.org/wp-content/uploads/2026/09/DEXPI_Specification_2.0.1.pdf#page=258) carry process functions only. |

Review the loss report for the original FE field, a component-level
`PipingClassCode`, physical membership, drawing geometry and subtype.
No process function is created from a tag or physical membership.
An isolated fitting or an orifice or venturi without explicit FE function
raises `DEXPI_UNSUPPORTED`. This mapping applies only to DEXPI 2.0.1.

## What crosses the boundary

| Semdio | DEXPI XML |
| --- | --- |
| Loop ID `F` | Object ID `loop_id_46` under `PlantModel.InstrumentationLoopFunctions`. The suffix encodes the UTF-8 ID in hexadecimal. |
| Loop tag | `InstrumentationLoopFunctionNumber`. An unresolved number is omitted. |
| Instrument IDs in a loop | Local references to the corresponding process instrumentation functions. An empty loop has no member references. |
| Instrument tag | `ProcessInstrumentationFunctionNumber`. Renaming it preserves the function ID and its loop references. |

For example, a flow transmitter and a positioner with Semdio IDs `ft` and
`fy` share a loop. The two function objects are defined elsewhere in the model.

```xml
<Components property="InstrumentationLoopFunctions">
  <Object type="Plant/Instrumentation.InstrumentationLoopFunction" id="loop_id_46">
    <Data property="InstrumentationLoopFunctionNumber"><String>FIC-101</String></Data>
    <References property="ProcessInstrumentationFunctions" objects="#id_6674 #id_6679" />
  </Object>
</Components>
```

A valve can stay connected in the piping network while its membership in
this loop is absent from the standalone XML. Semdio reports the affected
loop and member in `report["losses"]["dexpi"]`. Choose
`reject_known_losses=True` to prevent publication when a known loss matters.
The current projection also collapses instrument subtypes to generic
functions. It does not reconstruct control logic or transfer actuators.
The mapping described here applies to DEXPI 2.0.1 only.

## Reproduce the checks

Run the [loop probe](../tools/check_loop_exchange.py) from the checkout
with a local copy of the [pinned DEXPI 2.0.1 schema](https://dexpi.org/specification/2.0.1/html/_static/DEXPI_XML_Schema.xsd).

```sh
PYTHONPATH=python uv run --no-project --python 3.12 --with pydexpi==2.3.0 \
  python tools/check_loop_exchange.py --dexpi "$DEXPI_XSD"
```

Omit `--dexpi` to run the semantic checks without schema validation.
The synthetic fixture covers legacy membership without a registry, a named
loop, an unresolved loop, an empty loop, shared membership, a renamed
instrument and a membership change. pyDEXPI reads only XML bytes, renames
the loop, adds an instrument and writes new XML. Both readers recover the
expected IDs, numbers and memberships. Each Semdio export also passes
a separate check of exact recovery using its unmodified companion.

All four valid files and all three deliberately damaged variants passed
the pinned XSD. The semantic checks distinguished them.

| Defect | Semdio inspection | pyDEXPI 2.3.0 |
| --- | --- | --- |
| Valve used as a function | `wrong_loop_member_type` | Reports an error and drops the reference list in this fixture |
| Missing member | `dangling_reference` | Reports an error |
| Same function included twice | `duplicate_loop_member` | Retains both references. The probe checks uniqueness separately. |

These results cover a synthetic piping network and the named edits.
Inspecting returned XML does not reconstitute a full editable drawing
or recover relationships that the original standalone export omitted.
