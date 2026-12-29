"""Replay a visual reader that revises a bad proposal. No external service needed."""

import hashlib

from semdio import Drawing, Review, recover, trace_adjacency


def read(request):
    box = [330, 40, 20, 20]
    if request["errors"]:
        # A real reader should inspect the original crop and use the returned index.
        assert request["errors"][-1]["index"] == 0
        box = [130, 40, 20, 20]
    return {
        "source": request["source"],
        "revision": request["revision"],
        "observations": [
            {
                "op": "observe",
                "id": "bubble7",
                "tag": "PI-107",
                "kind": "pressure_indicator",
                "group": "instrument",
                "box": box,
                "evidence": "Synthetic bubble at station 7",
            }
        ],
    }


digest = hashlib.sha256(b"synthetic exercise").hexdigest()
model, log = recover(Drawing.create("Feed"), digest, [300, 160], read)
assert log["attempts"] == 2
assert model.position("bubble7") == [140, 50]
assert not Review(model, digest).report()["ready"]
assert trace_adjacency(model)["pairs"] == []
print("Review pending", log["ids"], log["errors"])
