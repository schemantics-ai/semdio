"""Independent byte oracle for batch edits to the pinned XML samples."""

import re
from pathlib import Path

# Equipment ID stem, tag, sequence offset in Proteus and DEXPI respectively.
EQUIPMENT = [
    ("PlateHeatExchanger", "H1007", 242160, 143911),
    ("TubularHeatExchanger", "H1008", 274140, 155027),
    ("CentrifugalPump", "P4711", 305255, 162924),
    ("ReciprocatingPump", "P4712", 327309, 169975),
    ("Tank", "T4750", 351101, 184613),
]
COLUMN = [
    ("ProcessColumn-1", "K 2750", 3, 93725),
    ("TaggedColumnSection-1", "KX 2750", 3, 139122),
    ("OperatedValve-1", "H672B1V", 2, None),
    ("PipingNetworkSystem-2", "*at N3*", 1, None),
    ("PipingNetworkSystem-3", "*at P3*", 1, None),
    ("PipingNetworkSystem-4", "*at P4*", 1, None),
]


def plan(i, raw):
    fields = (
        COLUMN
        if i == 1
        else [
            (k + ("-1" if i == 0 else "1"), tag, 3, a if i == 0 else b)
            for k, tag, a, b in EQUIPMENT
        ]
    )
    edits, patches = [], []
    for key, old, count, pos in fields:
        new = re.sub(r"[0-9]+", lambda m: str(90000 + int(m[0])), old, count=1)
        edits.append((key, old, new))
        hits = list(
            re.finditer(rb'(?<=[">])' + re.escape(old.encode()) + rb'(?=["<])', raw)
        )
        if len(hits) != count:
            raise ValueError(f"Unexpected field count for {key}")
        patches.extend((m.start(), m.end(), new.encode()) for m in hits)
        if pos is not None:
            if raw[pos : pos + 4] != old[-4:].encode():
                raise ValueError("Wrong sequence offset")
            patches.append((pos, pos + 4, new[-5:].encode()))
    for a, b, v in sorted(patches, reverse=True):
        raw = raw[:a] + v + raw[b:]
    return edits, raw, len(patches)


def check(retag, raw, held=False):
    from tag_check import CASES, fixture

    edits, wanted, _ = plan(CASES.index(fixture(raw)), raw)
    if held:
        changed = []
        for uid, old, new in reversed(edits):
            raw = raw.replace(uid.encode(), (uid + "X").encode())
            wanted = wanted.replace(uid.encode(), (uid + "X").encode())
            changed.append((uid + "X", old, new))
        edits = changed
    output = retag(raw, edits.copy())
    if not isinstance(output, bytes) or output != wanted:
        raise ValueError("Unexpected tag, sequence, label or unrelated byte change")
    if retag(output, [(k, b, a) for k, a, b in edits]) != raw:
        raise ValueError("Reverse edit failed")
    note = f"<!-- keep {edits[0][1]} -->".encode()
    if retag(raw + note, edits.copy()) != wanted + note:
        raise ValueError("Changed unrelated comment")
    k, a, b = edits[-1]
    for bad in [(k + "-missing", a, b), (k, "STALE", b), edits[0]]:
        try:
            retag(raw, edits[:-1] + [bad])
        except ValueError:
            continue
        raise ValueError("Accepted missing ID, stale tag or duplicate target")
    return output


if __name__ == "__main__":
    from solution import retag

    Path("result.xml").write_bytes(check(retag, Path("input.xml").read_bytes()))
    print("XML_ACCEPTED")
