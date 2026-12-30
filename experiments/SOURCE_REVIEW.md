# Compare disputed signals with source strokes

This optional offline experiment checks a few drawing conventions on a registered, black-on-white raster. Use the [Sheet setup](SHEET.md) with Pillow. Confirm the conventions in the project legend first. The caller selects the rules. Semdio does not read text or infer the legend.

```python
from PIL import Image
from semdio_easy import Sheet
from source_review import screen_signals

sheet = Sheet.load("model.json")
with Image.open("scan.png") as image:
    view = screen_signals(sheet, image, rules={"flange_tap", "single_tick"})

for finding in view.findings:
    print(finding["line"], finding["rule"], finding["reason"])

for edge in view.connections():
    if edge["status"] == "source_candidate":
        print(edge["id"], edge["original_review"], edge["screen"])
        print(view.trace(edge["start"], mode="signal")["screened"])
```

The view combines ordinary links with explicitly marked candidates. Only a signal held solely for an instrument medium check can become a candidate. Pending links stay out of the graph. Review-inclusive queries also show disputed paths and must retain their warnings. The view never calls verify_medium, edits the model, or changes the [engineering registers](REGISTERS.md). A candidate still needs engineering review. Use the original Sheet for handoff.

## Supported conventions

| Rule | Required model and image evidence |
| --- | --- |
| single_tick | A divided capsule with an L function, a vertical continuous signal with one centered transverse mark, and an observed nozzle on a curved vessel head |
| flange_tap | A divided capsule with an L function, an explicit flange with two bars and a clear seam, and an unflagged pipe to an observed vessel nozzle |
| flow_element | A divided capsule with an F function, a vertical signal to a venturi profile on a tagged orifice or venturi, and a visible horizontal process connection |

These are local conventions, not universal symbol definitions. The check uses the function already recorded in the model. It does not verify the printed tag, process direction, or actual service. It cannot add a missing flange, bridge a gap, or correct a mistaken line type.

## Limits and provenance

Use the exact sheet crop, at one pixel per drawing unit with a top-left origin. Dimensions must match. The caller must establish registration and source identity. A matching size alone cannot do this. The detector expects opaque dark strokes, straight runs, clear whitespace and a scale similar to the small test fixtures. Noise, shading, rotations, dashed strokes, partial symbols and custom artwork can prevent a match.

Each finding records the endpoints, enabled rules, screening version, dimensions, a hash of decoded RGBA pixels and a hash of the serialized in-memory model. These identify the inputs used for the snapshot. They do not authenticate the drawing. Discard the view after editing or changing the image and repeat the check.

For a missing inline component, see [Reviewing an omitted flange](INLINE_REVIEW.md).
