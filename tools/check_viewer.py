"""Exercise the self-contained viewer in a local Chromium browser."""

import argparse
import json
from pathlib import Path
from statistics import median

from playwright.sync_api import sync_playwright
from semdio import Drawing
from semdio_render import review_scene, scene_geometry
from viewer_demo import demo
from viewer_export import package, viewer_html


def dense():
    drawing = Drawing.create("Isolation")
    for i in range(240):
        x, y = 40 + 100 * (i % 12), 40 + 60 * (i // 12)
        for key, dx in [("a", 0), ("b", 54)]:
            tag = f"{key.upper()}-{i}"
            drawing.add(
                key + str(i),
                tag,
                "gate_valve",
                x + dx,
                y,
                "valve",
                displayFields=[tag],
                fieldLayout=[[0, 14, 6, 0]],
            )
        drawing.connect(
            f"link{i}",
            "a" + str(i),
            "b" + str(i),
            "s" + str(i),
            f"Water {i}",
            start_offset=[8, 0],
            end_offset=[-8, 0],
        )
    moved, _ = drawing.edit("move", "b120", [91, 655])
    return {
        name: package(scene_geometry(d), (0, 0, 1220, 1220))
        for name, d in [("Rev A", drawing), ("Rev B", moved)]
    }


def wait_paint(page):
    page.evaluate(
        "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done(true))))"
    )


def check(page, folder):
    page.goto((folder / "index.html").as_uri())
    view = page.locator("#sheet")
    assert page.locator("h2").inner_text() == "FV-10A"
    assert page.evaluate('semdio.ports("inA").in[0].position') == [440, 115]
    page.get_by_text("Piping", exact=True).click()
    assert page.locator("#summary").inner_text().startswith("4 pipe")
    assert set(
        page.eval_on_selector_all(
            "#sheet .traced[data-id]", "nodes=>nodes.map(n=>n.dataset.id)"
        )
    ) == {"isoA", "pumpA", "outA", "inA", "runA0", "runA1", "runA2", "runA3"}
    page.screenshot(path=folder / "trace.png")
    page.locator('[data-id="ctlA"]').click()
    page.get_by_text("Signal", exact=True).click()
    assert {r["id"] for r in page.evaluate('semdio.trace("ctlA","signal")')} == {
        "ctlA",
        "cmdA",
        "actA",
    }
    assert page.locator("#summary").inner_text().startswith("1 signal")
    page.locator('[data-anchor-line="runA3"] text').click()
    assert page.locator("#details").inner_text().find("runA3") >= 0
    page.locator('[data-id="actA"] polygon').click()
    assert page.locator("h2").inner_text() == "AY-10A"
    page.locator('[data-id="valveA"] polygon').click()
    assert page.locator("h2").inner_text() == "FV-10A"
    page.evaluate(
        'window.before = new Map([...document.querySelector("#sheet").children].map(n=>[n, n.outerHTML])) ; true'
    )
    page.get_by_text("Rev B", exact=True).click()
    assert page.locator("h2").inner_text() == "FV-21A"
    assert page.evaluate('semdio.ports("inA").in[0].position') == [461, 115]
    assert page.evaluate('semdio.bounds("receiver").width') == 68
    removed = page.evaluate("""() => [...before.keys()].filter(n=>!n.isConnected)
        .map(n=>n.dataset.id || n.dataset.anchorLine)""")
    assert sorted(removed) == sorted(
        ["receiver", "inA", "inB", "runA3", "runB3", "valveA", "runA3", "runB3"]
    ), removed
    assert page.evaluate("semdio.revision(1)") == 0
    page.mouse.move(2, 2)
    wait_paint(page)
    actual = view.screenshot(path=folder / "updated.png")
    page.goto((folder / "full.html").as_uri())
    wait_paint(page)
    assert actual == view.screenshot(path=folder / "full.png"), (
        "Incremental render differs from full redraw"
    )
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role("button", name="Zoom in").click()
    assert (
        page.evaluate('document.querySelector("#sheet").viewBox.baseVal.width') == 440
    )
    page.get_by_text("Fit", exact=True).click()
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    page.screenshot(path=folder / "mobile.png", full_page=True)
    page.set_viewport_size({"width": 1260, "height": 750})


def check_pending(page, folder):
    d = Drawing.create("Check shared contact")
    for uid, x in (("a", 40), ("b", 110), ("c", 180)):
        d.add(uid, uid.upper(), "gate_valve", x, 50, "valve")
    d.connect("first", "a", "b", "g", "Feed")
    d.connect("second", "a", "c", "g", "Feed")
    d.connect("trip", "b", "c", "ctrl", "Trip", mode="signal")
    snapshot = package(review_scene(d), (0, 0, 220, 100))
    source = folder / "pending.html"
    source.write_text(viewer_html("Review", {"Review": snapshot}), encoding="utf-8")
    page.goto(source.as_uri())
    assert page.locator("[data-review]").count() == 2
    assert page.evaluate('semdio.trace("a","pipe")') == [{"type": "object", "id": "a"}]
    assert page.evaluate('semdio.ports("a").out') == []
    for uid in ("first", "second", "first"):
        page.locator("#reviews").click()
        assert page.locator("[data-review].selected").get_attribute("data-id") == uid
        assert page.evaluate('id=>semdio.trace(id,"pipe","connection")', uid) == []
        assert page.locator("#modes button:disabled").count() == 3
    assert len(page.evaluate('semdio.trace("b","signal")')) == 3
    page.screenshot(path=folder / "pending.png")


def benchmark(page, path):
    paint = []
    for _ in range(5):
        fresh = page.context.browser.new_page(
            viewport={"width": 1260, "height": 750}, offline=True
        )
        fresh.goto(path.as_uri())
        paint.append(
            fresh.evaluate("""() => new Promise((resolve, reject) => {
          const timer=setTimeout(()=>reject(Error("No first contentful paint")),4000);
          const observer=new PerformanceObserver(list=>{
            for (const entry of list.getEntriesByName("first-contentful-paint")) {
              clearTimeout(timer);
              observer.disconnect();
              resolve(entry.startTime);
            }
          });
          observer.observe({type:"paint",buffered:true});
        })""")
        )
        fresh.close()
    page.goto(path.as_uri())
    wait_paint(page)
    result = page.evaluate("""async () => {
      const frames=[], patch=[], full=[], changed=new Set();
      const frame=()=>new Promise(done=>requestAnimationFrame(done));
      for(let i=0;i<32;i++) {
        // Each pair visits the same revision from its opposite. Alternate order.
        for(const rebuild of [i%2===0,i%2!==0]) {
          semdio.revision(i%2);
          await frame();
          const start=performance.now();
          const count=semdio.revision(1-i%2,rebuild);
          const t=performance.now()-start;
          await frame();
          if(i<2) continue;
          if(rebuild) full.push(t);
          else { changed.add(count); patch.push(t); frames.push(performance.now()-start); }
        }
      }
      return {patch,full,frames,changed:[...changed],groups:document.querySelector('#sheet').children.length}
    }""")

    def stats(samples):
        return [round(median(samples), 2), round(sorted(samples)[28], 2)]

    assert result["changed"] == ([8] if path.stem == "index" else [2])
    return {
        "groups": result["groups"],
        "changed": result["changed"],
        "fcp_ms": paint,
        "patch_ms": stats(result["patch"]),
        "full_ms": stats(result["full"]),
        "next_frame_ms": stats(result["frames"]),
    }


def run(folder, channel):
    folder.mkdir(parents=True, exist_ok=True)
    cases = demo()
    for file, revs, selected in [
        ("index", cases, "valveA"),
        ("full", {"Rev B": cases["Rev B"]}, "valveA"),
        ("dense", dense(), "b120"),
    ]:
        (folder / (file + ".html")).write_text(
            viewer_html("Water transfer", revs, selected=selected), encoding="utf-8"
        )
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=channel)
        page = browser.new_page(viewport={"width": 1260, "height": 750}, offline=True)
        errors = []
        page.set_default_timeout(4000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        check(page, folder)
        check_pending(page, folder)
        report = {"browser": browser.version}
        for stem in ("index", "dense"):
            report[stem] = benchmark(page, folder / (stem + ".html"))
        assert not errors, errors
        browser.close()
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--channel")
    args = parser.parse_args()
    run(args.folder.resolve(), args.channel)
