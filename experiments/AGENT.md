# DXF export reference for agents

Use the assigned renderer. A project may provide a fresh environment through
an installer. Finish installation before invoking Python. Minimize tool calls
and unnecessary output. If you have enough information, you can install,
write your solution, run it and check it in one shell call. Keep validation.

- Semdio from a checkout with the exchange extra installed. Run
  `python experiments/dxf_export.py INPUT OUTPUT --symbols SYMBOLS.json --text-width WIDTH --signal-dash DASH GAP`.
  Use a new output path. Built-in families use the supplied dimensions,
  routes, tags and field placements. Define only custom artwork. A key
  matches `drawing.shape` or, if absent, kind. Coordinates are local CAD
  units. Example for an unrelated shape
  `{"flag":[["polygon",[0,0],[3,2],[0,4]],["circle",[1,2],0.3],["line",[0,0],[0,-5]]}`.
- Direct ezdxf. Use `ezdxf.new(units=0)`, `doc.blocks.new(name)`,
  `doc.modelspace().add_blockref(name, point)`, `ref.add_attrib` and
  `entity.set_xdata(app, [(1000, string)])`. Center text with
  `set_placement(point, align=TextEntityAlignment.MIDDLE_CENTER)`.
  Set hidden attribute flags to 1. Write with `doc.saveas(path)`.
