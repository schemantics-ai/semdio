# Working with a feed line

Run these examples from the repository root. For Python, install `python -m pip install ./python` in a virtual environment. For Rust, Cargo builds the local crate. The examples use synthetic data.

## Revision

A drafter adds an isolation valve, moves the tank and changes the existing valve tag. Which valve should the maintenance team add to its register?

Run [revision.py](revision.py) from a checkout with Python 3.12+ and Semdio installed. Pick a new output directory on each run.

```sh
python examples/revision.py out/feed-review
```

| Output | What to check |
| --- | --- |
| `before.json` and `after.json` | The original valve keeps ID `valve`. The inserted valve gets its own ID. |
| [valves.csv](results/valves.csv) | Add HV-103. Update the existing HV-101 row to HV-102. |
| [connections.csv](results/connections.csv) | Both segments belong to Feed and meet at HV-103. |

The script generates both CSVs from the reopened drawing. It uses the original drawing for previous tags and the post-insertion drawing to check that the later move and rename preserved connectivity.

The arrows below show stored endpoint order. They do not establish process flow.

```text
Feed   T-101-N1 -> HV-103
Feed   HV-103 -> HV-102
```

## Save a drawing and inspect its connections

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

## Rust handoff

Use `out/before.json` from the preceding example. This smaller example moves the tank and renames the existing valve without inserting another one.

```sh
cargo run --quiet --locked --manifest-path rust/Cargo.toml --example edit_feed < out/before.json > out/after.json
python examples/connections.py < out/after.json
```

Compare the output with step 1. The tag and starting x coordinate change, while both endpoint IDs stay the same. [edit_feed.rs](../rust/examples/edit_feed.rs) accepts models containing the example IDs `tank` and `valve`.

For a Rust-only run, use `cargo run --quiet --locked --manifest-path rust/Cargo.toml --example move_tank`. This [smaller example](../rust/examples/move_tank.rs) reads the bundled fixture, moves the tank and checks the route after serialization.

## Split a segment by inserting a valve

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
