//! One JSON document and one command array per line, separated by a literal tab.
use std::io::{self, BufRead, Write};

fn main() -> io::Result<()> {
    let mut output = io::BufWriter::new(io::stdout().lock());
    for line in io::stdin().lock().lines() {
        let line = line?;
        let docs: Vec<&str> = line.split('\t').collect();
        if docs.len() != 2 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "expected model and commands",
            ));
        }
        writeln!(output, "{}", semdio::run_line("drawing", &docs, &[]))?;
        output.flush()?;
    }
    Ok(())
}
