import argparse
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / ".agents/skills/x-login/scripts")
)
import open_x_with_cookies
import login_x


def cookie_row(
    *,
    domain: str = ".x.com",
    expiry: str = "2026-01-01T00:00:00Z",
    http_only: str = "✓",
    secure: str = "✓",
    same_site: str = "Lax",
) -> str:
    return "\t".join(
        ["example", "value", domain, "/", expiry, "12", http_only, secure, same_site, "", "", "Medium"]
    )


class CookieImportTests(unittest.TestCase):
    def test_parses_persistent_and_session_cookies(self) -> None:
        cookies = open_x_with_cookies.parse_cookies(
            cookie_row() + "\n" + cookie_row(expiry="Session", http_only="", same_site="")
        )
        self.assertEqual(cookies[0]["expires"], 1767225600)
        self.assertEqual(cookies[0]["sameSite"], "Lax")
        self.assertTrue(cookies[0]["httpOnly"])
        self.assertTrue(cookies[0]["secure"])
        self.assertNotIn("expires", cookies[1])
        self.assertNotIn("sameSite", cookies[1])
        self.assertFalse(cookies[1]["httpOnly"])

    def test_rejects_bad_rows_without_echoing_cookie_values(self) -> None:
        for text in ("", "bad\tprivate-value", cookie_row(domain="example.com"),
                     cookie_row(expiry="private-value"), cookie_row(secure="bad")):
            with self.subTest(text="empty" if not text else "invalid"):
                with self.assertRaises(ValueError) as error:
                    open_x_with_cookies.parse_cookies(text)
                self.assertNotIn("private-value", str(error.exception))

    def test_loads_cookies_before_navigation_and_saves_after_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            account_dir = Path(directory) / "state" / "testuser"
            account_dir.mkdir(parents=True)
            cookie_file = account_dir / "raw.txt"
            session_file = account_dir / "x-session.json"
            cookie_file.write_text(cookie_row(), encoding="utf-8")
            with (
                patch.object(open_x_with_cookies, "ROOT", Path(directory)),
                patch("sys.argv", ["open_x_with_cookies.py", "--account", "testuser"]),
                patch.object(open_x_with_cookies, "sync_playwright") as playwright,
                patch("builtins.input") as confirmation,
            ):
                context = playwright.return_value.__enter__.return_value.chromium.launch.return_value.new_context.return_value
                open_x_with_cookies.main()
                context.add_cookies.assert_called_once_with(
                    open_x_with_cookies.parse_cookies(cookie_row())
                )
                context.new_page.return_value.goto.assert_called_once_with(
                    "https://x.com/", wait_until="domcontentloaded"
                )
                calls = [call[0] for call in context.method_calls]
                self.assertLess(calls.index("add_cookies"), calls.index("new_page"))
                confirmation.assert_called_once()
                context.storage_state.assert_called_once_with(path=str(session_file))

    def test_cancellation_does_not_save_session(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cookie_file = Path(directory) / "state" / "testuser" / "raw.txt"
            cookie_file.parent.mkdir(parents=True)
            cookie_file.write_text(cookie_row(), encoding="utf-8")
            with (
                patch.object(open_x_with_cookies, "ROOT", Path(directory)),
                patch("sys.argv", ["open_x_with_cookies.py", "--account", "testuser"]),
                patch.object(open_x_with_cookies, "sync_playwright") as playwright,
                patch("builtins.input", side_effect=KeyboardInterrupt),
            ):
                context = playwright.return_value.__enter__.return_value.chromium.launch.return_value.new_context.return_value
                with self.assertRaises(KeyboardInterrupt):
                    open_x_with_cookies.main()
                context.storage_state.assert_not_called()


class ManualLoginTests(unittest.TestCase):
    def test_saves_session_after_user_confirms_login(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            session_file = Path(directory) / "state" / "testuser" / "x-session.json"
            with (
                patch.object(login_x, "ROOT", Path(directory)),
                patch("sys.argv", ["login_x.py", "--account", "testuser"]),
                patch.object(login_x, "sync_playwright") as playwright,
                patch("builtins.input") as confirmation,
            ):
                context = playwright.return_value.__enter__.return_value.chromium.launch.return_value.new_context.return_value
                login_x.main()
                context.new_page.return_value.goto.assert_called_once_with(
                    "https://x.com/", wait_until="domcontentloaded"
                )
                confirmation.assert_called_once()
                context.storage_state.assert_called_once_with(path=str(session_file))

    def test_account_name_rejects_path_traversal(self) -> None:
        with self.assertRaises(argparse.ArgumentTypeError):
            login_x.account_name("../other")


if __name__ == "__main__":
    unittest.main()
