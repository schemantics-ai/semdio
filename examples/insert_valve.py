"""Insert an inline valve and inspect the two resulting segments."""

from semdio import inspect_drawing

from build import water_supply

original = water_supply()
edited, new_id = original.edit("insert", "water", "HV-103", line="feed", segment=0)
edited.validate()

segments = edited.records()["connections"]
assert len(segments) == 2
assert {(row["start"], row["end"]) for row in segments} == {
    ("outlet", new_id),
    (new_id, "valve"),
}
assert {row["group"] for row in segments} == {"water"}
assert len(inspect_drawing(edited.plant)["components"]) == 1
assert len(original.records()["connections"]) == 1

for row in segments:
    start = edited.parts[row["start"]]["tag"]
    end = edited.parts[row["end"]]["tag"]
    print(f"{row['tag']}: {start} -> {end}")
