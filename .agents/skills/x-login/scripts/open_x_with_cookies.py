from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, TypedDict

from playwright.sync_api import sync_playwright

from login_x import parse_account

ROOT = Path(__file__).resolve().parents[4]


class OptionalCookieFields(TypedDict, total=False):
    expires: float
    sameSite: Literal["Strict", "Lax", "None"]


class Cookie(OptionalCookieFields):
    name: str
    value: str
    domain: str
    path: str
    httpOnly: bool
    secure: bool


def parse_cookies(text: str) -> list[Cookie]:
    cookies: list[Cookie] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        row = line.split("\t")
        if (
            len(row) != 12
            or not row[0]
            or row[2].lstrip(".") not in {"x.com", "twitter.com"}
            or not row[3].startswith("/")
        ):
            raise ValueError(f"Invalid cookie format or domain on line {line_number}.")
        if row[6] not in {"", "✓"} or row[7] not in {"", "✓"}:
            raise ValueError(f"Invalid cookie flags on line {line_number}.")

        cookie: Cookie = {
            "name": row[0],
            "value": row[1],
            "domain": row[2],
            "path": row[3],
            "httpOnly": row[6] == "✓",
            "secure": row[7] == "✓",
        }
        if row[4].lower() != "session":
            try:
                expiry = datetime.fromisoformat(row[4].replace("Z", "+00:00"))
            except ValueError:
                raise ValueError(f"Invalid cookie expiry on line {line_number}.") from None
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            cookie["expires"] = expiry.timestamp()
        if row[8] == "Strict":
            cookie["sameSite"] = "Strict"
        elif row[8] == "Lax":
            cookie["sameSite"] = "Lax"
        elif row[8] == "None":
            cookie["sameSite"] = "None"
        elif row[8]:
            raise ValueError(f"Invalid SameSite value on line {line_number}.")
        cookies.append(cookie)

    if not cookies:
        raise ValueError("No cookies found.")
    return cookies


def main() -> None:
    account = parse_account()
    account_dir = ROOT / "state" / account
    cookie_file = account_dir / "raw.txt"
    session_file = account_dir / "x-session.json"
    cookies = parse_cookies(cookie_file.read_text(encoding="utf-8"))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context()
        context.add_cookies(cookies)
        page = context.new_page()
        page.goto("https://x.com/", wait_until="domcontentloaded")

        print(f"Cookies loaded. Check whether you are signed in as @{account}.")
        input(
            "If signed in, press Enter to save the session (replacing any existing "
            "session); otherwise press Ctrl+C: "
        )
        context.storage_state(path=str(session_file))
        print(f"Saved X session state to {session_file}")
        browser.close()


if __name__ == "__main__":
    main()
