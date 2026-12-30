# Draw what you see

Use the [Sheet setup](SHEET.md) in a fresh directory. Choose the engineering kind and visible profile independently. Positions are centers in page coordinates, right and down. Size gives total width and height.

```python
from semdio_easy import Sheet

d = Sheet(size=(400, 400))
t = d.tank("T1", at=(140, 230), size=(80, 160), profile="vessel", head=20)
n = t.nozzle("N1", cap=("top", 30))
i = d.instrument("01", function="LI", at=(170, 70), size=(60, 40), profile="capsule")
d.signal(n, i, crossbar=16)
print(d.review_connections())
d.write()
```

For a vessel, head is the rise of each circular end. Use offset=(dx, dy) for known wall points. A capsule separates the function above from the editable tag below. Other profiles include box, circle, bowtie and flange. A signal crossbar marks the longest segment without adding route length.

Equivalent JSON for the observations CLI

```json
{
  "size":[400,400],
  "objects":[
    {"id":"t","kind":"tank","tag":"T1","at":[140,230],"size":[80,160],"profile":"vessel","head":20},
    {"id":"i","kind":"instrument","tag":"01","function":"LI","at":[170,70],"size":[60,40],"profile":"capsule"}
  ],
  "nozzles":[{"id":"n","owner":"t","name":"N1","cap":["top",30]}],
  "signals":[{"id":"level","from":"n","to":"i","crossbar":16}]
}
```

The nozzle link triggers a medium check. Verify against the source. Use pending=True for uncertainty. Strict export rejects review findings such as retraced segments or ambiguous instrument connections. Use strict=True on write or export, or --strict on the CLI. Check pending items separately. Passing these checks cannot establish engineering correctness.

For attached notes use `valve.note("NC", offset=(15, -40))` or put `"notes":[{"text":"NC","offset":[15,-40]}]` inside the JSON object. Sheet-level notes stay fixed.

[Engineering lists and trace](REGISTERS.md)
