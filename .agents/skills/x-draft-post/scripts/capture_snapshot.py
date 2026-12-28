#!/usr/bin/env python3

import argparse
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture a web page screenshot with Playwright."
    )
    parser.add_argument("--url", required=True, help="Page URL to capture")
    parser.add_argument("--output", required=True, help="PNG output path")
    parser.add_argument("--width", type=int, default=1920, help="Viewport width")
    parser.add_argument("--height", type=int, default=1080, help="Viewport height")
    parser.add_argument(
        "--wait-ms",
        type=int,
        default=2000,
        help="Milliseconds to wait after the page loads",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=30000,
        help="Navigation timeout in milliseconds",
    )
    parser.add_argument(
        "--wait-for-file",
        type=Path,
        required=True,
        help="Absolute path of a new signal file to create when ready to capture",
    )
    parser.add_argument(
        "--interaction-timeout",
        type=int,
        default=300,
        help="Maximum time to wait for confirmation, in seconds (1-300)",
    )
    args = parser.parse_args()
    if not args.wait_for_file.is_absolute():
        parser.error("--wait-for-file must be an absolute path")
    if not 1 <= args.interaction_timeout <= 300:
        parser.error("--interaction-timeout must be between 1 and 300 seconds")
    return args


def main() -> None:
    args = parse_args()
    output = Path(args.output)
    if output.resolve() == args.wait_for_file.resolve():
        raise ValueError("Screenshot output and confirmation signal must be different files.")
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.wait_for_file.exists():
        raise FileExistsError(f"Continue file already exists: {args.wait_for_file}")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        try:
            context = browser.new_context(
                viewport={"width": args.width, "height": args.height},
                device_scale_factor=1,
            )
            page = context.new_page()
            page.goto(
                args.url,
                wait_until="domcontentloaded",
                timeout=args.timeout_ms,
            )
            page.wait_for_timeout(args.wait_ms)
            deadline = time.monotonic() + args.interaction_timeout
            print("Page ready; waiting for capture confirmation", flush=True)
            while True:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Timed out waiting for capture confirmation; no screenshot was taken.")
                if args.wait_for_file.exists():
                    break
                page.wait_for_timeout(250)
            page.screenshot(path=str(output), full_page=False)
            print(
                f"{output}\n"
                f"viewport={args.width}x{args.height}\n"
                f"device_scale_factor=1\n"
                f"title={page.title()}\n"
                f"url={page.url}"
            )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
