---
name: semdio
description: Build, edit and verify single-sheet piping and instrumentation diagrams in Semdio JSON. Use for P&ID valve insertion, equipment moves, tag changes and extracting pipe connections with Python.
---

# Edit a Semdio drawing

Use Python 3.12+ with `python -m pip install semdio==0.1.0a1` in a virtual environment. This alpha reads Semdio JSON. For a scan, DXF or DEXPI file, explain that conversion is outside this version. Keep uncertain connections explicit.

## Query when the source preview is installed

Check `hasattr(Drawing, "find")` first. The alpha lacks these methods. When available, use `Drawing.from_json(text)`, then inspect `d.summary()` and `d.check()`. Stop on errors and surface review candidates. Use `d.get(tag)` for one exact match or `d.find("HV-*")` for all occurrences. If a tag repeats, report the candidate IDs and resolve them from evidence. Pass the selected occurrence ID to edits.

Use `d.valves.filter(kind="gate_valve").tags` and `d.valves.to_csv(new_path)` for registers. Use `d.path(start_tag, end_tag)` for undirected pipe continuity within one sheet. Nozzle endpoints resolve to equipment. The path stops at equipment and omits uncertain links by default. Compare related revisions with `d.diff(revised)` only when IDs share a lineage. Retain the existing connectivity check for identity-preserving edits.

## Inspect before editing

Run `python scripts/check_drawing.py input.json` relative to this skill. The JSON report identifies parts, owners, routes and pipe groups. Use the reported IDs in edits. A line label can cover several segments. A crossing or a matching label alone does not establish a connection.

## Edit and reopen

For a new synthetic example run `python scripts/feed.py NEW_FILE.json`. It builds the tank and outlet, inserts a valve, moves the tank and renames the downstream valve. Adapt that script to the request. For an existing model load `Drawing(json.loads(path.read_text(encoding="utf-8")))` from `semdio`.

- Keep valid original IDs as native IDs. Save the drawing itself with json.dump(drawing.plant, file). Another agent should be able to use Drawing(plant) without your code or private metadata. If a source ID needs translation, return the mapping with the result.
- Capture the new drawing and selected ID returned by `drawing.edit`. Move the owner to move its nozzle. Route coordinates are absolute and nozzle offsets are local.
- Read the group from the saved segment. Insert on a specific line ID and route segment index. Save the returned valve ID and check the two new endpoint pairs. Each inserted valve splits a pipe into two segments.
- For a move or rename, use `inspect_drawing(after.plant, before.plant)`. For intentional topology changes, use `inspect_drawing(after.plant)` and check the expected new connections separately.
- Write a separate JSON output unless the user requests replacement. Reload it in a fresh process with the checker. Report the changes, affected IDs and failed checks. Pipe continuity cannot establish process flow or valve state.
