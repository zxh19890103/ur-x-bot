#!/usr/bin/env python3

import argparse
import base64
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


FRAMES_PER_SECOND = 20


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Record an interactive browser video.")
    parser.add_argument("--url", required=True, help="Page URL to record")
    parser.add_argument("--output", required=True, type=Path, help="MP4 output path")
    parser.add_argument("--seconds", type=int, default=30, help="Recording duration, 1-30 seconds")
    parser.add_argument("--width", type=int, default=1280, help="Even viewport width")
    parser.add_argument("--height", type=int, default=720, help="Even viewport height")
    parser.add_argument("--start-file", required=True, type=Path, help="Start when this file appears")
    parser.add_argument("--stop-file", required=True, type=Path, help="Stop early when this file appears")
    parser.add_argument("--headless", action="store_true", help="Run without a visible browser")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 30:
        parser.error("--seconds must be between 1 and 30")
    if args.width < 2 or args.height < 2 or args.width % 2 or args.height % 2:
        parser.error("--width and --height must be positive even numbers")
    if args.output.suffix.lower() != ".mp4":
        parser.error("--output must have an .mp4 extension")
    return args


def main() -> None:
    args = parse_args()
    for executable in ("ffmpeg", "ffprobe"):
        if not shutil.which(executable):
            raise RuntimeError(f"{executable} is required to produce an X-compatible video.")
    if args.output.exists():
        raise FileExistsError(f"Output already exists: {args.output}")
    if args.start_file == args.stop_file:
        raise ValueError("Start and stop files must be different.")
    for signal in (args.start_file, args.stop_file):
        if signal.exists():
            raise FileExistsError(f"Signal file already exists: {signal}")
    args.output.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=args.headless)
        context = browser.new_context(
            viewport={"width": args.width, "height": args.height},
            device_scale_factor=1,
        )
        page = context.new_page()
        page.goto(args.url, wait_until="domcontentloaded", timeout=30000)
        print("Page ready; waiting for start", flush=True)
        while not args.start_file.exists():
            if args.stop_file.exists():
                raise RuntimeError("Recording cancelled before start.")
            page.wait_for_timeout(100)
        if args.stop_file.exists():
            raise RuntimeError("Recording cancelled before start.")

        with tempfile.TemporaryDirectory(dir=args.output.parent) as temporary_dir:
            video_path = Path(temporary_dir) / "recording.mp4"
            session = context.new_cdp_session(page)
            latest_frame = None

            def receive_frame(event: dict) -> None:
                nonlocal latest_frame
                latest_frame = base64.b64decode(event["data"], validate=True)
                session.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

            session.on("Page.screencastFrame", receive_frame)
            with tempfile.TemporaryFile() as errors:
                with subprocess.Popen(
                    [
                        "ffmpeg", "-hide_banner", "-loglevel", "error", "-n",
                        "-f", "image2pipe", "-vcodec", "mjpeg", "-framerate", str(FRAMES_PER_SECOND),
                        "-i", "pipe:0", "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt",
                        "yuv420p", "-movflags", "+faststart", str(video_path),
                    ],
                    stdin=subprocess.PIPE,
                    stderr=errors,
                ) as encoder:
                    if encoder.stdin is None:
                        raise RuntimeError("Could not open the video encoder.")
                    try:
                        session.send(
                            "Page.startScreencast",
                            {"format": "jpeg", "quality": 90, "maxWidth": args.width,
                             "maxHeight": args.height},
                        )
                        started = time.monotonic()
                        next_frame = started
                        frame_count = 0
                        print(f"Recording for up to {args.seconds} seconds", flush=True)
                        while time.monotonic() - started < args.seconds:
                            if args.stop_file.exists():
                                break
                            page.wait_for_timeout(20)
                            now = time.monotonic()
                            while (
                                latest_frame is not None
                                and now >= next_frame
                                and frame_count < args.seconds * FRAMES_PER_SECOND
                            ):
                                encoder.stdin.write(latest_frame)
                                frame_count += 1
                                next_frame += 1 / FRAMES_PER_SECOND
                        session.send("Page.stopScreencast")
                        if frame_count == 0:
                            raise RuntimeError("No video frames were captured.")
                    finally:
                        encoder.stdin.close()
                        return_code = encoder.wait(timeout=30)
                        if return_code:
                            errors.seek(0)
                            raise RuntimeError(
                                f"Video encoding failed: {errors.read().decode(errors='replace').strip()}"
                            )
            os.link(video_path, args.output)
        context.close()
        browser.close()
    print(f"{args.output}\nviewport={args.width}x{args.height}\naudio=none")


if __name__ == "__main__":
    main()
