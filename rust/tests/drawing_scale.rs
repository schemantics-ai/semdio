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
