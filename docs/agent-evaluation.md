# Agent rendering experiment

## Named shapes without the CLI helper

A short guide helped with this small task. In three fresh paired sessions,
the Semdio median time to a passing DXF fell **24.0%** relative to direct
ezdxf and estimated session cost fell **16.0%**. Both arms used two shell
calls. Neither saving reached the 30% goal. The longer reference took
three calls at the median and cost slightly more than direct coding.

| First use, three pairs per guide | Direct ezdxf | Semdio | Change |
| --- | ---: | ---: | ---: |
| Full reference, first pass | 23.989 s | 19.920 s | −17.0% |
| Full reference, cost | $0.12611 | $0.12747 | +1.1% |
| Full reference, cost without cache | $0.41462 | $0.55418 | +33.7% |
| Short guide, first pass | 22.560 s | 17.148 s | −24.0% |
| Short guide, cost | $0.13297 | $0.11175 | −16.0% |
| Short guide, cost without cache | $0.43002 | $0.40378 | −6.1% |

The short guide kept the reference available. It led with a small example
of named blocks. Median generated output dropped from 755 tokens for direct
coding to 420. Much of the session cost still came from input. In full
reference pair 2, Semdio took 0.355 s longer and cost 8.0% more.
The samples are small and the quick guide ran later. Provider caching and
concurrent load can affect both measures. The results support testing a
short entry point again on a larger task.

## What was measured

Within each pair both sessions had the same structured input, specification and
[acceptance checker](../tools/agent_eval/check.py). The direct agent wrote
a renderer using ezdxf. The other agent used Semdio's experimental renderer.
The [runner](../tools/agent_eval/run.py) launched paired, fresh Codex CLI
0.180.0 sessions with GPT-6.3 Astra and medium effort. Web, memory reads and
subagents were disabled. The libraries were already present. Time includes
CLI startup, exploration, coding, retries and the first observed successful
checker command. One shell call can include several programs. Cost covers
the entire turn through final response, using an illustrative USD rate of
8 per million uncached input tokens, 0.4 per million cached input tokens
and 40 per million output tokens. This is a scenario estimate, not a bill.
Setup, one-time library development and benchmark authoring are excluded.

Each sheet contains three valves and three filters sharing a custom fin
symbol. The supplied second revision moves a filter, renames a valve and
replaces another valve. Both sheets must pass disk readback for symbol
strokes, block reuse, insertion coordinates, TAG values, SEMDIO metadata,
ports and route vertices. The checker compares the same observable requirements
in both arms. It does not score label placement, SEMDIO_DISPLAY, scan
recognition, callouts, malformed inputs or full-sheet visual fidelity.

All 14 programs in the first exercise passed both supplied revisions.
After code review each
program rendered an unseen third revision three times. All 42 renders passed.
Reuse timings include process startup and writing DXF. Verification is outside
that timer. Quick-guide median reuse took 314 ms direct and 306 ms with
Semdio. This tests reuse of the program without new agent work.

## Per-session evidence

A is direct and C uses Semdio. Cached tokens are included in input.
Reuse is median milliseconds. All observed shell exit codes were zero.

| Guide | Arm | Pass s | Session s | Calls | Input | Cached | Output | USD | Reuse ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Full | A1 | 24.468 | 27.082 | 2 | 47948 | 38004 | 825 | 0.1277536 | 345.4 |
| Full | C1 | 19.92 | 22.865 | 3 | 66853 | 56146 | 484 | 0.1274744 | 258.0 |
| Full | A2 | 23.989 | 27.948 | 2 | 47749 | 37916 | 807 | 0.1261104 | 293.2 |
| Full | C2 | 24.344 | 27.441 | 3 | 68898 | 57554 | 562 | 0.1362536 | 287.2 |
| Changed | A3 | 23.186 | 25.74 | 2 | 46867 | 37490 | 763 | 0.120532 | 301.2 |
| Changed | C3 | 15.181 | 18.256 | 2 | 49477 | 38993 | 376 | 0.1145092 | 287.7 |
| Full | A4 | 22.021 | 25.292 | 2 | 48103 | 38115 | 745 | 0.12495 | 234.5 |
| Full | C4 | 16.186 | 19.65 | 2 | 48441 | 38467 | 397 | 0.1110588 | 360.5 |
| Short | A1 | 21.443 | 24.087 | 2 | 50251 | 39189 | 760 | 0.1345716 | 371.8 |
| Short | C1 | 17.148 | 19.531 | 2 | 48373 | 38425 | 420 | 0.111754 | 305.8 |
| Short | A2 | 24.618 | 27.99 | 2 | 48254 | 38186 | 755 | 0.1260184 | 313.7 |
| Short | C2 | 17.34 | 23.013 | 2 | 48365 | 38432 | 389 | 0.1103968 | 479.0 |
| Short | A4 | 22.56 | 25.842 | 2 | 50032 | 39085 | 744 | 0.13297 | 289.6 |
| Short | C4 | 15.455 | 18.463 | 2 | 48763 | 38625 | 424 | 0.113514 | 306.2 |

Pair 3 encountered a concurrent README expansion and a new validation
guard for leaders. It is retained above and excluded from matched medians.
Pair 4 repeated the comparison with the frozen library. One C4 audit stopped
because a formatter changed the local verifier while it checked file equality.
We restored the exact verifier used in all sessions and repeated the entire
audit of the original files before reporting reuse.

## Separate exercise with block_cli

The [block CLI guide](../tools/agent_eval/block-guide.md) describes the
two-path command and default symbols. Three new pairs used an asymmetric
crest with an off-center circle and a radius 3 ball valve. Both arms had
the same geometry specification. The direct agent still used ezdxf alone.
The Semdio agent could use the built-ins and define only the new shape.
The previous exercise specified radius 3.5. This is a separate workload,
so the difference between the two experiments cannot isolate the effect
of the helper.

All six sessions passed both supplied revisions. All 18 replays of
the third revision passed. The Semdio median first pass took **12.207 s**
versus **27.029 s** direct, a **54.8%** reduction. The median session cost
fell from $0.13405 to $0.10293, down **23.2%**. At full input price the
reduction was 27.0% ($0.54015 to $0.39446). This passes the time and command
targets for the fixture. The cost target remains open.

| Arm | Pass s | Session s | Calls | Input | Cached | Output | USD | Reuse ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A1 | 27.029 | 29.814 | 3 | 63429 | 53434 | 818 | 0.1340536 | 267.2 |
| C1 | 13.941 | 17.743 | 2 | 48083 | 38360 | 245 | 0.102928 | 243.3 |
| A2 | 22.706 | 25.121 | 2 | 50251 | 39168 | 793 | 0.1360512 | 275.7 |
| C2 | 11.456 | 14.026 | 2 | 47177 | 37907 | 279 | 0.1004828 | 214.6 |
| A4 | 27.408 | 30.161 | 3 | 63737 | 53671 | 789 | 0.1335564 | 321.7 |
| C4 | 12.207 | 15.436 | 2 | 48510 | 38573 | 259 | 0.1052852 | 285.7 |

## Repeat

Use a clean checkout with Python 3.12, ezdxf and an authenticated Codex CLI
that supports the requested model. This launches paid or quota-consuming
agent sessions. Use synthetic inputs only. Keep the raw logs local.

```sh
export PYTHONPATH=python
for pair in 1 2 4
do
  python tools/agent_eval/run.py out/agent-full "$pair"
  python tools/agent_eval/run.py out/agent-short "$pair" --quickstart
  python tools/agent_eval/run.py out/agent-block "$pair" --block-cli
done
python tools/agent_eval/report.py out/agent-full
python tools/agent_eval/report.py out/agent-short
python tools/agent_eval/report.py out/agent-block
```

Each treatment freezes the local renderer, Python package and reference
on first use. The short treatment uses [this guide](../tools/agent_eval/quickstart.md)
with the full reference under REFERENCE.md. Use fresh output directories
when changing versions. Review generated programs, wrappers and libraries
before adding `--replay-reviewed` to a reporting command. That flag
executes the generated code locally. Reporting alone reopens the existing
DXFs without executing generated code.

For a local smoke test with no agent invocation, run
`PYTHONPATH=python:experiments python -m unittest discover -s tools/agent_eval`.

These sessions used development files between commits. To approximate the
first exercise snapshot, start from the integration tree containing this report,
use experiments/README.md from 51c222e, omit the later leader type guard
and the extra loop-command option guard, and restore python/semdio/exchange.py
from 51c222e. Later revisions can change both session time and token counts.
The [reporter](../tools/agent_eval/report.py) identifies each library snapshot
by SHA-256 over sorted relative paths and content digests, excluding bytecode.

- Full guide `7cc0274a935dbbf6bacc9928ca9821916451bdd32ddc13152a1c1cb1356f2bbb`
- Short guide `88c064189428a192be3fb1fe2776d7c072bc0dd8442f972d2d36a18cf8727605`
- Changed guide `e852b2160a52527e764184546f3f1b0e91099c3c0d8e23fba39c22de3be75d42`
- Block CLI guide `5dd9340d83779cb6b0491ae7fdee4594df09f44946c0ef370bec6d42c7338056`
