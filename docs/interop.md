# Review P&ID XML and verify changes

This local candidate adds XML document tools to the RC.3 API. Install from this checkout with `python -m pip install "./python[exchange,schema]"`. The published alpha has no XML importer.

## Inspect a drawing without a companion JSON

```sh
python -m semdio.xml_review reference.xml review.html
```

Open the new HTML file locally. Filter by ID or tag, select a symbol or issue, follow references and inspect the corresponding XML. The generated file embeds the entire source, including any sensitive data. Share it only where the original is allowed. Existing files are never overwritten. Use trusted UTF-8 inputs up to 32 MiB.

```python
from pathlib import Path
from semdio.native_xml import inspect_xml, retag_xml, validate_dexpi_schema
from semdio.xml_graphics import render_svg

source = Path("reference.xml")
audit = inspect_xml(source)
print(audit["profile"], audit["segments"], audit["issues"])
patched = retag_xml(source.read_bytes(), "CentrifugalPump1", "P4711", "P9999")
validate_dexpi_schema(patched, "DEXPI_XML_Schema.xsd")
svg, warnings = render_svg(patched)
print(warnings)
with Path("revised.svg").open("x", encoding="utf-8") as output:
    output.write(svg)
target = Path("revised.xml")
with target.open("xb") as output:
    output.write(patched)
assert inspect_xml(target)["segments"] == audit["segments"]
```

Use the [reference sheet](https://dexpi.org/specification/2.0.1/html/_static/reference_pid.xml) and [official XSD](https://dexpi.org/specification/2.0.1/html/_static/DEXPI_XML_Schema.xsd) for this example. The validator checks the XSD digest before loading it. It requires the optional schema extra. XML input may not declare a DTD.

## Change multiple tags together

Use `retag_many_xml` to make one revision of a supported XML document.
Each triple contains the stable object ID, its current tag and the new
tag. All edits refer to the same input. You can swap names without a
temporary tag. For example, on the public DEXPI reference drawing:

```python
from pathlib import Path
from semdio.native_xml import retag_many_xml

raw = Path("reference_pid.xml").read_bytes()
edits = [
    ("CentrifugalPump1", "P4711", "P4712"),
    ("ReciprocatingPump1", "P4712", "P4711"),
]
updated = retag_many_xml(raw, edits)
with Path("pumps-revised.xml").open("xb") as out:
    out.write(updated)
```

A stale value, a repeated target ID, a conflicting final name or an
unsupported binding raises `ValueError` before any output bytes are
returned. The caller controls file writes. Name checks follow the same
scope as single edits. Proteus checks the element type, while DEXPI
checks each edited field name across objects. Objects without IDs still
reserve their tags. Proteus checks both the displayed TagName attribute
and supported generic assignments. A DEXPI group with several owners
cannot identify which owner supplies a matching typed label. Semdio
rejects that edit regardless of reference order. Existing unrelated
duplicates remain untouched. Sequence-only restrictions and unbound label limits
still apply. See the [batch checks and timings](agent-batch-tags.md).

For a Proteus drawing returned as DEXPI 2.0.1, [review line changes](proteus-pairs.md#review-a-returned-line-register)
against the original before applying them. External serialization can
preserve line numbers while dropping labels or their bindings.

## Support boundaries

- **DEXPI 2.0.1** requires Core and Plant imports with the corresponding prefixes and a PlantModel. Edit equipment TagName, OperatedValve PipingComponentName or PipingNetworkSystem LineNumber with an expected value. Conceptual VenturiTube and FlowMeasuringElement items also support PipingComponentNumber edits. An associated representation group with text blocks that edit to avoid leaving stale labels. See [flow elements](loop-exchange.md#a-physical-flow-element-and-a-loop). Structured numbers can change while preserving separators, prefix and suffix. The editor updates supported single-attribute labels and exact, unique literals in typed tag, equipment bar, valve and line labels. A single empty template fragment can occur after [external conversion](interop-preview.md#editing-after-external-conversion). For these literals Semdio infers the binding from the enclosing owner and current value. Review the inference before use. Unsupported bindings may reject an edit. Check unbound text and vendor-specific annotations separately. Changes are byte patches to the original XML. Use this workflow on independent documents. A document edit cannot refresh an existing Semdio exchange fingerprint.
- **Proteus 4.0.1** supports a [graphics-only SVG preview](proteus-visual.md). Inspection, native editing and export for this version are outside the supported scope.
- **Proteus 4.1 and 4.1.1** support native inspection, offline review and
  `retag_xml` for equipment, inline components and piping systems. Simple
  bound references to TagName, PipingComponentName and LineNumber are
  synchronized, including the AssignmentClass forms. [Compound line labels](proteus-pairs.md#compound-line-labels) with one
  LineNumber binding and verifiable surrounding fields are supported.
  Unbound text and other composite templates remain outside the profile. To project Semdio JSON use `export_drawing(drawing, folder, formats="proteus")` from `semdio.exchange`. The default is 4.1.1. Pass `proteus_version="4.1"` to target the [validated 4.1 subset](proteus-schema.md). Each sheet unit is interpreted as one mm and Y is inverted. Output includes supported equipment, owned nozzles, valves, fittings, network systems, segments, centerlines and indexed connection points. Unhandled items and signals reject the projection. History, symbol art, rotation and engineering properties do not round-trip. The exporter does not modify an imported Proteus file.
- **Inspection** indexes XML IDs, enclosing IDs, display tags, local references and explicit segment boundaries. DEXPI references, number syntax and selected Proteus geometry and node fields are checked. An open boundary may be intentional. These checks cannot infer actual plant connectivity or convert arbitrary XML into an editable Semdio Drawing.
- **Graphics** covers single-sheet primitives, labels, symbol instances and connectors. Fonts, line styles, fills, clipping and unsupported extensions may differ. A sheet without geometry remains searchable in the review page. SVG export requires geometry.
- **DXF** uses the [existing trusted drawing pair](cad_review.md). To propose a line rename, use `propose_edits(original, edited, review_line_tags=True)`. All segment labels in the group must agree. Review the returned commands before committing them to a Session. Endpoint changes drawn directly in CAD remain unsupported.

## Reproduce the comparison

Run `python -m unittest discover -s tests` and `python tools/check_xml.py SAMPLES PROTEUS`. The checker reads existing local files and never downloads data. Keep external samples outside the source distribution.

- SAMPLES contains the official files above as official_reference_pid.xml and DEXPI_XML_Schema.xsd, plus [a HAZOP sheet](https://github.com/ChemE-as-Code/core/blob/0ba1775ebd9c719a157ad099b34537db4995afc2/examples/safety-hazop/pid/P-01.xml) as cheme_hazop_P-01.xml and [a nozzle layout](https://github.com/ChemE-as-Code/core/blob/0ba1775ebd9c719a157ad099b34537db4995afc2/tests/data/layout_nozzles.xml) as cheme_layout_nozzles.xml. The layout has an invalid model name under the official schema before and after editing. The checker expects that known failure.
- PROTEUS contains [five training samples](https://github.com/process-intelligence-research/pyDEXPI/tree/802b8d812734e97f1dc9c41ee174acdf0753ff6e/data/dexpi_training_test_cases) C01, C02, C03, E01 and E02. E01 and E02 contain no drawing geometry.
- The [Proteus schema repository](https://github.com/ProteusXML/proteusxml) lists a 4.1.1 release candidate. Its duplicate Symbol declaration prevented strict XSD compilation in our tests. Two strict validators accepted the tested 4.1 subset. The 4.1.1 and 4.2 schemas could not be compiled by those validators. Third-party CAD interchange and standard certification remain unverified.
