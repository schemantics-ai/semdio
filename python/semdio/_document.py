"""Single-sheet document metadata and explicitly segmented equipment tags."""

import re

from ._piping import _fields, _ref

_TEXT = frozenset(
    [
        "ApprovalDateRepresentation",
        "ApproverName",
        "ArchiveNumber",
        "BlockName",
        "BlockNumber",
        "CheckerName",
        "CreationDateRepresentation",
        "CreatorName",
        "DesignerName",
        "DrafterName",
        "DrawingName",
        "DrawingNumber",
        "EnterpriseIdentificationCode",
        "EnterpriseName",
        "FileName",
        "IndustrialComplexIdentificationCode",
        "IndustrialComplexName",
        "LastModificationDateRepresentation",
        "LocationName",
        "PlantAreaIdentificationCode",
        "PlantAreaName",
        "PlantSectionIdentificationCode",
        "PlantSectionName",
        "PlantSystemIdentificationCode",
        "PlantSystemName",
        "PlantTrainIdentificationCode",
        "PlantTrainName",
        "ProcessCellIdentificationCode",
        "ProcessCellName",
        "ProcessPlantIdentificationCode",
        "ProcessPlantName",
        "ProjectName",
        "ProjectNumber",
        "ProjectRangeNumber",
        "ReplacedDrawing",
        "ResponsibleDepartmentName",
        "RevisionNumber",
        "SheetFormat",
        "SheetNumber",
        "SiteIdentificationCode",
        "SiteName",
        "SubProjectName",
        "SubProjectNumber",
        "UnitIdentificationCode",
        "UnitName",
    ]
)
_LOCALIZED = {"ApprovalDescription", "DrawingSubTitle"}
TAG_FIELDS = ("TagNamePrefix", "TagNameSequenceNumber", "TagNameSuffix")


def _text(value):
    return isinstance(value, str) and not re.search(
        r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", value
    )


def _valid(name, value):
    if name in _TEXT:
        return value is None or _text(value)
    if name in _LOCALIZED:
        return value is None or (
            isinstance(value, dict)
            and value
            and all(
                isinstance(lang, str) and re.fullmatch("[a-z]{2}", lang) and _text(text)
                for lang, text in value.items()
            )
        )
    if name == "TotalNumberOfSheets":
        return value is None or (type(value) is int and 1 <= value <= 2147483647)
    return name == "Confidentiality" and value in (None, "ConfidentialInformation")


def validate(plant):
    if "document" not in plant:
        return
    doc = plant["document"]
    _fields(doc, {"id", "modelId", "properties", "tagParts"}, "document")
    key = doc["id"]
    model = doc["modelId"]
    if (
        not isinstance(key, str)
        or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", key)
        or not isinstance(model, str)
        or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", model)
        or key == model
        or model in plant["objects"]
        or key in plant["objects"]
        or not isinstance(doc["properties"], dict)
        or not isinstance(doc["tagParts"], dict)
    ):
        raise ValueError("Invalid document identity or maps")
    for name, value in doc["properties"].items():
        if not _valid(name, value):
            raise ValueError(f"Unsupported document property or value: {name}")
    for key, parts in doc["tagParts"].items():
        _ref(key, plant["objects"], "tagParts")
        drawing = plant["objects"][key]["drawing"]
        if (
            drawing["group"] != "equipment"
            or not isinstance(parts, list)
            or len(parts) != 3
            or not all(map(_text, parts))
            or not parts[1]
            or "".join(parts) != drawing["tag"]
        ):
            raise ValueError(f"Inconsistent equipment tag parts: {key}")


def rename(plant, key, value):
    parts = plant.get("document", {}).get("tagParts", {}).get(key)
    if parts:
        prefix, _, suffix = parts
        if (
            not value.startswith(prefix)
            or not value.endswith(suffix)
            or len(value) <= len(prefix) + len(suffix)
        ):
            raise ValueError("Rename must preserve declared tag prefix and suffix")
        parts[1] = value[len(prefix) : len(value) - len(suffix)]
