# Working with a feed line

Run these examples from the repository root. For Python, install `python -m pip install ./python` in a virtual environment. For Rust, Cargo builds the local crate. The examples use synthetic data.

## 1. Save a drawing and inspect its connections

```sh
mkdir -p out
python examples/build.py > out/before.json
python examples/connections.py < out/before.json
```

The [builder](build.py) places the center of T-101 at (100, 100) and its nozzle 40 units to the right. The [CSV writer](connections.py) reads the stored model and checks it before emitting a row for each pipe segment.

```csv
segment,line,from_id,to_id,to_tag,start_x,start_y
feed,Feed,outlet,valve,HV-101,140,100
```

## 2. Move the tank and change the valve tag in Rust

```sh
cargo run --quiet --locked --manifest-path rust/Cargo.toml --example edit_feed < out/before.json > out/after.json
python examples/connections.py < out/after.json
```

Compare the output with step 1. The tag and starting x coordinate change, while both endpoint IDs stay the same. [edit_feed.rs](../rust/examples/edit_feed.rs) accepts models containing the example IDs `tank` and `valve`.

For a Rust-only run, use `cargo run --quiet --locked --manifest-path rust/Cargo.toml --example move_tank`. This [smaller example](../rust/examples/move_tank.rs) reads the bundled fixture, moves the tank and checks the route after serialization.

## 3. Split a segment by inserting a valve

```sh
python examples/insert_valve.py
```

```text
Feed: T-101-N1 -> HV-103
Feed: HV-103 -> HV-101
```

[The insertion example](insert_valve.py) starts from the original model. It selects the `water` group, the `feed` line and its first straight span (index 0). Semdio returns the inserted object's ID. The example checks that both resulting segments share one group and one connected component. The arrows show stored endpoint order.

## Checks to try

- Change the move command's ID to `outlet`. An owned nozzle cannot move independently of its equipment. Move the tank or use a nozzle slide along the equipment edge.
- Change the Python insertion tag to `HV-101`. The edit rejects the duplicate tag.
- Use `Drawing.validate()` for a single snapshot. Use `inspect_drawing(after, before)` with two Semdio JSON documents parsed as dictionaries for edits expected to preserve connectivity. An insertion deliberately changes the graph, so validate its new endpoints explicitly.
