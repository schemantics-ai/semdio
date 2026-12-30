"""Byte-exact checks for three pinned XML fixtures. No Semdio dependency."""

from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree as ET

# File, digest, target, old, new, three complete strings, numeric sequence.
CASES = [
    (
        "C01V04-VER.EX01.xml",
        "a2b172f04e0dcf9a668e158c6dee3b5fd0dd4e9027b572dc39e54470562b809c",
        "CentrifugalPump-1",
        "P4711",
        "P4788",
        (292029, 293981, 304913),
        305255,
    ),
    (
        "C02V03-VER.EX02.xml",
        "dfe4323c18d018caa4b28ec789b3dbee21be73c6a07c7cbd0791ceebd322113b",
        "ProcessColumn-1",
        "K 2750",
        "K 2751",
        (93038, 94370, 95073),
        93725,
    ),
    (
        "reference_pid.xml",
        "acd39c74292aef3f6f00581fc78b05814acf2318815abd28c14ebefba12fdd94",
        "CentrifugalPump1",
        "P4711",
        "P9999",
        (162718, 1008213, 1022462),
        162924,
    ),
]


def fixture(raw):
    digest = sha256(raw).hexdigest()
    return next(case for case in CASES if case[1] == digest)


def expected_bytes(raw, new):
    _, _, _, old, _, positions, seq = fixture(raw)
    edits = [(i, old, new) for i in positions] + [(seq, old[-4:], new[len(old) - 4 :])]
    for pos, before, after in sorted(edits, reverse=True):
        if raw[pos : pos + len(before)] != before.encode():
            raise ValueError("Invalid reference span")
        raw = raw[:pos] + after.encode() + raw[pos + len(before) :]
    ET.fromstring(raw)
    return raw


def check(retag, raw, held=False):
    _, _, uid, old, new, _, _ = fixture(raw)
    if held:
        new += "3"
    wanted = expected_bytes(raw, new)
    if held:
        alternate = uid + "X"
        raw, wanted = (
            x.replace(uid.encode(), alternate.encode()) for x in (raw, wanted)
        )
        uid = alternate
    output = retag(raw, uid, old, new)
    if not isinstance(output, bytes) or output != wanted:
        raise ValueError(
            "Expected only the tag, numeric sequence and two bound labels to change"
        )
    if retag(output, uid, new, old) != raw:
        raise ValueError("Reverse edit failed")
    note = f'<!-- unchanged {old} Value="{old[-4:]}" -->'.encode()
    if retag(raw + note, uid, old, new) != wanted + note:
        raise ValueError("Unrelated comment changed")
    for key, stale in [(uid + "-missing", old), (uid, "STALE")]:
        try:
            retag(raw, key, stale, new)
        except ValueError:
            continue
        raise ValueError("Missing ID or stale tag was accepted")
    return output


if __name__ == "__main__":
    from solution import retag

    Path("result.xml").write_bytes(check(retag, Path("input.xml").read_bytes()))
    print("XML_ACCEPTED")
