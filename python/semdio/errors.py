"""Look up the meaning and correction of coded exceptions from the core SDK.

    python -m schemantics.errors STALE_BASE

Validation findings from ``schemantics.check`` carry their own message and fix.
This module covers codes that the core SDK, its CLI and the standards engine raise
as exceptions. Exchange functions of individual standard packs describe their own.
"""

import json
import os
import re
import sys

_TEXT = """
ACTION|Approval or issue has no actor, or the action is unsupported.|Pass 'approve' or 'issue' and a nonblank actor.
DUPLICATE_ID|An object or line already uses this ID.|Choose a new ID or edit the existing record.
INVALID|The model has validation errors, so it cannot be approved.|Run check() and correct every error first.
INVALID_GROUP|A patch names a collection that cannot be edited.|Use objects, lines, streams, refs or sheets.
INVALID_ID|An ID contains unsupported characters.|Use letters, digits, underscores and hyphens.
INVALID_OPERATION|The JSON adapter received an unknown operation.|Use check, diff, patch, apply, registers or build, with matching SDK and CLI versions.
NEEDS_APPROVAL|The current content has no immediately preceding approval.|Approve this exact model, then issue it.
PATCH_REQUIRED|The input is not a patch: it has no base and changes.|Make a patch with sc.patch(p, sc.diff(p, q)) or schemantics diff OLD NEW OUT, and pass that file.
CHANGE_INVALID|A change lacks one of group, id, field, before and after.|Give every change all five keys, as diff() returns them; before is the current value, or null for a new field.
STALE_BASE|The patch was made against a different revision of the plant.|Create the patch again for the current plant: sc.patch(current, request["changes"]), then apply it. If a field changed on both sides, use merge.
STALE_FIELD|A field no longer holds the value the patch expects.|Review the current value and create the patch again.
VERSION|The model version is not supported.|Migrate a version 0 file with the migrate command. Newer versions need a newer SDK.
MIGRATION_LOSS|Rolling back would drop values the older format cannot hold.|Review the reported paths, then pass allow_loss=True or --allow-loss to accept the loss.
MIGRATION_INVALID_SOURCE|The document to migrate is malformed for its version.|Correct the field at the reported JSON path, then migrate again.
MIGRATION_SAME_FILE|A migration would overwrite its own source file.|Write the migrated document to a new path.
PLUGIN_VERSION|A plugin's data format or Semdio JSON version range is not supported.|Upgrade the SDK or the plugin, or migrate the plugin data with schemantics.migrate.
INVALID_PACK|The updated references make the model invalid.|Correct the reference record reported by check().
REVISION_REQUIRED|A reference changed while its revision stayed the same.|Record the new revision of the source.
PROVENANCE_FIELD|A provenance record has a missing, unknown or invalid field.|Pass the fields schemantics.provenance documents: source, outcome, value with unit, evidence keys.
PROVENANCE_REF|A provenance record names a document, asset, object or claim that is not recorded.|Register the document or asset first, or name an existing claim.
PROVENANCE_IMMUTABLE|A recorded document, asset or claim would change.|Record a new claim or a new document revision that supersedes the old one.
PROVENANCE_HISTORY|The review history was rewritten: a review was changed, removed or reordered.|Restore the reviews from the last good copy; add a new review instead of editing one.
PROVENANCE_REPORT|A provenance report's status rows do not match its stored claims.|Export the report again from the plant instead of editing it.
PROVENANCE_FORMAT|The provenance block does not name its format.|Start from schemantics.provenance.empty().
REGULATION_UNKNOWN|No regulation pack has this ID.|Use an id from schemantics.regulations.catalog(), for example kr-osh-psm.
REGULATION_DATE_INVALID|A reference date is not a calendar date in YYYY-MM-DD form.|Pass as_of (and timeline dates) as text such as 2024-01-01.
REGULATION_REQUIREMENT_UNKNOWN|A requested requirement is not in this regulation pack.|Use requirement IDs from schemantics.regulations.pack(id)["requirements"].
REGULATION_VERSION_UNKNOWN|The regulation has no version of this name.|Use a version name from the pack's versions in schemantics.regulations.catalog().
REGULATION_PACK_INVALID|A regulation pack file is malformed.|Reinstall schemantics, or correct the pack file named in detail.
SHEET_NAME|A sheet name conflicts with a generated file.|Rename the sheet, for example to D01.
SHEET_COLLISION|Two sheet names differ only by letter case.|Give each sheet a distinct name.
STYLE|The output style is unknown.|Choose a name from schemantics.STYLES, or a style named in the publication guide.
LINE_COLUMNS|A draft line row has too many columns.|Write: id start end [pipe or signal].
NEGATIVE_GRID|A draft grid position is negative.|Start columns and rows at 0.
UNKNOWN_RENAME|A rename refers to an object that is not in the draft.|Use an object ID from the equipment rows.
CONTINUATION_SPACE|No free space is left for an off-sheet connector.|Move nearby objects or add space at the sheet edge.
ROUTE_BLOCKED|No clear path exists between two ports.|Move the obstacle, or place the endpoints farther apart. Objects added without x and y share one position: give each its own.
ROUTE_ENDPOINTS|A route has fewer than two points.|Supply a start and an end.
ROUTE_PIN_ORDER|A fixed route point is missing or out of order.|List pins in flow order and keep them on the path.
TEE_ROUTE|A pipe leaves a tee in an incompatible direction.|Rotate the tee or connect a different tee port.
INVALID_BASE|The base model of a merge is invalid.|Correct the base before merging.
INVALID_REVISION|The requested revision name is unknown.|Use base, left, right or merged.
DUPLICATE_JSON_KEY|A JSON object repeats a key.|Keep one value for each key.
OBJECT_REQUIRED|A JSON file does not contain an object at its root.|Supply a plant or patch object.
REVISION_MISMATCH|A merge workspace file changed after it was written.|Restore the workspace or run the merge again.
REVISION_DIGEST_MISMATCH|The restored revision differs from the expected SHA-256.|Check the expected digest and the selected revision.
UNRESOLVED_CONFLICTS|The merge still has conflicts.|Resolve each reported conflict, then merge again.
PACKAGE_CONTENTS|The delivery folder holds other files, links or folders than the package.|Verify the folder exactly as exchange.export wrote it.
PACKAGE_DIGEST|The package report differs from the pinned digest.|Check the pinned digest, or export the package again.
PACKAGE_CHANGED|A CAD file of the package changed after export.|Restore the package from its export.
PACK_NAME|The package name is blank or unprintable.|Supply a short printable name.
PACK_BUILD_CONFLICT|The build file in the output folder was edited.|Keep your edits elsewhere or choose a new output folder.
PACK_OUTPUT_CHANGED|A generated file was edited after the last build.|Keep your edits elsewhere or choose a new output folder.
PACK_OUTPUT_SYMLINK|An output path is a symbolic link.|Use a real folder for output.
PACK_REVISION_MISSING|The output folder contains a revision with no record.|Choose a new output folder.
CAD_ROUNDTRIP_LOSS|Reading the exported file did not restore the model.|Review the reported paths and deliver the companion JSON with the CAD file.
CAD_SIDECAR_MISSING|The companion JSON of a CAD file is absent.|Move the CAD file together with the file of the same name ending in .json.
CAD_SIDECAR_MISMATCH|The companion JSON belongs to another CAD file.|Use the pair written by the same build.
CAD_PROJECTION_LOSS|This model is a partial view of a DEXPI document.|Edit the original XML with DexpiDocument.
CAD_CONFLICTING_LINE|Copies of a line disagree in the CAD file.|Make every copy of the line identical.
CAD_CONFLICTING_OBJECT|Copies of an object disagree in the CAD file.|Make every copy of the object identical.
CAD_CONFLICTING_PLACEMENT|One object has different positions on a sheet.|Keep one placement on each sheet.
CAD_DUPLICATE_LINE|A line ID appears more than once.|Give copied lines a new ID.
CAD_DUPLICATE_OBJECT|An object ID appears more than once.|Give copied objects a new ID.
CAD_DUPLICATE_SHEET|A sheet appears more than once.|Keep one layout for each sheet.
CAD_EXTERNAL_REFERENCE|The exchange file refers to another file or a local path.|Bind or remove external references and import models by their published URI.
CAD_SIDECAR_INVALID|The companion JSON is not a valid sidecar.|Use the pair written by the same build.
CAD_DXF_ENCODING_UNSUPPORTED|The DXF is binary, older than R2013, or not valid UTF-8 text.|Save it as ASCII DXF R2013 or later.
CAD_DXF_INVALID_DOCUMENT|The file is not a readable DXF.|Audit and save the file again in CAD, or restore its last valid export.
INPUT_MISSING|The input file does not exist.|Check the path, or export the file again.
INPUT_NOT_FILE|The path is a folder, device or pipe, not a regular file.|Pass the path of the file itself.
INPUT_SYMLINK|An exchange file or its companion JSON is a symbolic link.|Copy the real files into one folder and read them there.
INPUT_TOO_LARGE|The file exceeds the input size limit.|Split the plant or check that the file is the intended one.
INPUT_UNREADABLE|The file cannot be opened for reading.|Check its permissions and retry.
INPUT_INVALID_JSON|The file is not one valid UTF-8 JSON object.|Restore the file from the program that wrote it.
STRUCTURE|The JSON has the wrong shape for this operation.|Run check() on the input and correct every error it reports.
NON_FINITE|A number is NaN or infinite, which canonical JSON cannot hold.|Replace it with a finite number.
DEPTH|The JSON is nested too deeply.|Flatten the document; a plant needs only a few levels.
UNICODE|Text contains an unpaired surrogate or invalid UTF-8.|Save the file as UTF-8 and remove the broken characters.
NON_STRING_KEY|A patch or migration would create a key that is not a string.|Use string IDs, field names and sheet names.
CAD_TEXT_UNSUPPORTED|A name, medium or other text holds a control character that XML 1.0 cannot store.|Remove control characters such as U+0000-U+001F (other than tab and line breaks) from the text.
OUTPUT_EXISTS|The output file already exists. Outputs are never overwritten.|Choose a new output path.
CLI_UNAVAILABLE|The TypeScript SDK could not start the schemantics command.|Install the matching schemantics wheel and put its bin folder on PATH, or set SCHEMANTICS_CLI to the command's absolute path.
UNEXPECTED|The operation failed without a coded reason.|Read the detail; if the input is valid, report it as a bug with the input attached.
GRID_FULL|The drawing grid has no free position for a new symbol.|Add another sheet or move symbols apart.
DIGEST_UNAVAILABLE|The browser cannot compute the base digest for a patch.|Open the page over HTTPS or from a local file, or pass the base digest to the viewer.
PLAYGROUND_CODE|The example code uses a form the playground cannot run.|Write one call per line with import schemantics as sc, sc.new, sc.add, sc.connect and sc.build, as in the example.
CAD_EXPORT_INCOMPLETE|The last export into this folder was interrupted before it finished.|Export the plant into the folder again, or restore the folder from a backup.
OUTPUT_SYMLINK|The file to replace is a symbolic link; replacing it would break the link and leave its target unchanged.|Save to the link's target path itself.
OUTPUT_HARDLINK|The file to replace has other hard links; replacing it would leave them with the old content.|Copy the file to break the link, or save to a new path.
OUTPUT_READ_ONLY|The file to replace is read-only.|Make it writable first if it should change, or save to a new path.
OUTPUT_NOT_FILE|The path to replace is a folder, device or pipe, not a regular file.|Save to the path of a regular file.
PUBLISH_ROLLBACK_FAILED|A failed publish could not put every previous file back.|Copy the previous files from the named .schemantics-recovery folder back into place, then publish again.
CAD_DEXPI_CONFLICTING_NODE|A DEXPI node has conflicting definitions.|Keep one definition of the node.
CAD_DEXPI_DUPLICATE_ID|An XML ID is repeated.|Make every ID unique.
CAD_DEXPI_ENGINEERING_MODEL_MISSING|The document has no engineering model.|Export the DEXPI file with its engineering model.
CAD_DEXPI_INVALID_DOCUMENT|The file is not a readable DEXPI document.|Validate the XML and export it again.
CAD_DEXPI_MULTIPLE_PLANT_MODELS|The document has several PlantModels.|Export one PlantModel per file.
CAD_DEXPI_PLACEMENT_UNSUPPORTED|A symbol placement is outside the exchange profile.|Use a placement supported in CAD.md.
CAD_DEXPI_PLANT_MODEL_MISSING|The document has no PlantModel.|Export a PlantModel document.
CAD_DEXPI_REFERENCE_UNSUPPORTED|A reference form is outside the exchange profile.|Use references to IDs within the document.
CAD_DEXPI_TRANSFORM_UNSUPPORTED|A symbol transform is outside the exchange profile.|Use right-angle rotation without scaling or mirroring.
CAD_DEXPI_VERSION_UNSUPPORTED|The DEXPI version is not supported.|Export DEXPI 2.0.1 or 2.0.2.
CAD_DXF_ATTRIBUTES_MISSING|A block lost its required attributes.|Restore the attributes or insert the original block again.
CAD_DXF_ATTRIBUTE_LIMIT|A value is too long for a DXF attribute.|Shorten the value.
CAD_DXF_BLOCK_UNSUPPORTED|A block is outside the exchange profile.|Use blocks written by this package.
CAD_DXF_COORDINATE_PRECISION|A coordinate cannot be represented exactly.|Place the object on the drawing grid.
CAD_DXF_ENTITY_UNSUPPORTED|An entity is outside the exchange profile.|Remove it or use the general DXF commands.
CAD_DXF_INVALID_XDATA|The embedded object data is damaged.|Restore the file from its last valid export.
CAD_DXF_PROFILE_UNSUPPORTED|The DXF does not use the Schemantics profile.|Use the dxf commands for a general DXF.
CAD_DXF_TRANSFORM_UNSUPPORTED|A block was scaled, mirrored or rotated unsupportedly.|Use right-angle rotation without scaling or mirroring.
CAD_DXF_XDATA_LIMIT|The object data exceeds the DXF limit.|Shorten the object's text fields.
DEXPI_EDITION_UNSUPPORTED|The DEXPI edition is not one this package supports.|Use edition 2.0.1 or 2.0.2.
DEXPI_AMBIGUOUS_OR_MISSING|A property occurs zero or several times where one is needed.|Correct the property in the source document.
DEXPI_BOOLEAN_REQUIRED|The property accepts true or false only.|Pass true or false.
DEXPI_COMPLEX_LABEL|A drawing label cannot be updated safely.|Change the label in the authoring tool.
DEXPI_EDIT_TAGNAME_INSTEAD|The field is derived from the tag name.|Edit TagName.
DEXPI_EMPTY_OR_DUPLICATE_TAG|The new tag is empty or already used.|Choose a unique tag.
DEXPI_FINITE_NUMBER_REQUIRED|The value is not a finite number.|Pass a finite decimal number.
DEXPI_INTEGER_REQUIRED|The property accepts whole numbers only.|Pass an integer.
DEXPI_INVALID_DOCUMENT|The file is not a readable DEXPI document.|Validate the XML and export it again.
DEXPI_INVALID_IMPORT|A model import is missing or invalid.|Restore the DEXPI 2.0.1 import declarations.
DEXPI_INVALID_OR_DUPLICATE_ID|An XML ID is invalid or repeated.|Make every ID valid and unique.
DEXPI_INVALID_XML|The file is not valid XML, or it uses a forbidden feature.|Correct the syntax and remove any DTD or entity.
DEXPI_NOT_QUANTITY|The property has no unit.|Edit it without a unit.
DEXPI_NUMERIC_QUANTITY_REQUIRED|The property is a quantity with a unit.|Supply a number and its existing unit.
DEXPI_PLANT_MODEL_MISSING|The document has no PlantModel.|Open a PlantModel document.
DEXPI_SCALAR_REQUIRED|The property is not a single value.|Edit a scalar property of the object.
DEXPI_SEGMENT_FIELD_AMBIGUOUS|A piping segment field occurs more than once.|Keep one value for the field.
DEXPI_SEGMENT_FIELD_NOT_STRING|A piping segment field is not text.|Use a text value.
DEXPI_SEGMENT_ID_REQUIRED|A piping segment has no ID.|Add an ID to the segment.
DEXPI_SEGMENT_SYSTEM_REQUIRED|A piping segment is outside a piping network system.|Place the segment in its piping network system.
DEXPI_STALE_LABEL|A drawing label disagrees with the engineering value.|Align the label and the value before editing.
DEXPI_TAG_COMPONENT_CONFLICT|The tag and its component fields disagree.|Correct the tag fields in the authoring tool.
DEXPI_UNIT_CONFLICT|The supplied unit differs from the stored unit.|Convert the value and pass the stored unit.
DEXPI_UNKNOWN_ID|No object has this XML ID.|List objects with: schemantics dexpi inspect.
DEXPI_UNKNOWN_LABEL_UNIT|A label shows a unit that cannot be matched.|Correct the label unit in the authoring tool.
DEXPI_UNKNOWN_UNIT_SOURCE|The unit does not come from a DEXPI model.|Use a DEXPI unit reference.
DEXPI_UNRESOLVED_REFERENCE|A reference points to no object.|Restore the target or remove the reference.
DEXPI_VALUE_CONFLICT|The current value differs from the expected value.|Read the object again and pass its current value.
DEXPI_VERSION_UNSUPPORTED|The DEXPI version is not supported.|Export DEXPI 2.0.1.
DXF_AMBIGUOUS_DEFINITION|A block defines an attribute more than once.|Keep one definition of each attribute.
DXF_AMBIGUOUS_FLAGS|Attribute flags cannot be located unambiguously.|Keep one attribute with this tag in the block.
DXF_AMBIGUOUS_INSTANCE|An inserted block repeats an attribute.|Keep one attribute with this tag in the insert.
DXF_AMBIGUOUS_RECORD|A handle identifies more than one record.|Save the file again in CAD to repair its handles.
DXF_ATTRIBUTE_MISSING_OR_AMBIGUOUS|The attribute is absent or repeated.|Inspect the insert and choose an attribute that occurs once.
DXF_ATTRIBUTE_NOT_LOCATED|The attribute text was not found in the file.|Save the file again as ASCII DXF.
DXF_BINARY_EDIT_UNSUPPORTED|Binary DXF cannot be edited in place.|Save the file as ASCII DXF.
DXF_CONSTANT_ATTRIBUTE|The attribute is constant in the block definition.|Edit the block definition in CAD.
DXF_CONSTANT_DEFINITION_CONFLICT|The edited block changed a constant attribute.|Restore the original block definition.
DXF_CONSTANT_PLACEMENT_CONFLICT|A constant attribute moved.|Restore its original position.
DXF_CONSTANT_VALUE_CONFLICT|A constant attribute has a different value.|Restore its original value.
DXF_FLAGS_CONFLICT|Attribute flags differ in an unsupported way.|Restore the original attribute flags.
DXF_FLAGS_MISSING|Attribute flags are absent.|Use the original DXF and its unmodified block definitions.
DXF_INSERT_NOT_FOUND|No block insert has this handle.|List inserts with the dxf inspect command.
DXF_INVALID_DOCUMENT|The file is not a readable DXF.|Audit and save the file again in CAD.
DXF_LAYER_LIST|Layers must be a list.|Pass a list of layer names.
DXF_LAYER_SELECTION|No route layer is selected, or a layer has two roles.|Choose route layers and separate marker layers.
DXF_NO_ROUTES|A selected layer has no route geometry.|Check the layer name and layout.
DXF_PORT_DEFINITION|A port definition row is incomplete or repeated.|Correct the CSV row number shown.
DXF_PORT_HEADER|The port CSV lacks required columns.|Include block, port, x, y and tag_attribute.
DXF_PORT_NONFINITE|A port coordinate is not finite.|Use finite decimal coordinates.
DXF_REOPEN_AUDIT|The written file failed its audit.|Keep the original. Report the file structure as a defect.
DXF_REOPEN_MISMATCH|The written file differs beyond the requested edit.|Keep the original. Report the file structure as a defect.
DXF_REPAIR_FAILED|Flags still differ after repair.|Restore the original block definitions and retry.
DXF_ROUTE_LAYER_REQUIRED|No route layer was given.|Name at least one route layer.
DXF_SINGLE_LINE_REQUIRED|The new value is not a single line of text.|Remove line breaks and control characters.
DXF_SOURCE_CHANGED|The file changed while it was being read.|Close other programs that write the file, then retry.
DXF_TOLERANCE|The connection tolerance is not positive.|Use a small positive drawing distance.
DXF_UNKNOWN_LAYOUT|The layout does not exist.|List layouts with the dxf inspect command.
DXF_VALUE_CONFLICT|The current value differs from the expected value.|Read the attribute again and pass its current value.
STANDARD_EDITION_UNKNOWN|The pack does not contain this edition.|List editions with: python -m schemantics.standards list.
STANDARD_INPUT_DEPTH|The input is nested too deeply.|Flatten the input to the structure documented by the pack.
STANDARD_LOCK_INVALID|The edition lock is malformed.|Create it again with: python -m schemantics.standards lock.
STANDARD_PACK_INVALID|An installed standard pack is malformed.|Reinstall the package or correct the pack as described in its authoring guide.
STANDARD_REQUIREMENT_UNKNOWN|A requirement is absent from this edition, or none was selected.|List requirements with: python -m schemantics.standards coverage.
STANDARD_UNKNOWN|No installed pack has this ID.|List packs with: python -m schemantics.standards list. Laws on a date (PSM, RMP, Seveso, COMAH) are in schemantics.regulations, not standards.
SVG_ATTRIBUTE|An SVG attribute outside the editable set changed.|Undo that change. Move or rename objects only.
SVG_BASE|The SVG was made from a different model.|Export the SVG again from the current model.
SVG_CONFLICT|Copies of an object were edited differently.|Apply the same edit to every copy.
SVG_DOCUMENT|The file is not a supported SVG.|Save it as plain SVG.
SVG_DRAFT_PLACEMENT|The draft style cannot show this placement.|Use one unrotated placement for each object.
SVG_DUPLICATE_ID|An SVG ID is repeated.|Delete the copied element.
SVG_EXTRA_TEXT|Text was added outside the labels.|Remove the added text.
SVG_FILENAME_COLLISION|Two sheet names differ only by letter case.|Give each sheet a distinct name.
SVG_SHEET_SET|The folder does not contain exactly the model's sheets.|Restore missing sheets and remove other SVG files.
SVG_SIZE|The edited SVG is unexpectedly large.|Remove embedded images and save as plain SVG.
SVG_STRUCTURE|Elements were added, removed or reordered.|Undo the structural change.
SVG_STYLE|The SVG style is unsupported.|Export with a supported SVG editing style.
SVG_TAG_OFFSETS|Stored tag offsets are malformed.|Use a pair of finite numbers for each sheet.
SVG_TAG_POSITION|A tag moved too far from its object.|Move the tag closer to the object.
SVG_TEXT|A label contains unsupported text.|Use one plain line of text.
SVG_TRANSLATION|An object has a transform other than a move.|Undo scaling, rotation and skew.
CONFIRMED_BY_REQUIRED|An index mapping was confirmed without a reviewer name.|Pass the name of the person confirming the mapping with --by.
EXPECTED_KEY_VALUE|A --set or --alias option is not written as KEY=VALUE.|Write each option as FIELD=HEADER or INDEX_TAG=DRAWING_TAG.
INDEX_HEADER_NOT_FOUND|No header row with known column names was found in the instrument index.|Run review-index map and name the columns with review-index confirm --set.
INDEX_TAG_COLUMN_NOT_FOUND|No column of the instrument index looks like instrument tags.|Name the tag column with review-index confirm --set tag=HEADER.
MAPPING_COLUMN_MISSING|A column named in the saved index mapping is not in the index file.|Confirm the mapping again for the new layout or restore the column header.
MAPPING_NOT_CONFIRMED|The review requires a confirmed index mapping.|Run review-index confirm on the mapping file first.
MAPPING_SCHEMA|The mapping file is not a schemantics index mapping.|Create it again with review-index map.
MAPPING_SHEET_MISSING|The worksheet named in the saved index mapping is not in the workbook.|Restore the worksheet name or map the index again.
TAG_COLUMN_REQUIRED|The confirmed index mapping has no tag column.|Name the tag column with --set tag=HEADER.
UNKNOWN_FIELD|The mapping names a field the review does not know.|Use tag, kind, model, sheet, status, updated, service or value:NAME.
UNKNOWN_HEADER|The mapping names a header that is not in the index file.|Copy the header exactly as it appears in the index.
UNSUPPORTED_INDEX|The instrument index format is not supported.|Save the index as XLSX or CSV.
UNSUPPORTED_PLANT|The P&ID input format is not supported for index review.|Import the drawing as Semdio JSON, DEXPI XML or DXF first.
DECISION_ROW_UNKNOWN|A decision names a row that is not in the review.|Read decisions from the workbook returned for this review.
FORM_COLUMNS|The register columns do not match the named form.|Choose the form the file was written with, or restore its header row.
RIGHTS_COLUMNS|The rights register does not have the expected columns.|Use the columns listed in schemantics.rights.
RULE_CONFLICT|The reviewer rule would clear an accepted finding.|Narrow the rule to one tag or change the accepted decision first.
RULE_SCOPE|The rule scope is not tag or type.|Use tag for one finding or type for every tag.
RULE_UNKNOWN|No proposed rule has this ID.|Run review-index learn and use an ID it proposed.
SCHEMA_MISMATCH|The JSON file is not of the expected kind.|Pass the case book, setup log or mapping the command expects.
SETUP_IDENTITY|A setup log entry needs customer, project and actor.|Pass --customer, --project and --actor.
SETUP_MINUTES|A setup log entry needs a nonnegative number of minutes.|Pass --minutes with the time spent.
SETUP_STEP|The setup step is not known.|Use receive, map, confirm, symbols, review, deliver, approve or support.
"""

CODES = {}
for _row in _TEXT.strip().splitlines():
    _code, _message, _fix = _row.split("|")
    CODES[_code] = {"code": _code, "message": _message, "fix": _fix}


def explain(error):
    """Return code, message, fix and detail for a code string or exception.

    Text without a known code is returned unchanged with ``code`` set to None.
    """
    text = str(error)
    match = re.match(r"[A-Z][A-Z0-9_]+", text)
    known = CODES.get(match[0]) if match else None
    if not known:
        code = untyped(error)
        if code:
            return {**CODES[code], "detail": text or None}
        return {"code": None, "message": text, "fix": None, "detail": None}
    detail = text[match.end() :].lstrip(": ") or None
    return {**known, "detail": detail}


def untyped(error):
    """Return the registry code for a Python exception that carries no code, or None.

    These are the names core-rs/CONTRACT.md gives Python's untyped failures, so every
    surface reports the same code for the same input.
    """
    if not isinstance(error, BaseException):
        return None
    if isinstance(error, json.JSONDecodeError):
        return "INPUT_INVALID_JSON"
    if isinstance(error, RecursionError):
        return "DEPTH"
    if isinstance(error, UnicodeError):
        return "UNICODE"
    if isinstance(error, (KeyError, TypeError, AttributeError, IndexError)):
        return "STRUCTURE"
    if isinstance(error, ValueError) and str(error).startswith("Out of range float values"):
        return "NON_FINITE"
    return None


def _os_code(error):
    """Registry code of a file-system error, for command output (see report)."""
    for kind, code in (
        (FileExistsError, "OUTPUT_EXISTS"),
        (FileNotFoundError, "INPUT_MISSING"),
        (IsADirectoryError, "INPUT_NOT_FILE"),
        (PermissionError, "INPUT_UNREADABLE"),
    ):
        if isinstance(error, kind):
            return code
    return None


def report(error):
    """The JSON a command prints on stderr for an error: a findings list or a
    {code, message, fix, detail} object as is, otherwise the registry entry, with
    UNEXPECTED for uncoded text. Details name a file, never its folder: a folder
    can disclose a user name or a server layout."""
    code = _os_code(error)
    if code:
        target = error.filename2 or error.filename
        if target is None and code == "OUTPUT_EXISTS" and error.args:
            # Our own writers raise FileExistsError(path), which leaves filename unset.
            target = error.args[0]
        # OutputExists from _atomic already reads "OUTPUT_EXISTS: <name>".
        target = str(target).removeprefix("OUTPUT_EXISTS: ") if target else target
        return {**CODES[code], "detail": os.path.basename(str(target)) if target else None}
    if isinstance(error, json.JSONDecodeError):
        detail = f"line {error.lineno} column {error.colno}: {error.msg}"
        return {**CODES["INPUT_INVALID_JSON"], "detail": detail}
    try:
        details = json.loads(str(error))
    except ValueError:
        details = None
    if isinstance(details, (dict, list)):
        return details
    out = explain(error)
    if out["code"] is None:
        out = {**CODES["UNEXPECTED"], "detail": out["message"]}
    return out


def main(argv=None):
    """Print one explanation, or every code without arguments."""
    args = sys.argv[1:] if argv is None else argv
    found = [explain(a) for a in args] if args else list(CODES.values())
    print(json.dumps(found, ensure_ascii=False, indent=2))
    return int(any(row["code"] is None for row in found))


if __name__ == "__main__":
    raise SystemExit(main())
