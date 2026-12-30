# DXF appearance with known source styles

A new synthetic separation manifold tests the renderer with the geometry, text layout and style already supplied. The reference is a pair of flat DXFs authored directly in CAD coordinates in [the check](../tools/check_style_visual.py). Neither uses Semdio blocks, tags, route calculations or exported geometry. The candidate uses a custom domed vessel with a slotted baffle, a nozzle, a valve with an actuator and a two-line sensor. The edit moves the valve 48 units, replaces it with a ball valve and retags the valve, sensor and process line. Both model revisions are saved and reopened before export.

| Inputs to the renderer | Strict F1 before / after | One-pixel F1 before / after |
| --- | --- | --- |
| Default styles | 75.16% / 73.57% | 81.62% / 80.86% |
| Source text width factor 1 and signal dash 4, gap 2 | 100% / 100% | 100% / 100% |

The styled export also matched all six local regions and the mask of changed pixels exactly. DXF readback verified five objects and two connections per revision. With the default styles, the signal region scored 79.86% and the sensor region 74.26% before edits at one-pixel tolerance. This control checks sensitivity to both dash placement and text width.

Both DXFs use the same ezdxf and Matplotlib rasterizer at 1920 × 1080, six pixels per sheet unit, with no image registration. Grayscale values below 200 count as ink. F1 combines the fractions of candidate and reference ink with a counterpart, either exactly or within a 3 × 3 neighborhood. Both scores must reach 99% on the full sheet, signal, sensor, vessel, line label, valve assembly, valve tag and the full-sheet XOR change mask. One constructed example with shared font handling cannot establish accuracy on unseen scans, automatic style inference or fidelity in other CAD viewers.

## Reproduce

From the repository root with Python 3.12 and uv installed, run the following commands.

```sh
out=out/roadmap/style-visual
uv venv --python 3.12 "$out/venv"
uv pip install --python "$out/venv/bin/python" ezdxf==1.4.5 matplotlib==3.11.2 numpy==2.6.0 pillow==13.0.0
MPLCONFIGDIR="$out/cache" PYTHONPATH=python:experiments "$out/venv/bin/python" tools/check_style_visual.py "$out"
```

The output directory contains both model snapshots, six DXFs, corresponding PNGs and `results.json`.
