import argparse
import hmac
import json
import re
import secrets
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright
from playwright.sync_api import expect


ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = ROOT / "state"
ALLOWED_HOSTS = {
    "x.com",
    "www.x.com",
    "twitter.com",
    "www.twitter.com",
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
}
MAX_BODY_BYTES = 32_000
MAX_TEXT_CHARS = 20_000


def validate_x_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ALLOWED_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is not None
    ):
        raise ValueError("URL must use HTTPS on X or YouTube.")
    return value


class BrowserController:
    def __init__(self, page: Page) -> None:
        self.page = page

    def snapshot(self) -> dict[str, Any]:
        controls = self.page.locator(
            'button, [role="button"], [role="link"], a, [role="textbox"], textarea, input'
        ).evaluate_all(
            """elements => elements
                .filter(element => element.getClientRects().length > 0)
                .slice(0, 150)
                .map(element => ({
                    tag: element.tagName.toLowerCase(),
                    role: element.getAttribute("role"),
                    text: (element.innerText || element.getAttribute("aria-label") || "")
                        .replace(/\\s+/g, " ").trim().slice(0, 240),
                    label: element.getAttribute("aria-label"),
                    testid: element.getAttribute("data-testid"),
                    href: element.tagName === "A" ? element.href : null,
                    disabled: Boolean(element.disabled)
                        || element.getAttribute("aria-disabled") === "true"
                }))"""
        )
        return {
            "url": self.page.url,
            "title": self.page.title(),
            "text": self.page.locator("body").inner_text()[:MAX_TEXT_CHARS],
            "controls": controls,
        }

    def inspect(self, selector: str) -> dict[str, Any]:
        locator = self._locator(selector)
        count = locator.count()
        items = locator.evaluate_all(
            """elements => elements.slice(0, 20).map(element => ({
                tag: element.tagName.toLowerCase(),
                text: (element.innerText || element.value || "")
                    .replace(/\\s+/g, " ").trim().slice(0, 500),
                label: element.getAttribute("aria-label"),
                testid: element.getAttribute("data-testid"),
                href: element.tagName === "A" ? element.href : null,
                visible: element.getClientRects().length > 0,
                disabled: Boolean(element.disabled)
                    || element.getAttribute("aria-disabled") === "true"
            }))"""
        )
        return {"selector": selector, "count": count, "items": items}

    def navigate(self, url: str) -> dict[str, Any]:
        self.page.goto(validate_x_url(url), wait_until="domcontentloaded", timeout=90_000)
        return {"url": self.page.url, "title": self.page.title()}

    def reload(self) -> dict[str, Any]:
        self.page.reload(wait_until="domcontentloaded", timeout=90_000)
        return {"url": self.page.url, "title": self.page.title()}

    def wait_for(self, selector: str, timeout_ms: int = 15_000) -> dict[str, Any]:
        if (
            not isinstance(timeout_ms, int)
            or isinstance(timeout_ms, bool)
            or not 1 <= timeout_ms <= 60_000
        ):
            raise ValueError("Timeout must be between 1 and 60000 milliseconds.")
        self._locator(selector).first.wait_for(state="visible", timeout=timeout_ms)
        return self.inspect(selector)

    def click(self, selector: str) -> dict[str, Any]:
        locator = self._unique_visible(selector)
        if locator.is_disabled():
            raise ValueError("The selected element is disabled.")
        locator.click(timeout=15_000)
        return {"clicked": selector, "url": self.page.url}

    def fill(self, selector: str, text: str) -> dict[str, Any]:
        if len(text) > MAX_TEXT_CHARS:
            raise ValueError(f"Text must be at most {MAX_TEXT_CHARS} characters.")
        locator = self._unique_visible(selector)
        locator.fill(text, timeout=15_000)
        return {"filled": selector}

    def type_text(self, selector: str, text: str, clear: bool = True) -> dict[str, Any]:
        if len(text) > MAX_TEXT_CHARS:
            raise ValueError(f"Text must be at most {MAX_TEXT_CHARS} characters.")
        if not isinstance(clear, bool):
            raise ValueError("'clear' must be a boolean.")
        locator = self._unique_visible(selector)
        locator.click(timeout=15_000)
        if clear:
            modifier = "Meta" if sys.platform == "darwin" else "Control"
            locator.press(f"{modifier}+A")
            locator.press("Backspace")
        self.page.keyboard.insert_text(text)
        return {"typed": selector, "text": locator.inner_text().strip()}

    def scroll(self, direction: str, distance: int = 700) -> dict[str, Any]:
        if direction not in {"up", "down"}:
            raise ValueError("Direction must be 'up' or 'down'.")
        if not isinstance(distance, int) or isinstance(distance, bool) or not 50 <= distance <= 2_000:
            raise ValueError("Distance must be between 50 and 2000 pixels.")
        delta = distance if direction == "down" else -distance
        self.page.evaluate("(delta) => window.scrollBy(0, delta)", delta)
        return {"scrolled": direction, "distance": distance}

    def _locator(self, selector: str):
        if not isinstance(selector, str) or not selector.strip() or len(selector) > 512:
            raise ValueError("A non-empty selector of at most 512 characters is required.")
        return self.page.locator(selector)

    def _unique_visible(self, selector: str):
        locator = self._locator(selector)
        count = locator.count()
        if count != 1:
            raise ValueError(f"Expected one element for selector; found {count}.")
        if not locator.is_visible():
            raise ValueError("The selected element is not visible.")
        return locator


class BrowserSessionServer(HTTPServer):
    def __init__(self, controller: BrowserController, token: str, port: int) -> None:
        super().__init__(("127.0.0.1", port), BrowserSessionHandler)
        self.controller = controller
        self.token = token
        self.stop_requested = False
        self.timeout = 0.5


class BrowserSessionHandler(BaseHTTPRequestHandler):
    server: BrowserSessionServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        if not self._authorized():
            return
        parsed = urlsplit(self.path)
        try:
            if parsed.path == "/status":
                self._send_json(200, {
                    "url": self.server.controller.page.url,
                    "title": self.server.controller.page.title(),
                })
            elif parsed.path == "/snapshot":
                self._send_json(200, self.server.controller.snapshot())
            elif parsed.path == "/inspect":
                selector = parse_qs(parsed.query).get("selector", [""])[0]
                self._send_json(200, self.server.controller.inspect(selector))
            elif parsed.path == "/screenshot":
                self._send_bytes(200, self.server.controller.page.screenshot(), "image/png")
            else:
                self._send_json(404, {"error": "Unknown endpoint."})
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
        except PlaywrightError as error:
            self._send_json(502, {"error": str(error)})

    def do_POST(self) -> None:
        if not self._authorized():
            return
        body = self._read_json()
        if body is None:
            return
        try:
            path = urlsplit(self.path).path
            controller = self.server.controller
            if path == "/navigate":
                result = controller.navigate(self._required_string(body, "url"))
            elif path == "/reload":
                result = controller.reload()
            elif path == "/wait":
                timeout_ms = body.get("timeout_ms", 15_000)
                result = controller.wait_for(
                    self._required_string(body, "selector"),
                    timeout_ms,
                )
            elif path == "/click":
                result = controller.click(self._required_string(body, "selector"))
            elif path == "/fill":
                result = controller.fill(
                    self._required_string(body, "selector"),
                    self._required_string(body, "text", allow_empty=True),
                )
            elif path == "/type":
                result = controller.type_text(
                    self._required_string(body, "selector"),
                    self._required_string(body, "text", allow_empty=True),
                    clear=body.get("clear", True),
                )
            elif path == "/scroll":
                result = controller.scroll(
                    self._required_string(body, "direction"),
                    body.get("distance", 700),
                )
            elif path == "/close":
                self._send_json(200, {"closed": True})
                self.server.stop_requested = True
                return
            else:
                self._send_json(404, {"error": "Unknown endpoint."})
                return
            self._send_json(200, result)
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
        except PlaywrightError as error:
            self._send_json(502, {"error": str(error)})

    def _authorized(self) -> bool:
        expected = f"Bearer {self.server.token}"
        received = self.headers.get("Authorization", "")
        if hmac.compare_digest(received, expected):
            return True
        self._send_json(401, {"error": "Unauthorized."})
        return False

    def _read_json(self) -> dict[str, Any] | None:
        length = self.headers.get("Content-Length", "")
        if not length.isdigit():
            self._send_json(400, {"error": "A valid Content-Length is required."})
            return None
        if int(length) > MAX_BODY_BYTES:
            self._send_json(413, {"error": "Request body is too large."})
            return None
        try:
            body = json.loads(self.rfile.read(int(length)))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json(400, {"error": "Request body must be valid JSON."})
            return None
        if not isinstance(body, dict):
            self._send_json(400, {"error": "Request body must be a JSON object."})
            return None
        return body

    @staticmethod
    def _required_string(
        body: dict[str, Any], field: str, allow_empty: bool = False
    ) -> str:
        value = body.get(field)
        if not isinstance(value, str) or (not allow_empty and not value.strip()):
            raise ValueError(f"'{field}' must be a string.")
        return value

    def _send_json(self, status: int, result: dict[str, Any]) -> None:
        payload = json.dumps(result, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, payload, "application/json; charset=utf-8")

    def _send_bytes(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)


def account_session(account: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", account):
        raise ValueError("Account must be a valid X username.")
    session_file = STATE_DIR / account / "x-session.json"
    if not session_file.is_file():
        raise FileNotFoundError(
            f"X session not found at {session_file}. Use the x-login skill first."
        )
    return session_file


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Start a local, persistent Playwright browser session for X."
    )
    parser.add_argument("--account", required=True, help="X username with a saved session")
    parser.add_argument("--port", type=int, default=0, help="Local port (default: choose one)")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535.")

    session_file = account_session(args.account)
    playwright = sync_playwright().start()
    browser = None
    context = None
    account_verified = False
    server = None
    try:
        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context(storage_state=str(session_file))
        try:
            page = context.new_page()
            page.goto("https://x.com/home", wait_until="domcontentloaded", timeout=90_000)
            account_switcher = page.get_by_test_id("SideNav_AccountSwitcher_Button")
            expect(
                account_switcher.get_by_text(
                    re.compile(rf"^@{re.escape(args.account)}$", re.IGNORECASE)
                )
            ).to_be_visible(timeout=30_000)
            account_verified = True

            token = secrets.token_urlsafe(32)
            server = BrowserSessionServer(BrowserController(page), token, args.port)
            print(f"Browser session ready for @{args.account}")
            print(f"control_url=http://127.0.0.1:{server.server_port}")
            print(f"authorization=Bearer {token}")
            print("Use the same control URL until /close or Ctrl+C.")
            sys.stdout.flush()

            while not server.stop_requested:
                server.handle_request()
        finally:
            if server is not None:
                server.server_close()
            try:
                if account_verified and context is not None:
                    context.storage_state(path=str(session_file))
            finally:
                if browser is not None:
                    browser.close()
    finally:
        playwright.stop()


if __name__ == "__main__":
    main()
