import argparse
import hmac
import json
import re
import secrets
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import BrowserContext, Page, Route, sync_playwright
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


def url_origin(value: str) -> str:
    if not isinstance(value, str) or any(
        character.isspace() or ord(character) < 32 or ord(character) == 127
        for character in value
    ):
        raise ValueError("URL must be an absolute HTTP(S) URL without credentials.")
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise ValueError("URL must be an absolute HTTP(S) URL without credentials.") from None
    if (
        parsed.scheme not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or "\\" in parsed.netloc
    ):
        raise ValueError("URL must be an absolute HTTP(S) URL without credentials.")
    try:
        hostname = hostname.encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise ValueError("URL contains an invalid hostname.") from None
    if ":" in hostname:
        hostname = f"[{hostname}]"
    if port is not None and port != (443 if parsed.scheme == "https" else 80):
        hostname = f"{hostname}:{port}"
    return f"{parsed.scheme}://{hostname}"


def validate_allowed_origin(value: str) -> str:
    origin = url_origin(value)
    parsed = urlsplit(value)
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError("Approved origins must not include a path, query, or fragment.")
    return origin


def install_navigation_guard(context: BrowserContext, allowed_origins: set[str]) -> None:
    def guard(route: Route) -> None:
        if route.request.is_navigation_request():
            try:
                allowed = url_origin(route.request.url) in allowed_origins
            except ValueError:
                allowed = False
            if not allowed:
                route.abort("blockedbyclient")
                return
        route.continue_()

    context.route("**/*", guard)


class BrowserController:
    def __init__(self, page: Page, allowed_origins: set[str] | None = None) -> None:
        self.page = page
        self.allowed_origins = allowed_origins

    def ensure_allowed(self) -> None:
        if self.allowed_origins is not None:
            if url_origin(self.page.url) not in self.allowed_origins:
                raise ValueError(
                    "Page left the approved origins; inspection and actions are blocked. "
                    "HTTP redirects may already have reached an unapproved origin."
                )

    def validate_url(self, url: str) -> str:
        if self.allowed_origins is None:
            return validate_x_url(url)
        if url_origin(url) not in self.allowed_origins:
            raise ValueError("URL origin is not approved for this browser session.")
        return url

    def snapshot(self) -> dict[str, Any]:
        self.ensure_allowed()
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
        self.ensure_allowed()
        locator = self._locator(selector)
        count = locator.count()
        items = locator.evaluate_all(
            """elements => elements.slice(0, 20).map(element => ({
                tag: element.tagName.toLowerCase(),
                text: (element instanceof HTMLInputElement && element.type === "password"
                    ? "" : (element.innerText || element.value || ""))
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
        self.page.goto(self.validate_url(url), wait_until="domcontentloaded", timeout=90_000)
        self.ensure_allowed()
        return {"url": self.page.url, "title": self.page.title()}

    def reload(self) -> dict[str, Any]:
        self.ensure_allowed()
        self.page.reload(wait_until="domcontentloaded", timeout=90_000)
        self.ensure_allowed()
        return {"url": self.page.url, "title": self.page.title()}

    def wait_for(self, selector: str, timeout_ms: int = 15_000) -> dict[str, Any]:
        self.ensure_allowed()
        if (
            not isinstance(timeout_ms, int)
            or isinstance(timeout_ms, bool)
            or not 1 <= timeout_ms <= 60_000
        ):
            raise ValueError("Timeout must be between 1 and 60000 milliseconds.")
        self._locator(selector).first.wait_for(state="visible", timeout=timeout_ms)
        return self.inspect(selector)

    def click(self, selector: str) -> dict[str, Any]:
        self.ensure_allowed()
        locator = self._unique_visible(selector)
        if locator.is_disabled():
            raise ValueError("The selected element is disabled.")
        locator.click(timeout=15_000)
        self.ensure_allowed()
        return {"clicked": selector, "url": self.page.url}

    def fill(self, selector: str, text: str) -> dict[str, Any]:
        self.ensure_allowed()
        if len(text) > MAX_TEXT_CHARS:
            raise ValueError(f"Text must be at most {MAX_TEXT_CHARS} characters.")
        locator = self._unique_visible(selector)
        locator.fill(text, timeout=15_000)
        self.ensure_allowed()
        return {"filled": selector}

    def type_text(self, selector: str, text: str, clear: bool = True) -> dict[str, Any]:
        self.ensure_allowed()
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
        self.ensure_allowed()
        if self.allowed_origins is None:
            return {"typed": selector, "text": locator.inner_text().strip()}
        return {"typed": selector}

    def scroll(self, direction: str, distance: int = 700) -> dict[str, Any]:
        self.ensure_allowed()
        if direction not in {"up", "down"}:
            raise ValueError("Direction must be 'up' or 'down'.")
        if not isinstance(distance, int) or isinstance(distance, bool) or not 50 <= distance <= 2_000:
            raise ValueError("Distance must be between 50 and 2000 pixels.")
        delta = distance if direction == "down" else -distance
        self.page.evaluate("(delta) => window.scrollBy(0, delta)", delta)
        self.ensure_allowed()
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
                self.server.controller.ensure_allowed()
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
                self.server.controller.ensure_allowed()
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
        description="Start a task-scoped local Playwright inspection session."
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--account", help="X username for the legacy X session")
    target.add_argument("--url", help="Initial URL for a generic inspection session")
    parser.add_argument(
        "--session", type=Path, help="Optional Playwright storage state for --url"
    )
    parser.add_argument(
        "--profile-dir", type=Path, help="Existing persistent Chromium profile for --url"
    )
    parser.add_argument(
        "--allow-origin",
        action="append",
        default=[],
        help="Additional approved origin for --url; may be supplied more than once",
    )
    parser.add_argument("--port", type=int, default=0, help="Local port (default: choose one)")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535.")
    if args.account and (args.session is not None or args.allow_origin or args.profile_dir):
        parser.error("--session, --profile-dir and --allow-origin require --url.")
    if args.session is not None and args.profile_dir is not None:
        parser.error("--session and --profile-dir cannot be combined.")
    if args.profile_dir is not None and not args.profile_dir.is_dir():
        parser.error("The specified profile directory does not exist.")

    session_file: Path | None = None
    allowed_origins: set[str] | None = None
    if args.account:
        session_file = account_session(args.account)
        initial_url = "https://x.com/home"
    else:
        try:
            allowed_origins = {url_origin(args.url)}
            allowed_origins.update(validate_allowed_origin(value) for value in args.allow_origin)
        except ValueError as error:
            parser.error(str(error))
        initial_url = args.url
        if args.session is not None:
            if not args.session.is_file():
                parser.error("The specified session file does not exist.")
            session_file = args.session
        print(
            "Warning: origin checks are best effort; HTTP redirects can reach "
            "unapproved origins before they are detected.",
            file=sys.stderr,
            flush=True,
        )

    playwright = sync_playwright().start()
    browser = None
    context = None
    account_verified = False
    server = None
    token_file_path: Path | None = None
    try:
        if args.profile_dir is not None:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(args.profile_dir),
                headless=False,
                service_workers="block",
            )
        else:
            browser = playwright.chromium.launch(headless=False)
        if allowed_origins is None:
            context = browser.new_context(storage_state=str(session_file))
        else:
            try:
                if context is None:
                    if session_file is None:
                        context = browser.new_context(service_workers="block")
                    else:
                        context = browser.new_context(
                            service_workers="block", storage_state=str(session_file)
                        )
            except PlaywrightError:
                raise RuntimeError("Unable to create the requested browser context.") from None
            install_navigation_guard(context, allowed_origins)
        try:
            page = context.new_page()
            controller = BrowserController(page, allowed_origins)
            page.goto(initial_url, wait_until="domcontentloaded", timeout=90_000)
            if args.account:
                account_switcher = page.get_by_test_id("SideNav_AccountSwitcher_Button")
                expect(
                    account_switcher.get_by_text(
                        re.compile(rf"^@{re.escape(args.account)}$", re.IGNORECASE)
                    )
                ).to_be_visible(timeout=30_000)
                account_verified = True
            else:
                controller.ensure_allowed()

            token = secrets.token_urlsafe(32)
            server = BrowserSessionServer(controller, token, args.port)
            if args.account:
                print(f"Browser session ready for @{args.account}")
            else:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", prefix="browser-session-", delete=False
                ) as token_file:
                    token_file_path = Path(token_file.name)
                    token_file.write(token)
                print("Browser session ready")
            print(f"control_url=http://127.0.0.1:{server.server_port}")
            if token_file_path is not None:
                print(f"token_file={token_file_path}")
            else:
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
                try:
                    if args.profile_dir is not None and context is not None:
                        context.close()
                    elif browser is not None:
                        browser.close()
                finally:
                    if token_file_path is not None:
                        token_file_path.unlink(missing_ok=True)
    finally:
        playwright.stop()


if __name__ == "__main__":
    main()
