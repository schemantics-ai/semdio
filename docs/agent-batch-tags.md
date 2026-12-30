# One revision with multiple linked tags

Astra with Semdio reached a checked XML revision in **12.641 seconds**
at the median, compared with **36.328 seconds** for direct implementation.
All six sessions passed on their assigned file. The Semdio sessions used
two shell calls each. They saved 65.2% in time and 51.8% in estimated cost.
At uncached rates the estimated saving was 39.6%.

These are fresh sessions on the same public files as the
[single-edit comparison](agent-tags.md), with a larger edit list.
The single-edit study still misses the cost target. The measurements
cover native XML editing with a short shared API reference. They do not
establish performance on unseen drawings, scan recovery or DXF authoring.

## What the user gets

[retag_many_xml](interop.md#change-multiple-tags-together) checks each old
value against one original document. It reserves final names before writing,
so two pumps can swap names without exposing an intermediate revision.
The [public sample check](../tools/check_retag_many.py) compares the output
with independent byte patches and checks the SVG against a copy with only
the expected text changes. All edits reverse to the original bytes and
changing their order produces the same result. Stale final edits fail.
The revised DEXPI example also passed the pinned 2.0.1 XSD. Proteus 4.1.1
was not tested against an XSD here.

| Document | Targets | XML values | SVG labels | Sequential ms | Batch ms | Speedup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Proteus C01 | 5 | 20 | 10 | 216.97 | 46.18 | 4.70× |
| Proteus C02 | 6 | 13 | 5 | 90.98 | 14.16 | 6.42× |
| DEXPI reference | 5 | 20 | 10 | 494.04 | 92.79 | 5.32× |

Each time is the median of 12 calls, alternating order between a loop of
Semdio single edits and one batch call. Each approach returns identical
bytes. C01 and DEXPI include heat exchangers, two pumps and a tank.
C02 includes two equipment tags, a valve and three piping systems without
bound labels. C01 and DEXPI share a design.

## Fresh agent sessions

We used Codex CLI 0.180.0, gpt-6.3-astra, medium reasoning, six parallel
ephemeral sessions, offline installation and Python 3.12. Each pair received
the same XML, edit triples, guidance and checker. A implemented the edit
in Python's standard library. C used the local Semdio development package.
The shared prompt described the API. Both arms used compound shell calls
and every call exited successfully. Each direct session explored the XML
in two calls, including installation in the first. Semdio sessions installed
and then wrote and checked a wrapper.

| File | Arm | First pass s | Turn s | Shell calls | Input | Cached | Output | USD | Uncached USD | Reuse ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C01 | A | 39.076 | 42.086 | 3 | 71,839 | 57,961 | 1,415 | 0.190808 | 0.631312 | 6.553 |
| C01 | C | 12.641 | 15.228 | 2 | 43,606 | 36,173 | 161 | 0.080373 | 0.355288 | 38.235 |
| C02 | A | 30.179 | 33.697 | 3 | 65,730 | 54,952 | 995 | 0.148005 | 0.565640 | 2.340 |
| C02 | C | 14.614 | 18.371 | 2 | 43,701 | 36,237 | 155 | 0.080407 | 0.355808 | 13.589 |
| DEXPI | A | 36.328 | 38.854 | 3 | 67,046 | 55,496 | 1,303 | 0.166718 | 0.588488 | 38.634 |
| DEXPI | C | 12.150 | 14.498 | 2 | 43,597 | 36,163 | 166 | 0.080577 | 0.355416 | 96.413 |

Savings use the ratio of arm medians. Individual pairs saved 51.6–67.7%
in time to first passing result, 45.7–57.9% in estimated whole-turn cost
and 37.1–43.7% without caching. The fixed scenario charges $8 per million
fresh input tokens, $0.40 cached and $40 output. Actual bills and the
one-time development cost of the library and benchmark were not measured.
One pair per file cannot establish run-to-run variance.

Direct scripts ran faster on all three files once written. Reuse measures
the median of nine extra calls after review, excluding launch and imports.
Semdio also audits unrelated fields and references throughout the document.
Equal output on the assigned tasks does not imply equal validation scope.

## Transfer between two Proteus exports

All six solutions passed [byte-level checks](../tools/agent_eval/batch_check.py)
on the assigned export, including reversal, an unrelated comment and
missing, repeated or stale targets. They also passed a separate replay
with changed IDs and reversed edit order. The additional transfer check
ran each reviewed Proteus solution on the other export without rewriting it.
Both direct scripts returned XML without raising an error. A1 left all five
C02 labels unchanged and A2 left all ten C01 labels unchanged. The files
use different spellings of the binding fields. Both Semdio wrappers passed
the other file's checks. This transfer exercise is separate from the
original acceptance criteria and session timings.

## Reproduce

Use the [pinned public inputs](agent-tags.md#reproduction), the 2.0.1
schema and Python 3.12 with lxml. The first command measures the APIs
without model calls. The second starts six sessions on an authenticated
Codex CLI. Omit --launch to stage a dry run instead.

```sh
export PYTHONPATH=python
python tools/check_retag_many.py out/interop out/reference out/DEXPI_XML_Schema.xsd --rounds 12
python tools/agent_eval/tags.py out/interop out/reference out/many --batch --launch
python tools/agent_eval/tag_report.py out/many --batch
# Review every generated solution before running code outside the agent sandbox.
python tools/agent_eval/tag_report.py out/many --batch --replay-reviewed >out/many/results.csv
python tools/agent_eval/cold_summary.py out/many/results.csv
```

Keep the same Python source through launch and replay. Retain logs locally.
