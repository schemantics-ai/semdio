"""Package trusted Semdio renderings for the offline, read-only viewer."""

import json
from pathlib import Path
from xml.etree import ElementTree as ET

from scene_svg import render_scene

ASSETS = Path(__file__).with_name("viewer")


def _tree(node):
    return [node.tag.split("}")[-1], node.attrib, node.text, [_tree(c) for c in node]]


def package(scene, view_box, *, stroke=0.5):
    """Use the SVG adapter for all shape, stroke and label placement."""
    root = ET.fromstring(render_scene(scene, view_box, stroke=stroke))
    groups = []
    for element in root:
        attrs = element.attrib
        if "data-id" in attrs:
            key = [attrs["data-type"], attrs["data-id"]]
        else:
            key = [
                "annotation",
                attrs.get("data-owner"),
                attrs["data-role"],
                attrs["data-index"],
            ]
        # Compare individual groups across snapshots without parsing unchanged artwork.
        groups.append(
            [
                json.dumps(key, separators=(",", ":"), ensure_ascii=False),
                json.dumps(_tree(element), separators=(",", ":")),
            ]
        )
    objects = {
        uid: {
            k: row[k] for k in ("kind", "shape", "tag", "owner", "origin", "contacts")
        }
        for uid, row in scene["objects"].items()
    }
    lines = [
        {
            k: row[k]
            for k in (
                "id",
                "tag",
                "mode",
                "start",
                "end",
                "group",
                "sourcePort",
                "targetPort",
            )
        }
        for row in scene["connections"]
    ]
    return {
        "viewBox": root.get("viewBox"),
        "fontFamily": root.get("font-family"),
        "stroke": stroke,
        "groups": groups,
        "objects": objects,
        "lines": lines,
        "pending": scene.get("pending", []),
    }


def viewer_html(title, revisions, *, selected=None):
    """Embed named snapshots without fetching scripts, fonts or model data."""
    if not revisions:
        raise ValueError("Expected at least one revision")
    payload = json.dumps(
        {"title": title, "revisions": list(revisions.items()), "selected": selected},
        allow_nan=False,
        separators=(",", ":"),
    ).replace("<", "\\u003c")

    def read(name):
        return (ASSETS / name).read_text(encoding="utf-8")

    return (
        read("index.html")
        .replace("/*STYLE*/", read("viewer.css"))
        .replace("/*CODE*/", read("viewer.js"))
        .replace("/*DATA*/", payload)
    )
