# Control loops in DEXPI 2.0.1

A Semdio control loop has a stable ID, an optional tag and a set of members.
The standalone DEXPI projection preserves instrument membership. Keep the
Semdio JSON companion when a valve or other equipment belongs to the loop.

Explicit FE orifices and venturis retain their loop IDs in Semdio JSON and
the object and loop CSV files. The current DEXPI 2.0.1 exporter rejects these
fittings with `DEXPI_UNSUPPORTED` before writing XML. A companion cannot
enable an unsupported export.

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
