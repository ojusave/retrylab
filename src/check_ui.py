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
    page = b.new_page(viewport={"width": 1440, "height": 920}, accept_downloads=True)
    err = []
    page.on("pageerror", lambda e: err.append(str(e)))
    page.on(
        "request",
        lambda r: err.append(r.url) if r.url.startswith(("https:", "http:")) else None,
    )
    page.goto((root / "docs" / "index.html").as_uri() + "#receipt")
    assert page.locator("#mode").input_value() == "late"
    assert "57 in ambiguous" in page.inner_text("#counts")
    page.click("#reset")
    page.click("#example")
    assert page.locator("#mode").input_value() == "late"
    assert "57 in ambiguous" in page.inner_text("#counts")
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
        assert int(page.locator("#summary").inner_text().split()[0]) == x["unresolved"]
        page.click("#rules summary")
        page.click("#bestRule")
        assert " · 0 wrong · " in page.inner_text("#score")
        assert str(
            sum(
                1
                for row in json.loads((root / "results/replay.json").read_text())[
                    "rows"
                ]
                if (row["cap"], row["mode"], row["reply"])
                == (x["cap"], x["mode"], x["reply"])
            )
        ) + " histories" in page.inner_text("#ruleContext")
        page.click("#rules summary")
        page.click("#solve")
        assert page.locator("#summary").inner_text().startswith("0 of")
    page.click("#reset")
    page.click("#now")
    page.click("#readings summary")
    assert page.locator("#readings tbody tr").count() == 5
    page.click("#readings summary")
    page.click("#rules summary")
    page.select_option("#guess0", "1")
    page.click("#checkRule")
    assert "32 correct · 5 wrong · 78 deferred" in page.inner_text("#score"), (
        page.inner_text("#score")
    )
    page.click("#bestRule")
    assert "78 correct · 0 wrong · 37 deferred" in page.inner_text("#score")
    with page.expect_download() as dl:
        page.click("#exportRule")
    assert json.loads(dl.value.path().read_text())["maximum"] == 78
    page.click("#rules summary")
    page.click("#boundary summary")
    page.evaluate(
        "document.querySelector('#boundary').scrollIntoView({block:'center'})"
    )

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
                assert page.locator("#boundaryRows b").all_text_contents() == [
                    str(x["effects"]) for x in want
                ]
    page.click("#crash summary")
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
                assert page.locator("#crashRows b").all_text_contents() == [
                    str(x["effects"]) for x in want
                ]
                with page.expect_download() as dl:
                    page.click("#downloadCrash")
                assert json.loads(dl.value.path().read_text())["cases"] == want
    assert "final counts are 1, 2, 2" in page.inner_text("#crashNote")
    page.click("#crash summary")
    page.click("#reset")
    page.select_option("#mode", "late")
    page.click("#now")
    assert "57 in ambiguous" in page.inner_text("#counts")
    page.click("#rules summary")
    assert "57 histories" in page.locator("#ruleRows label").first.inner_text()
    page.select_option("#guess0", "1")
    page.click("#checkRule")
    assert "52 correct · 5 wrong · 110 deferred" in page.inner_text("#score")
    page.click("#bestRule")
    assert "110 correct · 0 wrong · 57 deferred" in page.inner_text("#score")
    page.click("#rules summary")
    page.click("#finalOnly")
    assert not page.inner_text("#summary").startswith("0 of")
    page.click("#bothTimes")
    assert page.inner_text("#summary").startswith("0 of")
    page.set_viewport_size({"width": 375, "height": 820})
    page.click("#reset")
    page.click("#now")
    page.click("#rules summary")
    assert page.evaluate("document.body.scrollWidth") <= 375
    assert not err, err
    print("18 classes, mobile width, export and interaction checks passed")
    b.close()
