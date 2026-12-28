import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / ".agents/skills/x-draft-post/scripts")
)
import capture_snapshot


class CaptureSnapshotTests(unittest.TestCase):
    def test_waits_for_confirmation_in_headed_browser(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signal = root / "ready"
            output = root / "snapshot.png"
            args = [
                "capture_snapshot.py", "--url", "about:blank", "--output", str(output),
                "--wait-for-file", str(signal),
            ]
            with (
                patch("sys.argv", args),
                patch.object(capture_snapshot, "sync_playwright") as playwright,
                patch.object(capture_snapshot.time, "monotonic", side_effect=[0, 299, 299.5]),
            ):
                browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
                page = browser.new_context.return_value.new_page.return_value
                page.wait_for_timeout.side_effect = lambda ms: signal.touch() if ms == 250 else None
                page.screenshot.side_effect = lambda **kwargs: self.assertTrue(signal.exists())
                capture_snapshot.main()
                playwright.return_value.__enter__.return_value.chromium.launch.assert_called_once_with(headless=False)
                page.screenshot.assert_called_once_with(path=str(output), full_page=False)
                browser.close.assert_called_once()

    def test_times_out_without_capturing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "snapshot.png"
            args = [
                "capture_snapshot.py", "--url", "about:blank", "--output", str(output),
                "--wait-for-file", str(root / "ready"),
            ]
            with (
                patch("sys.argv", args),
                patch.object(capture_snapshot, "sync_playwright") as playwright,
                patch.object(capture_snapshot.time, "monotonic", side_effect=[0, 299, 300]),
            ):
                browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
                page = browser.new_context.return_value.new_page.return_value
                with self.assertRaisesRegex(TimeoutError, "no screenshot was taken"):
                    capture_snapshot.main()
                page.screenshot.assert_not_called()
                browser.close.assert_called_once()
                self.assertFalse(output.exists())

    def test_rejects_timeout_over_300_seconds(self) -> None:
        with (
            patch("sys.argv", [
                "capture_snapshot.py", "--url", "about:blank", "--output", "snapshot.png",
                "--wait-for-file", "/tmp/ready", "--interaction-timeout", "301",
            ]),
            contextlib.redirect_stderr(io.StringIO()) as errors,
            self.assertRaises(SystemExit),
        ):
            capture_snapshot.parse_args()
        self.assertIn("between 1 and 300 seconds", errors.getvalue())

    def test_rejects_existing_signal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signal = root / "ready"
            signal.touch()
            with (
                patch("sys.argv", [
                    "capture_snapshot.py", "--url", "about:blank",
                    "--output", str(root / "snapshot.png"), "--wait-for-file", str(signal),
                ]),
                patch.object(capture_snapshot, "sync_playwright") as playwright,
                self.assertRaises(FileExistsError),
            ):
                capture_snapshot.main()
            playwright.assert_not_called()


if __name__ == "__main__":
    unittest.main()
