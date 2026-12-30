# How long does a checked equipment rename take?

Six fresh Astra sessions edited three public XML exports at Semdio revision
`d664c9c`. Semdio cut median time to the first verified edit from 28.156 to
12.892 seconds (54.2%). Median estimated session cost fell 29.6% with the
recorded cache hits and 21.2% at uncached rates. **Both cost estimates
miss the 30% target.** Both arms passed on every assigned file.

The task uses an existing drawing with a known equipment ID. It measures
the first implementation of a reusable edit, including installation, file
exploration and verification. It excludes scan interpretation, rendering
and the prior cost of developing Semdio and this experiment. The public
files had already been used to develop the library. This is a separate
test from the [DXF study](agent-json.md).

## Paired sessions

A used only Python's standard library. C used the local Semdio package.
Both prompts included the same short API description. Both installed
offline in a fresh Python 3.12 environment. All six sessions ran in
parallel with Codex CLI 0.180.0, gpt-6.3-astra, medium reasoning, no
memories or web search. Each received one XML file. The harness reports
shell invocations, including compound commands. No invocation returned
a nonzero exit code. A1 and A3 initially searched the export filename
instead of the staged input.xml, then inspected input.xml.

| File | Arm | First pass s | Turn s | Shell calls | Input | Cached | Output | USD | Uncached USD | Reuse ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C01 | A | 28.156 | 30.910 | 3 | 50,817 | 43,603 | 936 | 0.112593 | 0.443976 | 6.365 |
| C01 | C | 12.892 | 15.255 | 2 | 43,349 | 36,000 | 159 | 0.079552 | 0.353152 | 42.971 |
| C02 | A | 26.590 | 30.081 | 3 | 51,624 | 44,489 | 872 | 0.109756 | 0.447872 | 2.348 |
| C02 | C | 11.356 | 13.562 | 2 | 34,147 | 29,862 | 165 | 0.052825 | 0.279776 | 15.046 |
| DEXPI | A | 33.710 | 37.270 | 4 | 60,277 | 54,287 | 1,088 | 0.113155 | 0.525736 | 37.993 |
| DEXPI | C | 13.326 | 15.301 | 2 | 43,326 | 35,985 | 154 | 0.079282 | 0.352768 | 96.896 |

Savings use the ratio of arm medians. Individual time savings ranged
from 54.2% to 60.5%. Cost savings ranged from 29.3% to 51.9% with cache
hits and from 20.5% to 37.5% without. Prices are a fixed scenario of
$8 per million fresh input tokens, $0.40 cached and $40 output, applied
to complete turn usage. These are estimates, not billed charges.
One pair per file cannot establish run-to-run variability.

## What passed

The [checker](../tools/agent_eval/tag_check.py) pins each input digest
and four byte ranges independently of Semdio. The equipment tag, sequence
number and two bound labels must change. Everything else must remain
byte-identical, including another 2750 sequence in C02. The checker
also tests reversal, a decoy comment and rejection of missing IDs and
stale tags. All six reviewed solutions passed again after changing
the ID and increasing the replacement length.

An exploratory transfer test then ran each Proteus solution against the
other 4.1.1 export. Both Semdio solutions passed. Both direct scripts
rejected the other export. A1 expected the prefix and number to be
adjacent, so it rejected the space in K 2750. A2 looked for
TagNameAssignmentClass in label bindings and missed C01's TagName.
Transfer was outside the original acceptance criteria.

## Repeated calls

Reuse is the median of nine additional calls after verification in each
reviewed Python process. Direct code ran faster on all three files.
Semdio checks references and numeric fields throughout the document,
then parses the resulting bytes again. The direct scripts focused on
the requested fields. Equal scores on this task do not imply identical
validation scope.

After these sessions we reused the existing Proteus ID index, skipped
building the reference listing during edits and collected string offsets
only when needed. An alternating comparison against d664c9c with 30 warm
calls per version reduced median milliseconds from 56.47 to 47.26 on C01,
17.32 to 15.10 on C02 and 96.09 to 92.81 on DEXPI. Both versions passed the
original and modified fixture checks. This separate run does not change
the recorded session times or costs.

## Reproduction

Use the [two public Proteus exports](interop.md#reproduce-the-comparison)
and [reference_pid.xml](reference-visual.md). Use the current harness with
the original python/ tree to reproduce the pre-optimization comparison.
The report replays against the checkout's Python source. Keep the same
source through launch and review. Run from the repository root with
Python 3.12, uv, an authenticated Codex CLI and a fresh output path.

```sh
export PYTHONPATH=python
python tools/agent_eval/tags.py out/interop out/reference out/tags --launch
python tools/agent_eval/tag_report.py out/tags
# After reviewing each generated solution.py
python tools/agent_eval/tag_report.py out/tags --replay-reviewed >out/tags/results.csv
python tools/agent_eval/cold_summary.py out/tags/results.csv
```

Omit --launch to stage files without running paid sessions. Generated
code and session logs stay local. Review before replay because the
report executes the generated code outside the agent sandbox.
