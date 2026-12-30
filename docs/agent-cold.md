# First use from an offline checkout

**Median time to the first accepted pair of DXFs fell 48.8%. Estimated
session cost fell 27.4% with observed token caching, short of 30%.** All six
agents passed on their first check. All six reviewed solutions also passed
the held-out edit on each of three local replays. Each arm passed nine
distinct input sheets across three related trials.

| Median | Direct ezdxf | Semdio | Change |
| --- | ---: | ---: | ---: |
| First successful check | 43.815 s | 22.424 s | −48.8% |
| Full session | 46.343 s | 25.544 s | −44.9% |
| Shell commands | 3 | 3 | 0% |
| Output tokens | 1,526 | 485 | −68.2% |
| Estimated cost with cache | $0.195214 | $0.141738 | −27.4% |
| Estimated cost without cache | $0.636592 | $0.572816 | −10.0% |
| Held-out render process | 231.6 ms | 218.1 ms | −5.8% |

Most of the time difference appeared during agent work. Reusing the
completed programs produced much smaller differences. In pair 6 the
Semdio agent used an extra command and 25.1% more input tokens. Pricing
all inputs as uncached makes this pair **14.9% more expensive** with Semdio.
The follow-up below tests a shorter guide and a reusable CLI.

| Run | Pass s | Full s | Commands | Input | Cached subset | Output | USD estimate | Replay ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A4 | 43.815 | 46.343 | 3 | 71940 | 58183 | 1553 | 0.1954492 | 224.3 |
| C4 | 19.683 | 22.138 | 2 | 51922 | 33003 | 447 | 0.1824332 | 218.1 |
| A5 | 44.172 | 46.856 | 3 | 71944 | 58076 | 1526 | 0.1952144 | 231.6 |
| C5 | 22.424 | 25.544 | 3 | 72049 | 59744 | 485 | 0.1417376 | 223.8 |
| A6 | 39.033 | 41.804 | 2 | 55015 | 41356 | 1457 | 0.1840944 | 232.4 |
| C6 | 23.903 | 26.445 | 3 | 68847 | 57499 | 551 | 0.1358236 | 212.1 |

Costs apply the [earlier pricing scenario](agent-evaluation.md) of $8 per
million uncached input tokens, $0.40 per million cached input tokens and
$40 per million output tokens. Actual billing was unavailable. Percent
changes compare arm medians. Replay times include process startup and file
writing, exclude the external checker and use the median of three attempts.
All 16 shell commands exited successfully.

## Follow-up with the checked command

Six more fresh sessions used three new tag and position variants of the
same keel family. Both prompts now suggested at most three shell calls
instead of four. The Semdio arm started from the [short example](../experiments/QUICKSTART.md)
and used `export_cli`, which includes readback. Several inputs and the
direct comparison arm changed between studies. The results do not isolate
the effect of documentation.

| Run | First pass, s | Session, s | Shell calls | Input | Cached | Output | USD | Uncached USD | Replay, ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A7 | 37.532 | 40.254 | 2 | 55808 | 41772 | 1402 | 0.1850768 | 0.502544 | 233.9 |
| A8 | 40.341 | 42.717 | 2 | 55146 | 41410 | 1468 | 0.185172 | 0.499888 | 289.3 |
| A9 | 42.273 | 45.235 | 3 | 68643 | 56464 | 1514 | 0.1805776 | 0.609704 | 250.4 |
| C7 | 16.107 | 19.472 | 2 | 49732 | 39178 | 334 | 0.1134632 | 0.411216 | 241.8 |
| C8 | 22.141 | 24.786 | 3 | 66601 | 55884 | 446 | 0.1259296 | 0.550648 | 257.1 |
| C9 | 23.138 | 25.635 | 3 | 68753 | 56502 | 517 | 0.1412888 | 0.570704 | 243.9 |

All sessions passed on their first check. All 18 held-out invocations also
passed. Median first pass fell from 40.341 s to 22.141 s (45.1%). Median
estimated cost fell from $0.185077 to $0.125930 (32.0%). The single-pair
savings ranged from 21.8% to 38.7%. Replay took 250.4 ms versus 243.9 ms.
With all input tokens priced as uncached, the median went **up 9.6%**.
In pair 8 the extra shell call came with 11,455 more input tokens.
Both arms stayed within the three-call budget.

### Visual comparison

For both studies the original and edited sheets and their changed ink
scored 1.0 F1 at one pixel, using the [same raster settings](style-visual.md)
at six pixels per unit. Exact F1 was 1.0 except for pair 9. That pair
scored 0.988579 before, 0.989100 after and 0.986852 on the change mask.
The direct solution used separate LINEs where Semdio used closed
LWPOLYLINEs. Exploding the latter into individual strokes on diagnostic
copies produced exact F1 1.0 on both sheets. The measured results above
use the unmodified files. These comparisons establish agreement across
arms within the declared tolerance, without an independent source image.

## Scope

Three matched pairs of fresh Astra 6.3 medium sessions started with no
virtual environment. Each agent ran the same `./install` command. It created
a Python 3.12 environment and installed ezdxf 1.4.5. Arm C also built and
installed `./python[exchange]` and had the checkout's experimental renderer
and README. Arm A used ezdxf directly. The renderer lives in
`experiments/` and requires a separate import path.

The six sessions ran concurrently. All received identical task requirements
within each pair, including the [strict style rules](agent-style.md).
These were variants of the same three-train assembly, with new tags,
coordinates and a custom six-sided keel symbol with a circle and a line.
The checker reopened the original and revised DXFs and verified editable
blocks, fields, ownership, route endpoints, dimensions and styling. A third
revision changed positions and tags after the session.

Time starts at CLI launch and includes installation, exploration, code
generation and retries through the first successful check. Full-session
usage includes the reply. Cache preparation, supplying the checkout and
held-out testing were outside that clock. The installation wrapper supplied
the exact package commands. This measures a fresh environment with a warm
offline dependency cache. It excludes package discovery, downloads and
scan interpretation.

## Reproduction

The source directories supplied to C4 through C6 matched commit
`fd65193`. For a repeat, use that checkout's `python/` and `experiments/`
with the [launch harness](../tools/agent_eval/cold.py) and
[reporter](../tools/agent_eval/cold_report.py). The run used Python 3.12.16,
uv 0.13.7 and a populated default PyPI cache with ezdxf 1.4.5, fonttools
4.69.1, numpy 2.6.0, pyparsing 3.3.4 and typing-extensions 4.16.0. The
cache copier expects uv's simple-v27 and wheels-v7 layouts. Each session
gets a separate copy. The driver also needs ezdxf.

The first command below after setting the import path launches **six paid
agent sessions** with an authenticated Codex CLI. The second command
independently checks the saved outputs without invoking any agents.

```sh
export PYTHONPATH=python
python tools/agent_eval/cold.py out/agent-cold
python tools/agent_eval/cold_report.py out/agent-cold
```

Review every generated solution, wrapper and dependency before adding
`--replay-reviewed` to the report command. That option executes the
generated programs locally. Keep session logs and environments private.


For the follow-up use the checkout containing `export_cli` and the
short example. The first command launches six additional paid sessions.
The last command uses the visual comparison environment and checks saved
files only.

```sh
PYTHONPATH=python python tools/agent_eval/cold.py out/agent-quick --quick
PYTHONPATH=python python tools/agent_eval/cold_report.py out/agent-quick --quick
PYTHONPATH=python:experiments:tools python tools/agent_eval/compare_style.py out/agent-quick 7 8 9 --cold
```
