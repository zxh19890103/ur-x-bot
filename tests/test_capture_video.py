import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".agents/skills/x-draft-post/scripts/capture_video.py"


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
class CaptureVideoTests(unittest.TestCase):
    def test_records_mp4_and_stops_early(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            page = root / "page.html"
            page.write_text("<h1>Recording test</h1>", encoding="utf-8")
            output = root / "video.mp4"
            start = root / "start"
            stop = root / "stop"
            with subprocess.Popen(
                [
                    sys.executable, str(SCRIPT), "--url", page.as_uri(),
                    "--output", str(output), "--seconds", "30",
                    "--width", "320", "--height", "240", "--headless",
                    "--start-file", str(start),
                    "--stop-file", str(stop),
                ],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as process:
                self.assertIsNotNone(process.stdout)
                self.assertIn("Page ready; waiting for start", process.stdout.readline())
                self.assertIsNone(process.poll())
                self.assertFalse(output.exists())
                start.touch()
                self.assertIn("Recording for up to 30 seconds", process.stdout.readline())
                time.sleep(1)
                stop.touch()
                _, errors = process.communicate(timeout=30)
                self.assertEqual(process.returncode, 0, errors)
            result = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-show_entries",
                    "format=duration:stream=codec_name,width,height", "-of", "json",
                    str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            video = json.loads(result.stdout)
            self.assertEqual(video["streams"][0]["codec_name"], "h264")
            self.assertEqual((video["streams"][0]["width"], video["streams"][0]["height"]), (320, 240))
            self.assertGreater(float(video["format"]["duration"]), 0)
            self.assertLess(float(video["format"]["duration"]), 5)

    def test_waits_for_start_and_excludes_the_prestart_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            page = root / "page.html"
            page.write_text(
                '<body style="margin:0;background:red"><script>'
                'setTimeout(() => document.body.style.background="blue", 500)'
                '</script></body>',
                encoding="utf-8",
            )
            output, start, stop = root / "video.mp4", root / "start", root / "stop"
            with subprocess.Popen(
                [
                    sys.executable, str(SCRIPT), "--url", page.as_uri(),
                    "--output", str(output), "--seconds", "1",
                    "--width", "320", "--height", "240", "--headless",
                    "--start-file", str(start), "--stop-file", str(stop),
                ],
                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            ) as process:
                self.assertIsNotNone(process.stdout)
                self.assertIn("Page ready; waiting for start", process.stdout.readline())
                time.sleep(1.5)
                self.assertIsNone(process.poll())
                self.assertFalse(output.exists())
                start.touch()
                _, errors = process.communicate(timeout=30)
                self.assertEqual(process.returncode, 0, errors)
            frame = subprocess.run(
                [
                    "ffmpeg", "-v", "error", "-i", str(output), "-frames:v", "1",
                    "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
                ],
                check=True, capture_output=True,
            ).stdout
            red, _, blue = frame[:3]
            self.assertGreater(blue, 200)
            self.assertLess(red, 50)
            result = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1", str(output),
                ],
                check=True, capture_output=True, text=True,
            )
            self.assertLessEqual(float(result.stdout.strip()), 1)

    def test_rejects_recordings_over_30_seconds(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--url", "about:blank", "--output", "video.mp4",
             "--seconds", "31", "--start-file", "start", "--stop-file", "stop"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--seconds must be between 1 and 30", result.stderr)


if __name__ == "__main__":
    unittest.main()
