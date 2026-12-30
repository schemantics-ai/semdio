# Testing Proteus schema versions

Choose the XML version required by the receiving application. Semdio's
default Proteus output remains 4.1.1. A separate 4.1 export is available for
the [strict schema check](../tools/check_proteus_schema.py).

```python
from semdio.exchange import export_drawing

report = export_drawing(drawing, folder, formats="proteus", proteus_version="4.1")
```

## What passed

Both lxml 6.2.1 with libxml2 2.14.6 and xmlschema 4.3.2 validated
**144 Proteus 4.1 documents** against the original Proteus 4.1 XSD. The
[synthetic exchange matrix](interop-preview.md) combines six equipment
kinds with eight inline kinds on one two-segment topology. Each pair was
exported before and after a move and three renames using
`export_drawing(..., formats="proteus", proteus_version="4.1")`.
For the third revision Semdio's `retag_xml` changes the inline name and
the piping network's line number directly in the exported XML. All 48
reversals of these paired edits restored the original bytes.

The probe also checks the moved nozzle's coordinates, Semdio's reference audit, and pyDEXPI
2.3.0's reading of names, types, connections and 12 stable IDs.
The reader's warning about legacy Proteus support is expected. Other
diagnostics fail the probe.

Both validators rejected a default 4.1.1 export checked against the 4.1
schema, a missing originating system and a zero connection index. Both
accepted a positive index of 999 for a nonexistent port. Semdio's separate
semantic audit detected that failure.

These results apply to the tested export subset. A schema pass cannot
establish graphical accuracy, preservation of unmapped fields or
interoperability with a particular plant design application.

## Upstream files

The [ProteusXML release repository](https://github.com/ProteusXML/proteusxml/tree/d00e5b55f6720aa7b47501c61fd62675c4538a8d)
publishes the following files at the pinned revision. Its 4.1.1 file is
labelled as a release candidate. The two validators received identical
upstream bytes, verified by SHA-256 before compilation.

| Schema file | Result with both strict XSD 1.0 validators |
| --- | --- |
| [4.1](https://github.com/ProteusXML/proteusxml/blob/d00e5b55f6720aa7b47501c61fd62675c4538a8d/ProteusPIDSchema%204.1.xsd) | Compiled and validated the 4.1 fixtures above. |
| [4.1.1 RC1](https://github.com/ProteusXML/proteusxml/blob/d00e5b55f6720aa7b47501c61fd62675c4538a8d/ProteusPIDSchema%204.1.1%20release%20candidate%201.xsd) | Failed to compile. libxml2 identified line 2078. |
| [4.2](https://github.com/ProteusXML/proteusxml/blob/d00e5b55f6720aa7b47501c61fd62675c4538a8d/ProteusPIDSchema%204.2.xsd) | Failed to compile. libxml2 identified line 2088. |
| [4.0.1](https://github.com/ProteusXML/proteusxml/blob/d00e5b55f6720aa7b47501c61fd62675c4538a8d/ProteusPIDSchema%204.0.1.xsd) | Compiled and rejected the 4.1.1 fixture. No 4.0.1 export tested. |

For both compilation failures xmlschema reported overlapping `Symbol`
particles. Validation stopped before checking a document. A successful
4.1 test provides no strict conformance result for either affected schema.

## Reproduce locally

From the checkout root, save the unmodified public files outside the source
tree. The first download suffices for the 4.1 gate. The remaining downloads
are required only for the separate `--audit` comparison.

```sh
schemas=$(mktemp -d)
base=https://raw.githubusercontent.com/ProteusXML/proteusxml/d00e5b55f6720aa7b47501c61fd62675c4538a8d
curl -fsSL "$base/ProteusPIDSchema%204.1.xsd" -o "$schemas/4.1.xsd"
curl -fsSL "$base/ProteusPIDSchema%204.0.1.xsd" -o "$schemas/4.0.1.xsd"
curl -fsSL "$base/ProteusPIDSchema%204.1.1%20release%20candidate%201.xsd" -o "$schemas/4.1.1.xsd"
curl -fsSL "$base/ProteusPIDSchema%204.2.xsd" -o "$schemas/4.2.xsd"
PYTHONPATH=python uv run --no-project --python 3.12 \
  --with pydexpi==2.3.0 --with lxml==6.2.1 --with xmlschema==4.3.2 \
  python tools/check_proteus_schema.py --schema-dir "$schemas" --audit
```

The command fails if a required file has the wrong digest, a positive 4.1
case fails or a negative control escapes detection. The optional audit
reports the other versions' compilation results separately.
