import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]


def pick(page, name, value):
    page.check(f'input[name="{name}"][value="{value}"]')


def visit(page, name):
    page.click(f'.main-nav [href="#{name}"]')
    page.wait_for_selector(f"#page-{name}:not([hidden])")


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
    home = (root / "docs" / "index.html").as_uri()
    page.goto(home)
    # The story opens first. Every beat shows one state of the phone and the seats.
    for beat, says, seats in [
        ("1", "Booking", "0 seats"),
        ("2", "No answer", "0 seats"),
        ("4", "Booked", "1 seat"),
        ("5", "Booked", "2 seats"),
    ]:
        page.click(f'#beats [data-to="{beat}"]')
        assert says in page.inner_text("#scene .phone")
        assert page.inner_text("#scene .hall") == seats
    page.click("#next")
    assert page.locator("#slide-1 .hall b").all_text_contents() == ["1 seat", "2 seats"]
    page.click("#next")
    assert page.inner_text("#doubtCount") == "115"
    for box in page.locator("#askList input").all():
        box.check()
    assert (page.inner_text("#sureCount"), page.inner_text("#doubtCount")) == ("78", "37")
    assert (page.locator("#sure .u").count(), page.locator("#doubt .u").count()) == (78, 37)
    page.click("#next")
    assert page.locator(".card span").all_text_contents() == ["Can be two"] * 2 + ["Never two"] * 2
    page.click("#back")
    assert page.is_visible("#slide-2")
    page.go_back()
    assert page.is_visible("#slide-3")
    # A card opens the evidence behind it, and Back returns to the story.
    page.click('[data-fix="1"]')
    assert page.is_visible("#stage") and page.is_checked('input[name="mode"][value="late"]')
    page.go_back()
    assert page.is_visible("#slide-3")
    page.click('[data-fix="3"]')
    assert page.is_visible("#crash") and "stops every duplicate" in page.inner_text("#crashNote")
    visit(page, "explore")
    assert page.inner_text("#summary") == "Not sure in 115 of 115 cases"
    page.goto(home + "#receipt")
    assert page.is_checked('input[name="mode"][value="late"]')
    assert page.inner_text("#summary") == "Not sure in 57 of 167 cases"
    page.click("#reset")
    page.click("#more")
    with page.expect_download() as dl:
        page.click("#export")
    assert len(json.loads(dl.value.path().read_text())["rows"]) == 115
    for x in json.loads((root / "results/replay.json").read_text())["stats"]:
        pick(page, "cap", x["cap"])
        pick(page, "mode", x["mode"])
        pick(page, "reply", x["reply"])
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
    visit(page, "tests")
    page.click("#tab-boundary")
    rows = json.loads((root / "results/adapter.json").read_text())["runs"]["SQLite"][
        "rows"
    ]
    for c in ["2", "1"]:
        for r in ["0", "1"]:
            for g in ["0", "1"]:
                for name, val in zip(["bc", "br", "bg"], [c, r, g]):
                    pick(page, name, val)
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
                for name, val in zip(["kc", "kg", "kr"], [c, g, r]):
                    pick(page, name, val)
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
    assert "same screen, different seats" in page.inner_text("#crashNote")
    assert [
        x.strip()
        for x in page.locator("#crashRows .twin td:last-child b").all_text_contents()
    ] == ["1", "2", "2"]
    assert page.locator("#crashRows .twin").count() == 3
    visit(page, "explore")
    pick(page, "mode", "late")
    page.click("#now")
    assert page.inner_text("#summary") == "Not sure in 57 of 167 cases"
    assert "57" in page.locator("#ruleRows tr").first.inner_text()
    page.select_option("#guess0", "1")
    page.click("#checkRule")
    assert "52 right, 5 wrong, 110 open" in page.inner_text("#score")
    page.click("#bestRule")
    assert "110 right, 0 wrong, 57 open" in page.inner_text("#score")
    page.click("#reset")
    pick(page, "mode", "late")
    page.check("#settledOriginal")
    assert "can’t tell" in page.inner_text("#result")
    page.check("#original")
    assert "can tell" in page.inner_text("#result")
    # The address holds the case, so a link opens the same view.
    kept = page.inner_text("#summary"), page.inner_text("#timeline")
    page.goto("about:blank")
    page.go_back()
    assert (page.inner_text("#summary"), page.inner_text("#timeline")) == kept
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
                pick(page, "cap", cap)
                pick(page, "mode", mode)
                for _ in range(12):
                    assert not page.evaluate(clash), (width, mode, cap)
                    assert page.evaluate("document.documentElement.scrollWidth") <= width
                    if not page.is_visible("#more"):
                        break
                    page.click("#more")
        for view in ["story", "story-2", "story-3", "story-4", "explore", "crash", "boundary"]:
            page.goto(f"{home}#{view}")
            assert page.evaluate("document.documentElement.scrollWidth") <= width, (width, view)
        visit(page, "explore")
    assert not err, err
    print("18 classes, the story, links, four screen widths and exports passed")
    b.close()
