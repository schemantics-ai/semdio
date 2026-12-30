# Assembly drawing style audit

The [timed assembly experiment](agent-evaluation.md) required dashed signals
and positioned text. It left the dash lengths and text width factor open.
We subsequently chose a width factor of 1 and a repeating four-unit stroke
with a two-unit gap. **Under this additional rule, two of three direct
programs and none of the original Semdio programs passed every revision.**

| Output | Width | Stroke / gap | Sheets passing |
| --- | ---: | ---: | ---: |
| Direct A1 | 1 | 4 / 2 | 3 of 3 |
| Direct A2 | 1 | 6 / 3 | 0 of 3 |
| Direct A3 | 1 | 4 / 2 | 3 of 3 |
| Original Semdio C1–C3 | 0.83 | 8 / 4 | 0 of 9 |
| Current Semdio, explicit style, untimed | 1 | 4 / 2 | 9 of 9 |

The six original programs passed the original requirements. We reopened
their twelve saved files and replayed the same programs on six held-out
revisions. A2 missed all nine signal patterns. The original Semdio outputs
missed all 162 label widths and 27 signal patterns. Each program produced
three related sheets, so these results represent three paired trials.

We then re-exported the same nine inputs locally with the custom vane and
`export(model, {"textWidth": 1, "signalDash": [4, 2]}, shapes={"vane": vane})`.
This demonstrates that the exporter can meet this profile. These rerenders have no timing data. The fresh sessions below include
discovery of the style options.

## Fresh sessions with the stricter requirements

Six independent Astra medium sessions ran in parallel. Each pair received
the same two structured sheets and the same strict checker. Both prompts
specified the style values up front. The Semdio guide explained the two
optional arguments. The new inputs vary tags and locations within the
same assembly family. They do not test discovery of an unfamiliar plant
convention. No agent saw the later edit during development.

| Run | First pass, s | Session, s | Shell calls | Input | Cached | Output | Estimated USD | No cache, USD | Replay, ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Direct 4 | 38.155 | 41.339 | 3 | 68,402 | 56,289 | 1,487 | 0.178900 | 0.606696 | 215.3 |
| Semdio 4 | 14.685 | 18.546 | 2 | 48,604 | 38,155 | 382 | 0.114134 | 0.404112 | 239.8 |
| Direct 5 | 39.151 | 41.486 | 3 | 67,603 | 55,763 | 1,518 | 0.177745 | 0.601544 | 222.7 |
| Semdio 5 | 18.891 | 21.534 | 3 | 65,495 | 55,252 | 428 | 0.121165 | 0.541080 | 254.7 |
| Direct 6 | 38.421 | 40.802 | 3 | 70,937 | 58,246 | 1,486 | 0.184266 | 0.626936 | 229.5 |
| Semdio 6 | 14.829 | 17.087 | 2 | 45,939 | 37,327 | 371 | 0.098667 | 0.382352 | 238.0 |

Each program passed its first check and all three invocations on its later
revision. The [pixel comparison](../tools/agent_eval/compare_style.py) gave
F1 1.000000 at zero tolerance for each pair's two submitted sheets and
their changed foreground. It uses the same rasterizer for both arms at
six pixels per unit. Agreement between implementations can hide shared
mistakes. See the [separate manifold reference](style-visual.md).

Median time through the first passing check fell from 38.421 to 14.829 s
(61.4%). The full-session estimate fell 36.2% with observed caching and
33.4% at uncached prices. Pair 5 saved only 10.1% at uncached prices.
Costs use the [same scenario](agent-evaluation.md) of USD 8, 0.4 and 40 per
million uncached input, cached input and output tokens. They exclude
library development, installation and future maintenance. These are
model cost estimates. Once written, the Semdio programs took 239.8 ms
versus 222.7 ms for direct code, a 7.7% increase in median CLI runtime.

### Repeat the timed study

The first command launches six billable sessions. Run in an isolated
checkout with the dependencies from the [original study](agent-evaluation.md).
Review each solution, wrapper and imported library before opting into replay.
The last command needs the [visual test dependencies](style-visual.md).
The measured library digest was
`d7569c27b7e239dc9ca57e7172939906afb2be703f067fea8aba8bf249447c0c`.

```sh
PYTHONPATH=python python tools/agent_eval/assembly.py out/styled 4 5 6 --styled
PYTHONPATH=python python tools/agent_eval/report.py out/styled --assembly
# After reviewing the generated programs
PYTHONPATH=python python tools/agent_eval/report.py out/styled --assembly --replay-reviewed
PYTHONPATH=python:experiments:tools python tools/agent_eval/compare_style.py out/styled 4 5 6
```

## What passes

The [style checker](../tools/agent_eval/style.py) first runs the
[original acceptance checks](../tools/agent_eval/assembly_check.py) on
disk, including ownership, ports, hidden tags, reusable block geometry,
route endpoints, label placement and edit results. It then visits all 18
inserts, 27 or 28 block primitives counted per instance, 18 visible text
records, six pipes and three signals on each sheet.

It checks the Standard txt style, width, slant and mirroring, effective
linetypes, signed dash segments and cycle, global and local scales, layer
visibility, default colors and lineweights, planar geometry and polyline
widths and bulges. This is a narrow DXF record profile. It cannot establish
pixel equivalence, installed font availability or native CAD editing behavior.

## Reproduce locally

Use Python 3.12 with ezdxf from the repository root. These commands create
temporary DXFs and need no model credentials.

```sh
export PYTHONPATH=python:experiments
python tools/agent_eval/style.py --styled
python -m unittest discover -s tools/agent_eval -p 'test_style.py'
```

The tests exercise all nine current exports and twelve one-change defects.
To audit a retained assembly run, use `--archive PATH` for the twelve saved
DXFs. Add `--replay-reviewed` only after reviewing each local `py` wrapper,
`solution.py` and its dependencies. That flag executes those programs to
regenerate the held-out files. The original run folders are local artifacts.
Each JSON line reports counts and violations for one sheet. Profile failures
return exit status 1. A failed original acceptance check stops the audit.
