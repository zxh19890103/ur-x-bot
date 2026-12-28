import argparse
import re
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[4]


def account_name(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", value):
        raise argparse.ArgumentTypeError("Account must be an X username (1-15 letters, digits, or underscores).")
    return value


def parse_account() -> str:
    parser = argparse.ArgumentParser(description="Manage an X account session")
    parser.add_argument("--account", type=account_name, required=True, help="X username")
    return parser.parse_args().account


def main() -> None:
    account = parse_account()
    session_file = ROOT / "state" / account / "x-session.json"
    session_file.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto("https://x.com/", wait_until="domcontentloaded")

        print(f"Sign in to X as @{account} in the browser.")
        print("After your X home timeline is visible, press Enter here.")
        input()

        context.storage_state(path=str(session_file))
        print(f"Saved X session state to {session_file}")
        browser.close()


if __name__ == "__main__":
    main()
