//! Full drawing transactions exercise ownership, quantity types and rollback.
use semdio::{drawing, dump, parse, value::py_eq, Value};

const REGISTRY: &str = r#"{
  "equipment": {
    "tank":{"type":"Tank","properties":{
      "CylinderLength":{"value":2,"unit":"Core/PhysicalQuantities.LengthUnit.Metre"},
      "NominalCapacityVolume":{"value":12,"unit":"Core/PhysicalQuantities.VolumeUnit.MetreCubed"}}},
    "pump":{"type":"CentrifugalPump","properties":{
      "DesignPressureHead":{"value":1,"unit":"Core/PhysicalQuantities.LengthUnit.Metre"},
      "DesignRotationalSpeed":{"value":250,"unit":"Core/PhysicalQuantities.RotationalFrequencyUnit.ReciprocalMinute"},
      "DesignShaftPower":{"value":10,"unit":"Core/PhysicalQuantities.PowerUnit.Kilowatt"},
      "DesignVolumeFlowRate":{"value":2,"unit":"Core/PhysicalQuantities.VolumeFlowRateUnit.MetreCubedPerHour"}}},
    "recip":{"type":"ReciprocatingPump","properties":{
      "DesignPressureHead":{"value":6,"unit":"Core/PhysicalQuantities.LengthUnit.Metre"}}},
    "tube":{"type":"TubularHeatExchanger","properties":{
      "DesignHeatFlowRate":{"value":25,"unit":"Core/PhysicalQuantities.PowerUnit.Kilowatt"}}},
    "plate":{"type":"PlateHeatExchanger","properties":{
      "PlateHeight":{"value":600,"unit":"Core/PhysicalQuantities.LengthUnit.Millimetre"},
      "PlateWidth":{"value":400,"unit":"Core/PhysicalQuantities.LengthUnit.Millimetre"},
      "DesignHeatTransferArea":{"value":8,"unit":"Core/PhysicalQuantities.AreaUnit.MetreSquared"}}}
  },
  "internals":{
    "C.1":{"type":"Chamber","owner":"tank","properties":{
      "SubTagName":"T-A","NominalDiameterTypeRepresentation":"DN",
      "NominalDiameter":{"value":50,"unit":"Core/PhysicalQuantities.LengthUnit.Millimetre"},
      "LowerLimitDesignPressure":{"value":-1,"unit":"Core/PhysicalQuantities.PressureGaugeUnit.Bar"},
      "UpperLimitDesignPressure":{"value":4,"unit":"Core/PhysicalQuantities.PressureGaugeUnit.Bar"},
      "LowerLimitDesignTemperature":{"value":-40,"unit":"Core/PhysicalQuantities.TemperatureUnit.DegreeCelsius"},
      "UpperLimitDesignTemperature":{"value":120,"unit":"Core/PhysicalQuantities.TemperatureUnit.DegreeCelsius"}}},
    "C2":{"type":"Chamber","owner":"tube","properties":{"MaterialOfConstructionCode":"SS"}},
    "bundle":{"type":"TubeBundle","owner":"tube","chamber":"C2","properties":{
      "TubeMaterialOfConstructionCode":"SS","TubeLength":{"value":250,"unit":"Core/PhysicalQuantities.LengthUnit.Millimetre"}}},
    "rotor":{"type":"Impeller","owner":"pump","properties":{"MaterialOfConstructionCode":"SS"}},
    "piston":{"type":"Displacer","owner":"recip","properties":{"MaterialOfConstructionCode":"CS"}}
  },
  "nozzles":{"outlet":"C.1"},
  "systems":{"water":{
    "FluidCode":"CW","PipingClassCode":"CS","InsulationType":"A",
    "InsulationThickness":{"value":15,"unit":"Core/PhysicalQuantities.LengthUnit.Millimetre"},
    "NominalDiameterTypeRepresentation":"DN","NominalDiameterRepresentation":"DN 50",
    "NominalDiameterNumericalValueRepresentation":"50",
    "NominalDiameterStandard":"Plant/Enumerations.NominalDiameterStandardClassification.Din2448ObjectDn50"}},
  "components":{"valve":{"FluidCode":"HV-1","SetPressureHigh":{"value":3,"unit":"Core/PhysicalQuantities.PressureGaugeUnit.Bar"}}}
}"#;

fn model(registry: &str) -> Value {
    let Value::Object(mut plant) = parse(
        &include_str!("../examples/tank.json")
            .replace("gate_valve", "spring_loaded_globe_safety_valve"),
    )
    .unwrap() else {
        unreachable!()
    };
    for (id, kind, x) in [
        ("pump", "centrifugal_pump", 150),
        ("recip", "reciprocating_pump", 350),
        ("tube", "heat_exchanger", 550),
        ("plate", "heat_exchanger", 750),
    ] {
        let Value::Object(objects) = plant.get_mut("objects").unwrap() else {
            unreachable!()
        };
        let Value::Object(mut obj) = objects["tank"].clone() else {
            unreachable!()
        };
        obj.insert("tag".into(), Value::str(id));
        obj.insert("kind".into(), Value::str(kind));
        let Value::Object(d) = obj.get_mut("drawing").unwrap() else {
            unreachable!()
        };
        d.insert("tag".into(), Value::str(id));
        objects.insert(id.into(), Value::Object(obj));
        let Value::Object(sheets) = plant.get_mut("sheets").unwrap() else {
            unreachable!()
        };
        let Value::Object(sheet) = sheets.get_mut("D01").unwrap() else {
            unreachable!()
        };
        sheet.insert(
            id.into(),
            Value::Array(vec![Value::Int(x), Value::Int(300), Value::Int(0)]),
        );
    }
    plant.insert("engineering".into(), parse(registry).unwrap());
    Value::Object(plant)
}

#[test]
fn merge_and_reopen_all_tables_without_losing_links() {
    let cmds=parse(r#"[
        {"op":"update_engineering","table":"equipment","id":"tank","value":{"CylinderLength":{"value":4,"unit":"Core/PhysicalQuantities.LengthUnit.Metre"}}},
        {"op":"update_engineering","table":"internals","id":"C.1","value":{"SubTagName":"T-B"}},
        {"op":"update_engineering","table":"systems","id":"water","value":{"FluidCode":"Hot water"}},
        {"op":"update_engineering","table":"components","id":"valve","value":{"FluidCode":"HV-2"}},
        {"op":"move","id":"tank","value":[120,100]}
    ]"#).unwrap();
    let revised = drawing::transaction(model(REGISTRY), Some(cmds)).unwrap();
    let reopened = parse(&dump(&revised).unwrap()).unwrap();
    let expected = REGISTRY
        .replacen(r#""value":2,"unit""#, r#""value":4,"unit""#, 1)
        .replace("T-A", "T-B")
        .replace("CW", "Hot water")
        .replace("HV-1", "HV-2");
    assert!(py_eq(
        &reopened.as_object().unwrap()["engineering"],
        &parse(&expected).unwrap()
    ));
    assert!(py_eq(
        &drawing::routes(&reopened).unwrap(),
        &parse(r#"{"feed":[[160,100],[400,100]]}"#).unwrap()
    ));
}

#[test]
fn reject_cross_owner_links_wrong_classes_units_and_extra_fields() {
    for (src, dst) in [
        (r#""FluidCode":"HV-1""#, r#""PipingComponentNumber":"HV-1""#),
        (r#""equipment":"#, r#""other":{},"equipment":"#),
        (r#""nozzles":"#, r#""other":"#),
        (r#""type":"Tank""#, r#""type":"CentrifugalPump""#),
        (r#""type":"Tank""#, r#""type":"Tank","TagName":"bad""#),
        (r#""rotor":"#, r#""tank":"#),
        (r#""rotor":"#, r#""1rotor":"#),
        (r#""owner":"pump""#, r#""owner":"recip""#),
        (
            r#""owner":"tube","chamber":"C2""#,
            r#""owner":"tube","chamber":"C.1""#,
        ),
        (r#""chamber":"C2","#, ""),
        (
            r#""bundle":"#,
            r#""b2":{"type":"TubeBundle","chamber":"C2","owner":"tube","properties":{"TubeMaterialOfConstructionCode":"SS"}},"bundle":"#,
        ),
        (r#""outlet":"C.1""#, r#""outlet":"C2""#),
        (r#""outlet":"C.1""#, r#""outlet":"rotor""#),
        (r#""water":"#, r#""mount":"#),
        (r#""valve":"#, r#""outlet":"#),
        ("LengthUnit.Metre", "LengthUnit.Millimetre"),
        (r#""value":-40"#, r#""value":121"#),
        (r#""value":-1,""#, r#""value":5,""#),
        (r#""value":600"#, r#""value":-1"#),
        (r#""value":600"#, r#""value":true"#),
        (r#""value":600"#, r#""value":1000000000001"#),
        (r#""value":600"#, r#""value":1,"extra":1"#),
        ("DN 50", "DN 40"),
        ("T-A", " T-A"),
        ("T-A", "T-Å"),
        (r#""DN""#, r#""NPS""#),
        (r#"{"MaterialOfConstructionCode":"CS"}"#, "{}"),
    ] {
        let bad = REGISTRY.replacen(src, dst, 1);
        assert_ne!(bad, REGISTRY);
        assert!(
            drawing::transaction(model(&bad), None).is_err(),
            "{src} -> {dst}"
        );
    }
}

#[test]
fn update_cannot_repair_an_invalid_intermediate_revision() {
    for bad in [
        r#"[{"op":"replace","id":"valve","value":"gate_valve"}]"#,
        r#"[{"op":"update_engineering","id":"water","table":"systems","value":{}}]"#,
        r#"[{"op":"update_engineering","id":"water","table":"systems","value":{"FluidCode":"V"},"extra":1}]"#,
        r#"[{"op":"update_engineering","id":"outlet","table":"nozzles","value":{"FluidCode":"V"}}]"#,
        r#"[{"op":"update_engineering","id":"C.1","table":"internals","value":{"owner":"pump"}}]"#,
        r#"[{"op":"update_engineering","id":"C.1","table":"internals","value":{"LowerLimitDesignPressure":{"value":5,"unit":"Core/PhysicalQuantities.PressureGaugeUnit.Bar"}}},{"op":"update_engineering","id":"C.1","table":"internals","value":{"UpperLimitDesignPressure":{"value":8,"unit":"Core/PhysicalQuantities.PressureGaugeUnit.Bar"}}}]"#,
    ] {
        assert!(
            drawing::transaction(model(REGISTRY), Some(parse(bad).unwrap())).is_err(),
            "{bad}"
        );
    }
}

#[test]
fn insulation_thickness_is_a_length_on_segments_only() {
    let Value::Object(mut plant) = model(REGISTRY) else {
        unreachable!()
    };
    plant.insert(
        "pipingIdentity".into(),
        parse(
            r#"{
        "nodes":{"N1":{"object":"outlet","port":"out"},"N2":{"object":"valve","port":"in"}},
        "segments":{"S":{"stream":"water","lines":["feed"]}}
    }"#,
        )
        .unwrap(),
    );
    let command = r#"[{"op":"update_piping","id":"S","value":{"InsulationThickness":{"unit":"Core/PhysicalQuantities.LengthUnit.Millimetre","value":80}}}]"#;
    let edited = drawing::transaction(Value::Object(plant), Some(parse(command).unwrap())).unwrap();
    let reopened = parse(&dump(&edited).unwrap()).unwrap();
    drawing::routes(&reopened).unwrap();
    for bad in [
        command.replace("Millimetre", "Metre"),
        command.replace("80", "-1"),
        command.replace("80", "true"),
        command.replace(r#""id":"S""#, r#""id":"N1""#),
    ] {
        assert!(
            drawing::transaction(reopened.clone(), Some(parse(&bad).unwrap())).is_err(),
            "{bad}"
        );
    }
}
