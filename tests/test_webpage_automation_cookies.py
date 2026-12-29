import sys
import unittest
from pathlib import Path

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1]
        / ".agents/skills/webpage-automation/scripts"
    ),
)
from cookie_parser import parse_cookies


def cookie_row(
    domain: str = ".example.com",
    expiry: str = "2026-01-01T00:00:00Z",
    http_only: str = "✓",
    secure: str = "✓",
    same_site: str = "Lax",
    partition: str = "",
) -> str:
    return "\t".join(
        [
            "session",
            "private-value",
            domain,
            "/",
            expiry,
            "12",
            http_only,
            secure,
            same_site,
            partition,
            "",
            "Medium",
        ]
    )


class CookieParserTests(unittest.TestCase):
    def test_persistent_and_session_cookies_for_approved_domains(self) -> None:
        cookies = parse_cookies(
            cookie_row(domain=".EXAMPLE.com")
            + "\n"
            + cookie_row(
                domain="login.example.com",
                expiry="Session",
                http_only="",
                same_site="",
            ),
            {"example.com", ".login.example.com"},
        )
        self.assertEqual(cookies[0]["expires"], 1767225600)
        self.assertEqual(cookies[0]["sameSite"], "Lax")
        self.assertTrue(cookies[0]["httpOnly"])
        self.assertTrue(cookies[0]["secure"])
        self.assertNotIn("expires", cookies[1])
        self.assertNotIn("sameSite", cookies[1])
        self.assertFalse(cookies[1]["httpOnly"])

    def test_preserves_partition_key_for_approved_domain(self) -> None:
        cookies = parse_cookies(
            cookie_row(domain=".x.com", partition="https://x.com"),
            {"x.com"},
        )
        self.assertEqual(cookies[0]["partitionKey"], "https://x.com")

    def test_unapproved_or_malformed_rows_never_echo_values(self) -> None:
        invalid_rows = (
            "",
            "bad\tprivate-value",
            cookie_row(domain="login.example.com"),
            cookie_row(domain="example.com.attacker.test"),
            cookie_row(domain="..example.com"),
            cookie_row(expiry="private-value"),
            cookie_row(secure="private-value"),
            cookie_row(same_site="private-value"),
            cookie_row(partition="private-value"),
            cookie_row(domain=".example.com", partition="https://twitter.com"),
            cookie_row(domain=".example.com", partition="https://example.com/path"),
        )
        for text in invalid_rows:
            with self.subTest(case=invalid_rows.index(text)):
                with self.assertRaises(ValueError) as error:
                    parse_cookies(text, {"example.com"})
                self.assertNotIn("private-value", str(error.exception))

    def test_requires_an_explicit_domain_collection(self) -> None:
        with self.assertRaises(ValueError):
            parse_cookies(cookie_row(), set())
        with self.assertRaises(ValueError):
            parse_cookies(cookie_row(), "example.com")


if __name__ == "__main__":
    unittest.main()
