import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
with sync_playwright() as p:
    b = p.chromium.launch(
        executable_path=os.getenv("CHROMIUM_BIN"),
        args=["--disable-gpu", "--disable-dev-shm-usage"],
    )
    page = b.new_page(
        viewport={"width": 1440, "height": 920}, accept_downloads=True, reduced_motion="reduce"
    )
    err = []
    page.on("pageerror", lambda e: err.append(str(e)))
    page.on(
        "request",
        lambda r: err.append(r.url) if r.url.startswith(("https:", "http:")) else None,
    )
    page.goto((root / "docs" / "index.html").as_uri() + "#receipt")
    assert page.locator("#mode").input_value() == "late"
    assert page.inner_text("#summary").startswith("57 of 167 ")
    page.click("#reset")
    page.click('[data-step="2"]')
    assert page.locator("#mode").input_value() == "late"
    assert page.inner_text("#summary").startswith("57 of 167 ")
    page.click("#reset")
    page.click("#more")
    with page.expect_download() as dl:
        page.click("#export")
    assert len(json.loads(dl.value.path().read_text())["rows"]) == 115
    for x in json.loads((root / "results/replay.json").read_text())["stats"]:
        page.select_option("#cap", str(x["cap"]))
        page.select_option("#mode", x["mode"])
        page.select_option("#reply", x["reply"])
        page.click("#now")
        assert int(page.get_attribute("#verdict", "data-ambiguous")) == x["unresolved"]
        assert page.locator("#groups .mixed").count() == x["unresolved"]
        assert page.locator("#groups .u").count() == x["n"]
        page.click("#bestRule")
        assert ", 0 wrong, " in page.inner_text("#score")
        assert page.inner_text("#score").endswith(f" of {x['n']}.")
        page.click("#solve")
        assert page.get_attribute("#verdict", "data-ambiguous") == "0"
        assert "can tell" in page.inner_text("#result")
    page.click("#reset")
    page.click("#now")
    assert page.locator("#timeline .see strong").count() == 5
    page.select_option("#guess0", "1")
    page.click("#checkRule")
    assert "32 right, 5 wrong, 78 open" in page.inner_text("#score"), (
        page.inner_text("#score")
    )
    page.click("#bestRule")
    assert "78 right, 0 wrong, 37 open" in page.inner_text("#score")
    with page.expect_download() as dl:
        page.click("#exportRule")
    assert json.loads(dl.value.path().read_text())["maximum"] == 78
    page.click("#tab-boundary")
    rows = json.loads((root / "results/adapter.json").read_text())["runs"]["SQLite"][
        "rows"
    ]
    for c in ["2", "1"]:
        for r in ["0", "1"]:
            for g in ["0", "1"]:
                for selector, val in zip(["#bc", "#br", "#bg"], [c, r, g]):
                    page.select_option(selector, val)
                with page.expect_download() as dl:
                    page.click("#downloadBoundary")
                want = [
                    x
                    for x in rows
                    if (x["cap"], x["guard"], x["rival"]) == (int(c), int(g), int(r))
                ]
                assert json.loads(dl.value.path().read_text())["cases"] == want
                assert page.locator("#boundaryRows td:last-child b").all_text_contents() == [
                    str(x["effects"]) for x in want
                ]
    page.click("#tab-crash")
    crash = json.loads((root / "results/crash.json").read_text())["rows"]
    for c in ["1", "2"]:
        for g in ["1", "0"]:
            for r in ["before", "after"]:
                for selector, val in zip(["#kc", "#kg", "#kr"], [c, g, r]):
                    page.select_option(selector, val)
                want = [
                    x
                    for x in crash
                    if (x["cap"], x["guard"], x["retry"]) == (int(c), g == "1", r)
                ]
                assert len(want) == 6
                assert page.locator("#crashRows td:last-child b").all_text_contents() == [
                    str(x["effects"]) for x in want
                ]
                with page.expect_download() as dl:
                    page.click("#downloadCrash")
                assert json.loads(dl.value.path().read_text())["cases"] == want
    assert "look the same" in page.inner_text("#crashNote")
    assert [
        x.strip()
        for x in page.locator("#crashRows .twin td:last-child b").all_text_contents()
    ] == ["1", "2", "2"]
    assert page.locator("#crashRows .twin").count() == 3
    page.click("#reset")
    page.select_option("#mode", "late")
    page.click("#now")
    assert page.inner_text("#summary").startswith("57 of 167 ")
    page.click("#tab-rules")
    assert "57" in page.locator("#ruleRows tr").first.inner_text()
    page.select_option("#guess0", "1")
    page.click("#checkRule")
    assert "52 right, 5 wrong, 110 open" in page.inner_text("#score")
    page.click("#bestRule")
    assert "110 right, 0 wrong, 57 open" in page.inner_text("#score")
    page.click("#reset")
    page.select_option("#mode", "late")
    page.check("#settledOriginal")
    assert "can’t tell" in page.inner_text("#result")
    page.check("#original")
    assert "can tell" in page.inner_text("#result")
    # The address holds the case, so a link opens the same view.
    kept = page.inner_text("#summary"), page.inner_text("#timeline")
    page.goto("about:blank")
    page.go_back()
    assert (page.inner_text("#summary"), page.inner_text("#timeline")) == kept
    # The guided steps reach the four settings the paper describes.
    for step, start in enumerate(["115 of 115 ", "37 of 115 ", "57 of 167 ", "All 115 "]):
        page.click(f'[data-step="{step}"]')
        assert page.inner_text("#summary").startswith(start)
        assert page.get_attribute(f'[data-step="{step}"]', "aria-current") == "step"
    # Labels on the timeline never collide or leave their lane, at any width.
    clash = """() => [...document.querySelectorAll('#timeline .lane')].some(lane => {
      const t = lane.querySelector('.track').getBoundingClientRect();
      const b = [...lane.querySelectorAll('.say')].map(x => x.getBoundingClientRect());
      return b.some((p, i) => p.left < t.left - 6 || p.right > t.right + 2
        || p.top < t.top - 1 || p.bottom > t.bottom + 1
        || b.slice(i + 1).some(q => Math.min(p.right, q.right) - Math.max(p.left, q.left) > 1
          && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 1));
    })"""
    for width in [1440, 1100, 820, 375]:
        page.set_viewport_size({"width": width, "height": 820})
        for mode in ["fresh", "retain", "prune", "late", "wait"]:
            for cap in ["1", "2"]:
                page.select_option("#cap", cap)
                page.select_option("#mode", mode)
                for _ in range(12):
                    assert not page.evaluate(clash), (width, mode, cap)
                    assert page.evaluate("document.documentElement.scrollWidth") <= width
                    if not page.is_visible("#more"):
                        break
                    page.click("#more")
    page.click("#reset")
    page.click("#now")
    assert not err, err
    print("18 classes, links, guided steps, four screen widths and exports passed")
    b.close()
