# Time to a checked DXF with JSON symbols

**With a shared reference in the prompt, Semdio reached the first accepted
pair of drawings 51.4% sooner.** The estimated session cost fell 46.7% at
observed cache rates and 38.5% with caching removed from the price model.
All three matched pairs in this condition cleared 30% on each metric.
The same CLI with a link to its guide missed the cost target.

| Median per fresh session | Direct ezdxf | Semdio | Reduction |
| --- | ---: | ---: | ---: |
| First accepted output, link only | 42.643 s | 24.700 s | 42.1% |
| Estimated USD, link only | 0.181711 | 0.128846 | 29.1% |
| Uncached USD, link only | 0.493824 | 0.550072 | −11.4% |
| First accepted output, shared reference | 43.862 s | 21.325 s | 51.4% |
| Estimated USD, shared reference | 0.186223 | 0.099277 | 46.7% |
| Uncached USD, shared reference | 0.623656 | 0.383616 | 38.5% |
| Full session, shared reference | 46.328 s | 23.631 s | 49.0% |
| Input tokens, shared reference | 70,567 | 46,045 | 34.7% |
| Output tokens, shared reference | 1,478 | 404 | 72.7% |

The shared [agent reference](../experiments/AGENT.md) lists both interfaces
and gives a small, unrelated geometry example. Both arms received the same
reference, including the suggestion to minimize unnecessary calls. Each
Semdio session in that condition used one shell call to install and inspect
files and one to write, render and check. The direct sessions used three
calls each. A shell call can contain several commands. In the link-only
condition the number of calls ranged from two to three in both arms.
The input token difference matters because each extra agent step can
resend the accumulated context. This is an observation across small batches,
not an isolated causal estimate of documentation quality.

## What was timed

Each batch ran six independent Codex CLI 0.180.0 sessions in parallel, using
`gpt-6.3-astra` at medium effort with web access, subagents and saved
memories disabled. A used ezdxf directly. C used Semdio's experimental DXF
command with `--symbols`. Both had to create an executable `./render` taking
input and output paths. Each pair received identical structured JSON,
geometry requirements and an independent checker. The Semdio arm got a
source checkout of the Python package and experiments. Each session
installed into its own fresh Python 3.12 environment from an offline
dependency cache. CLI launch, installation, file inspection, writing,
retries and the first successful checker call all count. Session time
includes the final response. No check required a retry.

The link-only batch used the renderer at `a28bc14`. The follow-up used the
[updated harness](../tools/agent_eval/cold.py) at `a7ac546`, after observing
the first cost shortfall. Pairs 11–16 vary positions and identifiers in one
synthetic assembly family. Each starts with three trains, a custom filter
symbol and an edited revision. The checker covers symbol geometry and reuse,
hidden tags, ports, routes, text, signal styles and ownership. All twelve
solutions passed both visible revisions and three invocations on a withheld
edit. That edit moves a valve and filter and changes two labels. The
[visual comparison](../tools/agent_eval/compare_style.py) scored 1.000000
for exact and one-pixel foreground F1 across all six pairs on the initial
sheet, edited sheet and changed pixels. This compares the arms to each
other. See [independent reference drawings](visual-cases.md) for the
separate fidelity test.

**Reuse took longer with Semdio.** Median process time for a single withheld
sheet rose from 242.5 to 298.7 ms in the first batch and 263.3 to 273.3 ms
in the second. This includes process startup and the renderer's own checks.
Semdio reads the DXF back before publishing it. External scoring is excluded.
These results describe first use with known structured inputs and a warm
package cache. They do not cover scan recognition, finding the repository,
network downloads, authoring the library or preparing the common reference.
Development costs were not metered. No production billing was observed.

## Per-session observations

The [pricing scenario](agent-cold.md) uses USD 8 per million uncached input
tokens, 0.40 per million cached input tokens and 40 per million output tokens.
Cached tokens are included in input. Uncached pricing uses the same token
counts. The reported savings compare medians within each batch. Individual
savings with the reference ranged from 40.9 to 54.6% for time, 35.4 to
47.7% for observed-cache estimates and 32.5 to 39.3% for uncached estimates.

| Arm | Pass s | Session s | Calls | Input | Cached | Output | USD | Uncached USD | Reuse ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A11 | 41.889 | 44.468 | 2 | 51990 | 39848 | 1388 | 0.1685952 | 0.47144 | 242.5 |
| A12 | 42.643 | 45.101 | 2 | 54478 | 41060 | 1450 | 0.181768 | 0.493824 | 243.1 |
| A13 | 43.194 | 46.02 | 3 | 70730 | 58038 | 1424 | 0.1817112 | 0.6228 | 233.9 |
| C11 | 25.712 | 28.557 | 3 | 66229 | 55572 | 506 | 0.1277248 | 0.550072 | 317.0 |
| C12 | 24.7 | 27.147 | 3 | 70731 | 58315 | 438 | 0.140174 | 0.583368 | 298.7 |
| C13 | 21.929 | 24.49 | 2 | 52790 | 40615 | 380 | 0.128846 | 0.43752 | 268.8 |
| A14 | 40.407 | 42.705 | 3 | 67702 | 55921 | 1404 | 0.1727764 | 0.597776 | 257.3 |
| A15 | 46.454 | 49.393 | 3 | 70567 | 57557 | 1478 | 0.1862228 | 0.623656 | 263.3 |
| A16 | 43.862 | 46.328 | 3 | 71248 | 58343 | 1528 | 0.1876972 | 0.631104 | 267.1 |
| C14 | 23.885 | 27.409 | 2 | 47990 | 38402 | 489 | 0.1116248 | 0.40348 | 296.7 |
| C15 | 21.091 | 23.328 | 2 | 45932 | 37413 | 404 | 0.0992772 | 0.383616 | 273.3 |
| C16 | 21.325 | 23.631 | 2 | 46045 | 37479 | 365 | 0.0981196 | 0.38296 | 271.8 |

## Reproduction

Use the [offline environment](agent-cold.md#reproduction) and Python 3.12
with the [style dependencies](style-visual.md#reproduce). Each `cold.py`
command launches **six paid sessions**. Choose fresh directories. For exact
link-only source contents use the Python and experiments directories from
`a28bc14`. The later checkout adds the reference file.

```sh
export PYTHONPATH=python:experiments:tools
python tools/agent_eval/cold.py out/link --declarative
python tools/agent_eval/cold.py out/guide --guide
python tools/agent_eval/compare_style.py out/link 11 12 13 --cold
python tools/agent_eval/compare_style.py out/guide 14 15 16 --cold
```

Review every generated executable, installer, wrapper and dependency before
local execution. The following commands run reviewed code. Omitting
`--replay-reviewed` checks the saved revisions only and leaves reuse unmeasured.

```sh
python tools/agent_eval/cold_report.py out/link --declarative --replay-reviewed > out/link.csv
python tools/agent_eval/cold_report.py out/guide --guide --replay-reviewed > out/guide.csv
python tools/agent_eval/cold_summary.py out/link.csv
python tools/agent_eval/cold_summary.py out/guide.csv
```
