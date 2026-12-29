"""Optional browser smoke test. Install Playwright separately from app dependencies."""

import argparse
from collections import Counter
import re
import sys
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright
from waitress import create_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import app
from boardgen.scenario import GENERATOR_VERSION, harbor_inventory


def ready(page, gold=3):
    expect(page.locator("#board-map")).to_be_visible()
    expect(page.locator("#chart")).to_have_attribute("aria-busy", "false")
    expect(page.locator("[data-cell]")).to_have_count(70)
    expect(page.locator(".tile-token")).to_have_count(35 + gold)
    version = int(parse_qs(urlsplit(page.url).query).get("v", [GENERATOR_VERSION])[0])
    expected = harbor_inventory(version).total()
    expect(page.locator(".harbor")).to_have_count(expected)
    expect(page.locator("#harbor-total")).to_have_text(str(expected))


def exercise_editor(browser, url, output, errors):
    desktop = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = desktop.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    ready(page)
    original = page.locator(".land-cell title").all_text_contents()
    original_harbors = page.locator(".harbor title").all_text_contents()
    page.get_by_role("button", name="Save", exact=True).click()
    page.get_by_role("button", name="Edit board").click()
    expect(page.locator("#board-editor")).to_be_visible()

    def tap_cell(location):
        page.locator(f"#cell-{location} .tile-ground").click()

    # Keyboard selection follows row order and supports both picks.
    page.locator("#cell-A1").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#cell-A1")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("ArrowRight")
    expect(page.locator("#cell-A2")).to_be_focused()
    page.keyboard.press("Space")
    expect(page.locator("#edit-feedback")).to_have_text("Swapped terrain at A1 and A2.")
    expect(page.locator("#edit-deltas")).to_contain_text("Main island gap unchanged")
    expect(page.locator("#edit-deltas")).to_contain_text("Whole-board gap −1 pip")
    expect(page.locator("#main-gap")).to_have_js_property("value", 8)
    expect(page.locator("#whole-gap")).to_have_js_property("value", 7)
    assert page.url != url and "edits=" in page.url
    page.get_by_role("button", name="Undo", exact=True).click()
    expect(page.locator("#edit-feedback")).to_have_text("Edit undone. Later edits were replayed.")
    assert page.locator(".land-cell title").all_text_contents() == original

    page.get_by_role("button", name="Swap tokens").click()
    tap_cell("A4")
    tap_cell("A5")
    expect(page.locator("#edit-feedback")).to_contain_text("Swapped tokens at A4 and A5.")
    expect(page.locator("#setup-warning-list")).to_contain_text("red 6/8 tokens side by side")
    assert page.locator(".land-cell title").all_text_contents() != original

    page.get_by_role("button", name="Move harbors").click()
    port = page.locator("[data-port-index='0']")
    port.locator(".harbor-badge").click()
    target = page.locator("[data-harbor-target='A4,2'] .target-hit")
    expect(target).to_be_visible()
    if output:
        page.locator(".map-card").screenshot(path=output / "catan-harbor-editor.png", animations="disabled")
    target.click()
    expect(port).to_have_attribute("data-port", "A4 · 2:1 grain harbor")
    expect(page.locator("#setup-warning-list")).to_contain_text("matches its coastal terrain")

    expect(page.locator("#edit-history-list li")).to_have_count(3)
    page.get_by_role("button", name="Undo edit 2", exact=True).click()
    expect(page.get_by_role("button", name="Restore edit 2", exact=True)).to_be_visible()
    expect(page.locator("#setup-warning-list")).not_to_contain_text("red 6/8 tokens side by side")
    expect(port).to_have_attribute("data-port", "A4 · 2:1 grain harbor")
    assert page.locator(".land-cell title").all_text_contents() == original
    page.get_by_role("button", name="Restore edit 1", exact=True).click()
    expect(page.locator("#cell-A1 title")).to_have_text("A1 · Brick · 9")
    changed_url = page.url
    edited_tiles = page.locator(".land-cell title").all_text_contents()
    edited_harbors = page.locator(".harbor title").all_text_contents()
    if output:
        page.locator(".map-card").screenshot(path=output / "catan-editor.png", animations="disabled")
    page.get_by_role("button", name="Save", exact=True).click()
    page.get_by_role("button", name="Share", exact=True).click()
    expect(page.get_by_label("Board link")).to_have_value(changed_url)
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_role("button", name="Reset to original").click()
    expect(page.locator("#board-id")).to_contain_text("Original layout")
    expect(page.locator("#edit-history-list li[data-active=false]")).to_have_count(3)
    expect(page.locator("#setup-warnings")).to_be_hidden()
    assert page.locator(".land-cell title").all_text_contents() == original
    assert page.locator(".harbor title").all_text_contents() == original_harbors
    page.get_by_role("button", name="Done", exact=True).click()
    expect(page.locator("#board-editor")).to_be_hidden()
    page.get_by_role("button", name="Previous board").click()
    expect(page).to_have_url(url)
    ready(page)
    assert page.locator(".land-cell title").all_text_contents() == original

    page.reload()
    ready(page)
    page.get_by_role("button", name="My boards").click()
    expect(page.locator("#saved-boards li")).to_have_count(2)
    page.locator("#saved-boards").get_by_role("button", name=re.compile(r"Open board 1729 \(History")).click()
    expect(page).to_have_url(changed_url)
    ready(page)
    assert page.locator(".land-cell title").all_text_contents() == edited_tiles
    assert page.locator(".harbor title").all_text_contents() == edited_harbors
    expect(page.get_by_role("button", name="Restore edit 2", exact=True)).to_be_visible()
    page.get_by_role("button", name="Edit board").click()
    expect(page.locator("#edit-comparison")).to_have_text("Compared with the generated board")
    expect(page.get_by_role("button", name="Undo", exact=True)).to_be_enabled()
    desktop.close()


def exercise_extra_harbor(browser, url, errors):
    context = browser.new_context()
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    ready(page, gold=4)
    expect(page.locator("#generic-harbor-total")).to_have_text("6")
    page.get_by_role("button", name="Edit board").click()
    page.get_by_role("button", name="Move harbors").click()
    page.get_by_label("Harbor", exact=True).select_option("10")
    destination = page.get_by_label("Coastal edge", exact=True)
    destination.select_option(index=1)
    coast = destination.input_value().split(",")[0]
    page.get_by_role("button", name="Move", exact=True).click()
    expect(page.locator("#edit-history-list li")).to_have_count(1)
    assert "edits=ha" in page.url
    expect(page.locator("[data-port-index='10']")).to_have_attribute("data-port", re.compile(r"^" + coast + " ·"))
    edited = page.url
    page.get_by_role("button", name="Save", exact=True).click()
    page.goto(url)
    ready(page, gold=4)
    page.get_by_role("button", name="My boards").click()
    page.locator("#saved-boards").get_by_role("button", name=re.compile(r"Open board \d+ \(History")).click()
    expect(page).to_have_url(edited)
    ready(page, gold=4)
    expect(page.locator("[data-port-index='10']")).to_have_attribute("data-port", re.compile(r"^" + coast + " ·"))
    context.close()


def exercise_opening_focus(browser, url, output, errors):
    desktop = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = desktop.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    ready(page, gold=4)
    page.get_by_role("button", name="Edit board", exact=True).click()
    page.get_by_role("button", name="Move island tiles").click()
    source = page.locator('.land-cell:not([data-island="0"])').first
    origin = source.get_attribute("data-cell")
    pieces = source.locator("title").text_content().split(" · ", 1)[1]
    source.click()
    expect(page.locator("#edit-hint")).to_contain_text("Pick a highlighted sea hex")
    target = page.locator('.water-cell[role="button"]').first
    destination = target.get_attribute("data-cell")
    target.focus()
    page.keyboard.press("Escape")
    expect(page.locator(f"#cell-{origin}")).to_be_focused()
    page.keyboard.press("Enter")
    target.focus()
    if output:
        page.locator(".map-card").screenshot(path=output / "catan-island-move.png", animations="disabled")
    with page.expect_response(lambda response: "relocate=" in response.url) as move:
        page.keyboard.press("Space")
    expect(page.locator("#edit-history-list li")).to_have_count(1)
    expect(page.locator(f"#cell-{origin} title")).to_have_text(origin + " · Sea")
    expect(page.locator(f"#cell-{destination} title")).to_have_text(destination + " · " + pieces)
    assert "edits=m" in page.url
    moved = move.value.json()
    edited = page.url
    page.get_by_role("button", name="Done", exact=True).click()
    original = page.locator(".land-cell title").all_text_contents()
    original_coast = page.locator(".land-cell").evaluate_all("(nodes) => nodes.map(node => node.dataset.cell)")
    harbors = page.locator(".harbor title").all_text_contents()
    page.get_by_text("Starting resource balance", exact=True).click()
    panel = page.locator("#focus-panel")
    expect(panel.get_by_role("slider")).to_have_count(5)
    panel.get_by_role("slider", name="Lumber", exact=True).press("End")
    panel.get_by_role("slider", name="Wool", exact=True).press("End")
    assert page.locator(".land-cell title").all_text_contents() == original
    with page.expect_response(lambda response: "focus=24224" in response.url) as fresh:
        panel.get_by_role("button", name="Rebalance", exact=True).click()
    expect(panel.locator("#focus-feedback")).to_have_text(
        "Main island rebalanced. Use Edit history to undo this change."
    )
    ready(page, gold=4)
    result = fresh.value.json()
    main = result["balance"]["main_production"]
    expect(page.locator("#main-gap")).to_have_js_property("value", main["spread"])
    for resource, pips in main["pips"].items():
        expect(page.locator(f"#main-total-{resource}")).to_have_text(str(pips))
    for note in result.get("focus_notes", []):
        expect(panel.locator("#focus-notes")).to_contain_text(note)
    assert result["opening_focus"]["wood"] == result["opening_focus"]["sheep"] == 2
    assert page.locator(".harbor title").all_text_contents() == harbors
    assert page.locator(".land-cell").evaluate_all("(nodes) => nodes.map(node => node.dataset.cell)") == original_coast
    assert result["harbors"] == moved["harbors"]
    assert [t for t in result["tiles"] if t["island"] != 0] == [t for t in moved["tiles"] if t["island"] != 0]
    changed = page.locator(".land-cell title").all_text_contents()
    assert changed != original
    expect(page.locator("#edit-history-list li")).to_have_count(2)
    focused = page.url
    query = parse_qs(urlsplit(focused).query)
    assert query["board"] == parse_qs(urlsplit(url).query)["board"]
    assert query["edits"] == [result["edits"]]
    assert result["edits"].startswith(moved["edits"] + "c24224")
    if output:
        panel.screenshot(path=output / "catan-opening-focus.png", animations="disabled")
    page.get_by_role("button", name="Share", exact=True).click()
    expect(page.get_by_label("Board link")).to_have_value(focused)
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_role("button", name="Save", exact=True).click()
    page.get_by_role("button", name="Previous board").click()
    expect(page).to_have_url(edited)
    ready(page, gold=4)
    assert page.locator(".land-cell title").all_text_contents() == original
    expect(page.locator("#edit-history-list li")).to_have_count(1)
    page.reload()
    ready(page, gold=4)
    page.get_by_role("button", name="My boards").click()
    saved = page.locator("#saved-boards").get_by_role("button", name=re.compile(r"Open board \d+ \(History"))
    saved.click()
    expect(page).to_have_url(focused)
    ready(page, gold=4)
    assert page.locator(".land-cell title").all_text_contents() == changed
    if not panel.evaluate("(el) => el.open"):
        page.get_by_text("Starting resource balance", exact=True).click()
    expect(panel.get_by_role("slider", name="Wool", exact=True)).to_have_value("2")
    page.get_by_role("button", name="Undo edit 2", exact=True).click()
    expect(page.get_by_role("button", name="Restore edit 2", exact=True)).to_be_visible()
    assert page.locator(".land-cell title").all_text_contents() == original
    assert page.locator(".harbor title").all_text_contents() == harbors
    desktop.close()

    phone = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    page = phone.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(focused)
    ready(page, gold=4)
    panel = page.locator("#focus-panel")
    expect(panel.get_by_role("slider", name="Lumber", exact=True)).to_have_value("2")
    panel.get_by_role("slider", name="Grain", exact=True).press("Home")
    expect(panel.locator("#focus-preview")).to_contain_text("Large priority differences")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth"), "Mobile priorities overflow"
    panel.get_by_role("button", name="Set all even", exact=True).tap()
    expect(panel.get_by_role("slider", name="Lumber", exact=True)).to_have_value("0")
    page.get_by_role("button", name="Edit board", exact=True).tap()
    page.get_by_role("button", name="Move island tiles", exact=True).tap()
    page.locator('.land-cell:not([data-island="0"])').first.tap()
    page.locator('.water-cell[role="button"]').first.tap()
    expect(page.locator("#edit-history-list li")).to_have_count(3)
    phone.close()


def run(channel, output):
    server = create_server(app, host="127.0.0.1", port=0)
    worker = Thread(target=server.run, daemon=True)
    worker.start()
    base_url = f"http://127.0.0.1:{server.effective_port}/"
    url = base_url + "?players=6&board=1729&v=2&gold=3"
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=channel)
            desktop = browser.new_context(viewport={"width": 1440, "height": 1000}, permissions=["clipboard-read", "clipboard-write"])
            page = desktop.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            ready(page)
            expect(page.locator("#opening-pct")).not_to_have_text("—")
            expect(page.get_by_role("meter", name="Main island balance")).to_have_attribute("aria-valuetext", "8 pip gap")
            expect(page.get_by_role("meter", name="Whole-board production")).to_have_attribute("aria-valuetext", "8 pip gap")
            expect(page.get_by_text("First attack is a warning")).to_be_visible()
            expect(page.get_by_role("button", name="Previous board")).to_be_disabled()
            if output:
                page.screenshot(path=output / "catan-desktop.png", full_page=True, animations="disabled")
                page.locator(".scores").screenshot(path=output / "catan-balance.png", animations="disabled")

            page.get_by_role("button", name="Terrain", exact=True).click()
            expect(page.locator(".tile-token:visible")).to_have_count(0)
            expect(page.locator(".harbor:visible")).to_have_count(0)
            page.get_by_role("button", name="Numbers", exact=True).click()
            expect(page.locator(".tile-token:visible")).to_have_count(38)
            page.emulate_media(media="print")
            expect(page.locator(".harbor:visible")).to_have_count(9)
            if output:
                pdf = page.pdf(path=output / "catan-board.pdf", print_background=True, prefer_css_page_size=True)
                assert len(re.findall(rb"/Type /Page\b", pdf)) == 1, "The printable board should fit on one page"
            page.emulate_media(media="screen")
            page.get_by_role("button", name="Full board", exact=True).click()
            expect(page.locator(".harbor:visible")).to_have_count(9)
            page.locator(".harbor-badge").first.click()
            expect(page.locator("#tile-info")).to_contain_text("harbor")
            page.get_by_label("Show coordinates").check()
            expect(page.locator(".tile-coordinate:visible")).to_have_count(70)
            page.get_by_label("Show coordinates").uncheck()

            page.get_by_role("button", name="Share", exact=True).click()
            expect(page.get_by_role("dialog")).to_be_visible()
            expect(page.get_by_label("Board link")).to_have_value(url)
            page.get_by_role("button", name="Copy link").click()
            expect(page.locator("#share-feedback")).to_have_text("Copied")
            page.get_by_role("button", name="Close", exact=True).click()
            opener = desktop.new_page()
            opener.goto(url)
            ready(opener)
            assert opener.locator(".land-cell title").all_text_contents() == page.locator(".land-cell title").all_text_contents()
            legacy_url = base_url + "?players=6&board=1729&v=1"
            opener.goto(legacy_url)
            ready(opener)
            expect(opener).to_have_url(legacy_url)
            expect(opener.locator("#legacy-board")).to_be_visible()
            expect(opener.locator("#cell-A6 title")).to_contain_text("Gold · 12")
            expect(opener.get_by_role("button", name="Edit board")).to_be_enabled()
            opener.close()

            original_tiles = page.locator(".land-cell title").all_text_contents()
            page.get_by_role("button", name="Save", exact=True).click()
            expect(page.locator("#save")).to_have_attribute("aria-pressed", "true")
            with page.expect_response(lambda response: "/api/boards?" in response.url) as fresh:
                page.get_by_role("button", name="New board", exact=True).click()
            expect(page).not_to_have_url(url)
            ready(page)
            data = fresh.value.json()
            assert data["version"] == GENERATOR_VERSION
            islands = {(tile["x"], tile["y"]): tile["island"] for tile in data["tiles"]}
            assert Counter(islands[port["x"], port["y"]] for port in data["harbors"]) == {0: 6, 1: 1, 2: 1, 3: 1, 4: 1, 5: 1}
            expect(page.locator("#legacy-board")).to_be_hidden()
            if output:
                page.locator(".map-card").screenshot(path=output / "catan-harbor-coverage.png", animations="disabled")
            latest = page.url
            assert original_tiles != page.locator(".land-cell title").all_text_contents()
            page.get_by_role("button", name="Previous board").click()
            expect(page).to_have_url(url)
            ready(page)
            assert original_tiles == page.locator(".land-cell title").all_text_contents()
            page.go_back()
            expect(page).to_have_url(latest)
            ready(page)

            gold_control = page.get_by_role("slider", name="Gold tiles")
            gold_control.press("End")
            ready(page, gold=4)
            expect(page.locator("#map-meta")).to_contain_text("4 gold")
            expect(page.locator("[data-quantity=sea]")).to_have_text("31")
            expect(page.locator("[data-token-value='11']")).to_have_text("×5")
            expect(page.locator("#number-total")).to_have_text("39")
            four_url = page.url
            four_seed = page.locator("#board-id").inner_text().split()[1]
            four_tiles = page.locator(".land-cell title").all_text_contents()
            page.get_by_role("button", name="Save", exact=True).click()
            expect(page.locator("#save")).to_have_attribute("aria-pressed", "true")
            gold_control.press("Home")
            ready(page, gold=2)
            expect(page.locator("[data-quantity=sea]")).to_have_text("33")
            expect(page.locator("[data-token-value='11']")).to_have_text("×3")
            page.reload()
            ready(page, gold=2)
            expect(gold_control).to_have_value("2")
            page.get_by_role("button", name="My boards").click()
            expect(page.get_by_role("dialog", name="My boards")).to_be_visible()
            expect(page.locator("#saved-boards li")).to_have_count(2)
            assert page.locator("#recent-boards li").count() >= 4
            if output:
                page.screenshot(path=output / "catan-library.png", animations="disabled")
            page.locator("#saved-boards").get_by_role("button", name=f"Open board {four_seed}", exact=True).click()
            expect(page).to_have_url(four_url)
            ready(page, gold=4)
            assert four_tiles == page.locator(".land-cell title").all_text_contents()
            page.get_by_role("button", name="My boards").click()
            page.get_by_role("button", name=f"Remove board {four_seed} from saved boards").click()
            expect(page.locator("#saved-boards li")).to_have_count(1)
            expect(page.locator("#recent-boards li").filter(has_text=f"Board {four_seed}")).to_be_visible()
            page.get_by_role("button", name="Close", exact=True).click()
            expect(page.locator("#save")).to_have_attribute("aria-pressed", "false")
            page.locator('label[for="players-five"]').click()
            expect(page.locator("#board-id")).to_contain_text("5 players")
            ready(page, gold=4)
            page.go_back()
            expect(page.locator("#board-id")).to_contain_text("6 players")
            ready(page, gold=4)

            exercise_editor(browser, url, output, errors)
            exercise_extra_harbor(
                browser, base_url + f"?players=6&board=2187474135&v={GENERATOR_VERSION}&gold=4", errors,
            )
            exercise_opening_focus(
                browser, base_url + f"?players=6&board=2187474135&v={GENERATOR_VERSION}&gold=4", output, errors,
            )

            phone = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            mobile = phone.new_page()
            mobile.on("pageerror", lambda error: errors.append(str(error)))
            mobile.goto(url)
            ready(mobile)
            assert mobile.evaluate("document.documentElement.scrollWidth === innerWidth"), "Mobile layout overflows"
            if output:
                mobile.screenshot(path=output / "catan-mobile.png", full_page=True, animations="disabled")
            mobile.get_by_role("button", name="Zoom in").tap()
            expect(mobile.locator("#chart")).to_have_attribute("data-zoom", "1.3")
            assert mobile.locator("#chart").evaluate("(el) => el.scrollWidth > el.clientWidth")
            mobile.get_by_role("button", name="Fit board to screen").tap()
            expect(mobile.locator("#chart")).to_have_attribute("data-zoom", "1")
            mobile.get_by_role("button", name="My boards").tap()
            expect(mobile.get_by_role("dialog", name="My boards")).to_be_visible()
            mobile.get_by_role("button", name="Close", exact=True).tap()
            mobile.get_by_role("button", name="Edit board").tap()
            mobile.locator("#cell-A1 .tile-ground").tap()
            mobile.locator("#cell-A2 .tile-ground").tap()
            expect(mobile.locator("#edit-feedback")).to_have_text("Swapped terrain at A1 and A2.")
            assert mobile.evaluate("document.documentElement.scrollWidth === innerWidth"), "Mobile editor overflows"
            mobile.get_by_role("button", name="Undo", exact=True).tap()
            expect(mobile.locator("#board-id")).to_contain_text("Original layout")
            mobile.locator("#cell-A6 .tile-ground").tap()
            mobile.locator("#cell-C3 .tile-ground").tap()
            expect(mobile.locator("#main-gap")).to_have_js_property("value", 5)
            expect(mobile.locator("#whole-gap")).to_have_js_property("value", 8)
            expect(mobile.locator("#edit-deltas")).to_contain_text("Main island gap −3 pips")
            mobile.get_by_role("button", name="Undo", exact=True).tap()
            expect(mobile.locator("#main-gap")).to_have_js_property("value", 8)
            mobile.get_by_role("button", name="Move harbors").tap()
            mobile.get_by_label("Harbor", exact=True).select_option("0")
            mobile.get_by_label("Coastal edge", exact=True).select_option("A4,2")
            mobile.get_by_role("button", name="Move", exact=True).tap()
            expect(mobile.locator("[data-port-index='0']")).to_have_attribute("data-port", "A4 · 2:1 grain harbor")
            mobile.goto(url.replace("v=2", "v=999"))
            expect(mobile.get_by_role("alert")).to_contain_text("generator version")
            mobile.get_by_role("button", name="New board", exact=True).click()
            ready(mobile)
            browser.close()
        if errors:
            raise AssertionError(f"Browser page errors: {errors}")
    finally:
        server.close()
    print("Desktop and mobile browser smoke checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", help="Use an installed browser such as msedge or chrome")
    parser.add_argument("--artifacts", type=Path, help="Save desktop, phone, and print previews")
    args = parser.parse_args()
    if args.artifacts:
        args.artifacts.mkdir(parents=True, exist_ok=True)
    run(args.channel, args.artifacts)
