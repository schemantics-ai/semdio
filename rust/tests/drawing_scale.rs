use semdio::{drawing::transaction, parse};
use std::time::Instant;
fn chain(size: usize) -> String {
    use std::fmt::Write;
    let (mut objects, mut lines, mut coords) = (String::new(), String::new(), String::new());
    for i in 0..size {
        if i != 0 {
            objects.push(',');
            coords.push(',');
        }
        if i > 1 {
            lines.push(',');
        }
        write!(objects,r#""V{i}":{{"tag":"V{i}","kind":"gate_valve","model":"generic","ports":["in","out"],"refs":[],"values":{{}},"drawing":{{"tag":"V{i}","group":"valve"}}}}"#).unwrap();
        write!(
            coords,
            r#""V{i}":[{},{},0]"#,
            80 + 80 * (i % 50),
            90 + 80 * (i / 50)
        )
        .unwrap();
        if i > 0 {
            write!(lines,r#""e{i}":{{"start":"V{}","end":"V{i}","sourcePort":"out","targetPort":"in","mode":"pipe","medium":"unspecified","streams":["g"],"route":{{"via":[],"start":[0,0],"end":[0,0]}}}}"#,i-1).unwrap();
        }
    }
    format!(
        r#"{{"version":1,"name":"chain","objects":{{{objects}}},"lines":{{{lines}}},"streams":{{"g":{{"medium":"unspecified","drawing":{{"tag":"Supply","mode":"pipe","review":""}}}}}},"refs":{{}},"sheets":{{"D01":{{{coords}}}}},"history":[]}}"#
    )
}

/// cargo test --release --test drawing_scale -- --ignored --nocapture
#[test]
#[ignore = "local release benchmark"]
fn move_ten_thousand() {
    let source = chain(10000);

    let mut elapsed = vec![];
    for trial in 0..=20 {
        let plant = parse(&source).unwrap();
        let cmds = parse(r#"[{"op":"move","id":"V0","value":[111,120]}]"#).unwrap();
        let start = Instant::now();
        let result = transaction(plant, Some(cmds)).unwrap();
        let ms = start.elapsed().as_secs_f64() * 1000.;
        std::hint::black_box(result);
        if trial > 0 {
            elapsed.push(ms)
        }
    }
    elapsed.sort_by(f64::total_cmp);
    eprintln!(
        "10000 objects, 1 move, 20 samples: median {:.2}ms p95 {:.2}ms",
        elapsed[9], elapsed[18]
    );
}

#[test]
fn move_and_reopen_across_parallel_threshold() {
    for size in [2047, 2048, 2049] {
        let plant = parse(&chain(size)).unwrap();
        let cmd = parse(r#"[{"op":"move","id":"V0","value":[111,120]}]"#).unwrap();
        let moved = transaction(plant, Some(cmd)).unwrap();
        let reopened = parse(&semdio::dump(&moved).unwrap()).unwrap();
        let paths = semdio::drawing::routes(&reopened).unwrap();
        let lines = paths.as_object().unwrap();
        assert_eq!(lines.len(), size - 1);
        let points = lines["e1"].as_array().unwrap();
        assert!(semdio::value::py_eq(
            &points[0],
            &parse("[111,120]").unwrap()
        ));
        assert!(semdio::value::py_eq(
            points.last().unwrap(),
            &parse("[160,90]").unwrap()
        ));

        // Reconnect requests also exercise the port index built by the worker.
        let cmd = parse(r#"[{"op":"reconnect","id":"e1","side":"end","value":"V2","port":"in"}]"#)
            .unwrap();
        let err = transaction(reopened, Some(cmd)).unwrap_err();
        assert!(err.to_json().contains("Port is occupied"), "{err}");
    }
}

#[test]
fn plant_diagnostics_take_priority_over_concurrent_contact_errors() {
    let mut serial = None;
    for size in [3, 2048, 2049] {
        let source = chain(size);
        let reject = |s: &str| transaction(parse(s).unwrap(), None).unwrap_err().to_json();
        let bad_contact = source.replacen(r#""group":"valve""#, r#""group":"equipment""#, 1);
        let contact_error = reject(&bad_contact);
        assert!(contact_error.contains("Kind conflicts with drawing group"));

        let bad_name = |s: &str| s.replace(r#""name":"chain""#, r#""name":"""#);
        let plant_error = reject(&bad_name(&source));
        assert!(plant_error.contains("PROJECT_NAME"));
        assert_eq!(reject(&bad_name(&bad_contact)), plant_error);

        // A truncated coordinate fails both the sheet and point readers.
        let malformed = source.replace(r#""V0":[80,90,0]"#, r#""V0":[80]"#);
        let sheet_error = reject(&malformed);
        assert!(sheet_error.contains("/sheets/D01/V0"), "{sheet_error}");
        let errors = (contact_error, plant_error, sheet_error);
        if let Some(expected) = &serial {
            assert_eq!(expected, &errors, "size {size}");
        } else {
            serial = Some(errors);
        }
    }
}
