"""Optional browser smoke test. Install Playwright separately from app dependencies."""

import argparse
import re
import sys
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from waitress import create_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import app


def ready(page, gold=3):
    expect(page.locator("#board-map")).to_be_visible()
    expect(page.locator("#chart")).to_have_attribute("aria-busy", "false")
    expect(page.locator("[data-cell]")).to_have_count(70)
    expect(page.locator(".tile-token")).to_have_count(35 + gold)
    expect(page.locator(".harbor")).to_have_count(9)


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
            expect(page.get_by_text("First attack is a warning")).to_be_visible()
            expect(page.get_by_role("button", name="Previous board")).to_be_disabled()
            if output:
                page.screenshot(path=output / "catan-desktop.png", full_page=True, animations="disabled")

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
            opener.close()

            original_tiles = page.locator(".land-cell title").all_text_contents()
            page.get_by_role("button", name="Save", exact=True).click()
            expect(page.locator("#save")).to_have_attribute("aria-pressed", "true")
            page.get_by_role("button", name="New board", exact=True).click()
            expect(page).not_to_have_url(url)
            ready(page)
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
