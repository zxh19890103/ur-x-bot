import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

from playwright.sync_api import Locator, Page, expect, sync_playwright

from browser_session import BrowserController, account_session


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_ROOT = ROOT / "artifacts" / "browser-snapshots" / "youtube-sexy-dance"
SEARCH_QUERY = "Sexy Dance"
YOUTUBE_URL = "https://www.youtube.com/"


def top_visible_result(
    page: Page, viewport_height: int
) -> tuple[Locator, str, str]:
    results = page.locator("ytd-video-renderer a#video-title")
    candidates: list[tuple[float, Locator]] = []
    for index in range(results.count()):
        result = results.nth(index)
        if not result.is_visible():
            continue
        bounds = result.bounding_box()
        if bounds and 0 <= bounds["y"] < viewport_height:
            candidates.append((bounds["y"], result))
    if not candidates:
        raise RuntimeError("No video title is visible in the viewport after scrolling.")

    result = min(candidates, key=lambda candidate: candidate[0])[1]
    title = (result.inner_text() or result.get_attribute("aria-label") or "").strip()
    href = result.get_attribute("href")
    if not title or not href:
        raise RuntimeError("The top visible video result has no title or URL.")
    return result, title, urljoin(YOUTUBE_URL, href)


def replay(account: str) -> tuple[Path, Path, str, str]:
    session_file = account_session(account)
    run_dir = SNAPSHOT_ROOT / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_dir.mkdir(parents=True, exist_ok=False)
    snapshot_file = run_dir / "snapshot.json"
    screenshot_file = run_dir / "screenshot.png"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context(storage_state=str(session_file))
        try:
            page = context.new_page()
            page.goto("https://x.com/home", wait_until="domcontentloaded", timeout=90_000)
            account_switcher = page.get_by_test_id("SideNav_AccountSwitcher_Button")
            expect(
                account_switcher.get_by_text(
                    re.compile(rf"^@{re.escape(account)}$", re.IGNORECASE)
                )
            ).to_be_visible(timeout=30_000)

            page.goto(YOUTUBE_URL, wait_until="domcontentloaded", timeout=90_000)
            expect(page.locator("ytd-app")).to_be_visible(timeout=30_000)
            search_box = page.locator('input[role="combobox"]')
            expect(search_box).to_be_visible(timeout=30_000)
            search_box.fill(SEARCH_QUERY)

            search_button = page.locator('button[aria-label="Search"]:visible')
            expect(search_button).to_have_count(1)
            search_button.click()
            expect(page.locator("ytd-search")).to_be_visible(timeout=30_000)
            results = page.locator("ytd-video-renderer a#video-title")
            expect(results.first).to_be_visible(timeout=30_000)

            viewport_height = page.evaluate("() => window.innerHeight")
            if not isinstance(viewport_height, int) or viewport_height <= 0:
                raise RuntimeError("Could not determine the browser viewport height.")
            page.evaluate("(height) => window.scrollBy(0, height)", viewport_height)
            page.wait_for_timeout(500)

            result, result_title, result_url = top_visible_result(page, viewport_height)
            result.click()
            expect(page.locator("ytd-watch-flexy")).to_be_visible(timeout=30_000)
            expect(page).to_have_title(re.compile(re.escape(result_title)), timeout=30_000)
            page.wait_for_timeout(1_000)

            snapshot = BrowserController(page).snapshot()
            snapshot["captured_at"] = datetime.now(timezone.utc).isoformat()
            snapshot["search_query"] = SEARCH_QUERY
            snapshot["selected_result"] = {
                "title": result_title,
                "url": result_url,
            }
            snapshot_file.write_text(
                json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            page.screenshot(path=str(screenshot_file), full_page=False)
            context.storage_state(path=str(session_file))
            return snapshot_file, screenshot_file, result_title, result_url
        finally:
            browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Replay the YouTube search and snapshot browser workflow."
    )
    parser.add_argument("--account", required=True, help="X username with a saved session")
    args = parser.parse_args()

    snapshot_file, screenshot_file, title, url = replay(args.account)
    print(f"Selected video: {title}")
    print(f"Video URL: {url}")
    print(f"Page snapshot: {snapshot_file.relative_to(ROOT)}")
    print(f"Screenshot: {screenshot_file.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
