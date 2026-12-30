//! Single-sheet document properties and explicit equipment tag components.
use super::{at, field, identity_id, invalid, map, part, text, Error, Result, Value};

fn xml_text(value: &Value) -> bool {
    value.as_str().is_some_and(|s| {
        s.chars()
            .all(|c| matches!(c, '\t' | '\n' | '\r' | ' '..='\u{fffd}' | '\u{10000}'..))
    })
}

fn property(name: &str, value: &Value) -> bool {
    let undefined = matches!(value, Value::Null);
    match name {
        "ApprovalDescription" | "DrawingSubTitle" => {
            undefined
                || value.as_object().is_some_and(|languages| {
                    !languages.is_empty()
                        && languages.iter().all(|(key, v)| {
                            key.len() == 2
                                && key.bytes().all(|b| b.is_ascii_lowercase())
                                && xml_text(v)
                        })
                })
        }
        "Confidentiality" => undefined || value.as_str() == Some("ConfidentialInformation"),
        "TotalNumberOfSheets" => undefined || matches!(value, Value::Int(1..=2147483647)),
        "ApprovalDateRepresentation"
        | "ApproverName"
        | "ArchiveNumber"
        | "BlockName"
        | "BlockNumber"
        | "CheckerName"
        | "CreationDateRepresentation"
        | "CreatorName"
        | "DesignerName"
        | "DrafterName"
        | "DrawingName"
        | "DrawingNumber"
        | "EnterpriseIdentificationCode"
        | "EnterpriseName"
        | "FileName"
        | "IndustrialComplexIdentificationCode"
        | "IndustrialComplexName"
        | "LastModificationDateRepresentation"
        | "LocationName"
        | "PlantAreaIdentificationCode"
        | "PlantAreaName"
        | "PlantSectionIdentificationCode"
        | "PlantSectionName"
        | "PlantSystemIdentificationCode"
        | "PlantSystemName"
        | "PlantTrainIdentificationCode"
        | "PlantTrainName"
        | "ProcessCellIdentificationCode"
        | "ProcessCellName"
        | "ProcessPlantIdentificationCode"
        | "ProcessPlantName"
        | "ProjectName"
        | "ProjectNumber"
        | "ProjectRangeNumber"
        | "ReplacedDrawing"
        | "ResponsibleDepartmentName"
        | "RevisionNumber"
        | "SheetFormat"
        | "SheetNumber"
        | "SiteIdentificationCode"
        | "SiteName"
        | "SubProjectName"
        | "SubProjectNumber"
        | "UnitIdentificationCode"
        | "UnitName" => undefined || xml_text(value),
        _ => false,
    }
}

pub(super) fn validate(objects: &Value, document: &Value) -> Result<()> {
    let id = text(document, "id")?;
    let model = text(document, "modelId")?;
    if map(document)?.len() != 4
        || !identity_id(model)
        || model == id
        || map(objects)?.contains_key(model)
        || !identity_id(id)
        || map(objects)?.contains_key(id)
    {
        return Err(invalid("document", "Invalid document fields or identity"));
    }
    for (name, value) in map(field(document, "properties")?)? {
        if !property(name, value) {
            return Err(invalid(name, "Invalid document property"));
        }
    }
    for (key, parts) in map(field(document, "tagParts")?)? {
        let drawing = part(objects, key)?;
        let parts = parts.as_array().ok_or(Error::Structure)?;
        if text(drawing, "group")? != "equipment"
            || parts.len() != 3
            || !parts.iter().all(xml_text)
            || parts[1].as_str() == Some("")
            || parts.iter().filter_map(Value::as_str).collect::<String>() != text(drawing, "tag")?
        {
            return Err(invalid(key, "Invalid equipment tag components"));
        }
    }
    Ok(())
}

pub(super) fn rename(p: &mut Value, key: &str, tag: &str) -> Result<()> {
    let Some(doc) = map(p)?.get("document") else {
        return Ok(());
    };
    if !map(field(doc, "tagParts")?)?.contains_key(key) {
        return Ok(());
    }
    let Value::Array(parts) = at(p, &["document", "tagParts", key])? else {
        return Err(Error::Structure);
    };
    let [Value::Str(prefix), Value::Str(sequence), Value::Str(suffix)] = parts.as_mut_slice()
    else {
        return Err(Error::Structure);
    };
    let middle = tag
        .strip_prefix(prefix.as_str())
        .and_then(|tail| tail.strip_suffix(suffix.as_str()))
        .filter(|s| !s.is_empty())
        .ok_or_else(|| invalid(key, "Rename must preserve tag prefix and suffix"))?;
    *sequence = middle.to_owned();
    Ok(())
}
