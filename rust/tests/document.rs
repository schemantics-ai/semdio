//! Preserve explicit tag segmentation even when the sequence contains punctuation.
use semdio::{drawing, parse, value::py_eq, Value};

const DOC: &str = r#"{
 "id":"_sheet.1",
 "modelId":"model",
 "properties":{
    "DrawingName":"Flow 🧪\n",
    "SheetNumber":"",
    "Confidentiality":"ConfidentialInformation",
    "ProjectName":null,
    "DrawingSubTitle":{"en":"Tank","ko":"탱크"},
    "ApprovalDescription":null,
    "TotalNumberOfSheets":2147483647
 },
 "tagParts":{"tank":["T-","10","1"]}
}"#;

fn model(raw: &str) -> Value {
    let Value::Object(mut plant) = parse(include_str!("../examples/tank.json")).unwrap() else {
        unreachable!()
    };
    plant.insert("document".into(), parse(raw).unwrap());
    Value::Object(plant)
}

fn rename(tag: &str) -> Value {
    parse(&format!(
        r#"[{{"op":"rename","id":"tank","value":"{tag}"}}]"#
    ))
    .unwrap()
}

#[test]
fn explicit_tag_parts_follow_equipment_only() {
    let valve = parse(r#"[{"op":"rename","id":"valve","value":"HV-202"}]"#).unwrap();
    let changed = drawing::transaction(model(DOC), Some(valve)).unwrap();
    let changed = drawing::transaction(changed, Some(rename("T-A-021"))).unwrap();
    let expected = parse(&DOC.replace("\"10\"", "\"A-02\"")).unwrap();
    assert!(py_eq(&changed.as_object().unwrap()["document"], &expected));
    for tag in ["P-101", "T-102", "T-1", "T-\\ufffe1"] {
        assert!(
            drawing::transaction(model(DOC), Some(rename(tag))).is_err(),
            "{tag}"
        );
    }
}

#[test]
fn invalid_document_fields_are_rejected_before_edits() {
    for (from, to) in [
        ("_sheet.1", "tank"),
        ("_sheet.1", "1_sheet"),
        ("\"properties\"", "\"extra\":null,\"properties\""),
        ("\"properties\"", "\"prop\""),
        ("ProjectName", "Unknown"),
        ("ConfidentialInformation", "None"),
        ("\"en\"", "\"EN\""),
        ("\"ko\"", "\"kor\""),
        ("\"탱크\"", "false"),
        ("\"탱크\"", "\"\\u000b\""),
        ("\"탱크\"", "\"\\uffff\""),
        ("\"ApprovalDescription\":null", "\"ApprovalDescription\":{}"),
        ("\"ProjectName\":null", "\"ProjectName\":false"),
        ("2147483647", "2147483648"),
        ("2147483647", "0"),
        ("2147483647", "1.0"),
        ("2147483647", "true"),
        ("\"tank\"", "\"unknown\""),
        ("\"tank\":[\"T-\"", "\"valve\":[\"HV-\""),
        ("\"10\"", "\"12\""),
        ("\"10\",\"1\"", "\"\",\"101\""),
        ("\"10\",\"1\"", "\"101\""),
        ("\"10\"", "10"),
    ] {
        let raw = DOC.replace(from, to);
        assert!(drawing::transaction(model(&raw), None).is_err(), "{raw}");
    }
}
