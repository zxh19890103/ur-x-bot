import json
import io
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
import browser_session


class FakePage:
    url = "https://x.com/home"

    @staticmethod
    def title() -> str:
        return "Home"


class FakeController:
    page = FakePage()

    @staticmethod
    def ensure_allowed() -> None:
        pass


class BrowserSessionTests(unittest.TestCase):
    def test_accepts_only_https_x_domains_without_credentials_or_ports(self) -> None:
        self.assertEqual(
            browser_session.validate_x_url("https://x.com/example/status/123"),
            "https://x.com/example/status/123",
        )
        self.assertEqual(
            browser_session.validate_x_url("https://www.youtube.com/"),
            "https://www.youtube.com/",
        )
        for url in (
            "http://x.com/home",
            "https://x.com.example.org/home",
            "https://google.com/",
            "https://user:password@x.com/home",
            "https://x.com:8443/home",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                browser_session.validate_x_url(url)

    def test_rejects_invalid_account_before_resolving_session_path(self) -> None:
        with self.assertRaises(ValueError):
            browser_session.account_session("../other-account")

    def test_generic_origins_are_exact_and_normalize_default_ports(self) -> None:
        controller = browser_session.BrowserController(
            FakePage(), {"https://example.com", "http://localhost:3000"}
        )
        self.assertEqual(
            controller.validate_url("https://EXAMPLE.com:443/path"),
            "https://EXAMPLE.com:443/path",
        )
        self.assertEqual(
            controller.validate_url("http://localhost:3000/path"),
            "http://localhost:3000/path",
        )
        for url in (
            "https://example.com.evil.test/",
            "http://example.com/",
            "https://example.com:8443/",
            "https://user:password@example.com/",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                controller.validate_url(url)
        with self.assertRaises(ValueError):
            browser_session.validate_allowed_origin("https://example.com/path")

    def test_generic_navigation_guard_blocks_unapproved_requests(self) -> None:
        context = MagicMock()
        browser_session.install_navigation_guard(context, {"https://example.com"})
        guard = context.route.call_args.args[1]
        for url, navigation, blocked in (
            ("https://example.com/page", True, False),
            ("https://elsewhere.test/page", True, True),
            ("https://cdn.test/script.js", False, False),
        ):
            route = MagicMock()
            route.request.url = url
            route.request.is_navigation_request.return_value = navigation
            guard(route)
            if blocked:
                route.abort.assert_called_once_with("blockedbyclient")
                route.continue_.assert_not_called()
            else:
                route.continue_.assert_called_once()
                route.abort.assert_not_called()

    def test_generic_controller_refuses_inspection_after_unapproved_redirect(self) -> None:
        page = MagicMock()
        page.url = "https://unapproved.test/"
        controller = browser_session.BrowserController(page, {"https://example.com"})
        with self.assertRaisesRegex(ValueError, "HTTP redirects"):
            controller.snapshot()
        page.locator.assert_not_called()

    def test_generic_navigation_detects_unapproved_redirect_after_goto(self) -> None:
        page = MagicMock()
        page.url = "https://example.com/"
        page.goto.side_effect = lambda *args, **kwargs: setattr(
            page, "url", "https://unapproved.test/"
        )
        controller = browser_session.BrowserController(page, {"https://example.com"})
        with self.assertRaisesRegex(ValueError, "HTTP redirects"):
            controller.navigate("https://example.com/redirect")
        page.title.assert_not_called()

    def test_generic_session_loads_state_without_overwriting_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory) / "session.json"
            session.write_text("{}", encoding="utf-8")
            playwright = MagicMock()
            browser = playwright.chromium.launch.return_value
            context = browser.new_context.return_value
            context.new_page.return_value.url = "https://example.com/"
            server = MagicMock()
            server.stop_requested = True
            output = io.StringIO()
            with (
                patch.object(sys, "argv", [
                    "browser_session.py", "--url", "https://example.com/",
                    "--session", str(session),
                ]),
                patch.object(browser_session, "sync_playwright") as start,
                patch.object(browser_session, "BrowserSessionServer", return_value=server),
                redirect_stdout(output),
                redirect_stderr(io.StringIO()),
            ):
                start.return_value.start.return_value = playwright
                browser_session.main()
            browser.new_context.assert_called_once_with(
                service_workers="block", storage_state=str(session)
            )
            context.storage_state.assert_not_called()
            browser.close.assert_called_once()
            self.assertEqual(session.read_text(encoding="utf-8"), "{}")
            self.assertNotIn("authorization=Bearer", output.getvalue())
            token_line = next(
                line for line in output.getvalue().splitlines() if line.startswith("token_file=")
            )
            self.assertFalse(Path(token_line.split("=", 1)[1]).exists())

    def test_generic_session_without_state_uses_fresh_context(self) -> None:
        playwright = MagicMock()
        browser = playwright.chromium.launch.return_value
        context = browser.new_context.return_value
        context.new_page.return_value.url = "https://example.com/"
        server = MagicMock()
        server.stop_requested = True
        with (
            patch.object(sys, "argv", ["browser_session.py", "--url", "https://example.com/"]),
            patch.object(browser_session, "sync_playwright") as start,
            patch.object(browser_session, "BrowserSessionServer", return_value=server),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            start.return_value.start.return_value = playwright
            browser_session.main()
        browser.new_context.assert_called_once_with(service_workers="block")
        context.storage_state.assert_not_called()

    def test_generic_session_can_use_existing_persistent_profile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            playwright = MagicMock()
            context = playwright.chromium.launch_persistent_context.return_value
            context.new_page.return_value.url = "https://example.com/"
            server = MagicMock()
            server.stop_requested = True
            with (
                patch.object(sys, "argv", [
                    "browser_session.py", "--url", "https://example.com/",
                    "--profile-dir", directory,
                ]),
                patch.object(browser_session, "sync_playwright") as start,
                patch.object(browser_session, "BrowserSessionServer", return_value=server),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                start.return_value.start.return_value = playwright
                browser_session.main()
            playwright.chromium.launch_persistent_context.assert_called_once_with(
                user_data_dir=directory, headless=False, service_workers="block"
            )
            playwright.chromium.launch.assert_not_called()
            context.route.assert_called_once()
            context.close.assert_called_once()

    def test_profile_and_storage_session_cannot_be_combined(self) -> None:
        with (
            patch.object(sys, "argv", [
                "browser_session.py", "--url", "https://example.com/",
                "--profile-dir", "/tmp/profile", "--session", "/tmp/session",
            ]),
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            browser_session.main()

    def test_legacy_account_still_verifies_and_saves_session(self) -> None:
        playwright = MagicMock()
        browser = playwright.chromium.launch.return_value
        context = browser.new_context.return_value
        server = MagicMock()
        server.stop_requested = True
        path = Path("/state/example/x-session.json")
        with (
            patch.object(sys, "argv", ["browser_session.py", "--account", "example"]),
            patch.object(browser_session, "account_session", return_value=path),
            patch.object(browser_session, "expect") as expect,
            patch.object(browser_session, "sync_playwright") as start,
            patch.object(browser_session, "BrowserSessionServer", return_value=server),
            redirect_stdout(io.StringIO()),
        ):
            start.return_value.start.return_value = playwright
            browser_session.main()
        browser.new_context.assert_called_once_with(storage_state=str(path))
        expect.return_value.to_be_visible.assert_called_once_with(timeout=30_000)
        context.storage_state.assert_called_once_with(path=str(path))

    def test_control_api_requires_bearer_token(self) -> None:
        server = browser_session.BrowserSessionServer(FakeController(), "secret-token", 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/status"
            with self.assertRaises(HTTPError) as error:
                urlopen(url, timeout=3)
            self.assertEqual(error.exception.code, 401)
            error.exception.close()

            request = Request(
                url,
                headers={"Authorization": "Bearer secret-token"},
            )
            with urlopen(request, timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(
                    json.load(response),
                    {"url": "https://x.com/home", "title": "Home"},
                )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
