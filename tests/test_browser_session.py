import json
import sys
import threading
import unittest
from pathlib import Path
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
