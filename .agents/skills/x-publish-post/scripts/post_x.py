import argparse
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urljoin, urlsplit

import yaml
from playwright.sync_api import (
    Error as PlaywrightError,
    Locator,
    Page,
    Response,
    TimeoutError as PlaywrightTimeoutError,
    expect,
    sync_playwright,
)


ROOT = Path(__file__).resolve().parents[4]
ARTIFACTS_DIR = ROOT / "artifacts"
STATE_DIR = ROOT / "state"
VERIFICATION_ATTEMPTS = 4
VERIFICATION_WAIT_MS = 20000
ACCOUNT_VERIFICATION_WAIT_MS = 0
PROFILE_LOADING_WAIT_MS = 0
SUBMISSION_WAIT_MS = 0
PROFILE_POST_SCRIPT = r"""({text, handle, waitForMatch = false, postId = null, requireVideo = false}) => {
    const normalize = value => value.replace(/\s+/g, " ").trim();
    let readablePosts = 0;
    for (const post of document.querySelectorAll('[role="article"]')) {
        const href = post.getAttribute("data-href")
            || post.querySelector('a[href*="/status/"] time')?.closest("a")?.getAttribute("href");
        const content = post.querySelector('[data-testid="tweetText"], [id$="-text"]');
        if (!href || !content) continue;
        const url = new URL(href, location.origin);
        const parts = url.pathname.split("/");
        if (url.origin !== location.origin || parts.length !== 4
            || parts[1].toLowerCase() !== handle.toLowerCase()
            || parts[2] !== "status" || !/^\d+$/.test(parts[3])) continue;
        readablePosts++;
        if (normalize(content.innerText) === text && (!postId || parts[3] === postId)
            && (!requireVideo || post.querySelector('video, [data-testid="videoPlayer"]'))) return href;
    }
    return readablePosts > 0 && !waitForMatch;
}"""


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def load_state(artifact_dir: Path) -> dict:
    state_file = artifact_dir / "state.yml"
    if not state_file.exists():
        return {
            "posted": False,
            "url": None,
            "postedAt": None,
            "wroteAt": iso_now(),
            "modifiedAt": iso_now(),
        }
    with state_file.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def save_state(artifact_dir: Path, state: dict) -> None:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    with (artifact_dir / "state.yml").open("w", encoding="utf-8") as handle:
        yaml.safe_dump(state, handle, sort_keys=False)


def find_posts() -> list[Path]:
    if not ARTIFACTS_DIR.exists():
        return []
    return sorted(
        path
        for path in ARTIFACTS_DIR.glob("*/*")
        if path.is_dir() and (path / "post.md").is_file()
    )


def relative_label(path: Path) -> str:
    return path.relative_to(ARTIFACTS_DIR).as_posix()


def select_post(posts: list[Path]) -> Path:
    print("Available posts:")
    for index, post in enumerate(posts, start=1):
        state = load_state(post)
        status = "posted" if state.get("posted") else (
            "pending verification" if state.get("submissionPending") else "draft"
        )
        print(f"{index}. [{status}] {relative_label(post)}")

    while True:
        choice = input("Choose a post number: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(posts):
            return posts[int(choice) - 1]
        print("Invalid selection.")


def extract_post_url(url: str) -> str:
    absolute_url = urljoin("https://x.com/", url)
    match = re.fullmatch(
        r"(https://(?:x\.com|twitter\.com)/[A-Za-z0-9_]+/status/\d+)(?:[?#].*)?",
        absolute_url,
    )
    if not match:
        raise ValueError("The post confirmation did not contain a valid X status URL.")
    return match.group(1)


def profile_handle(profile_url: str) -> str:
    match = re.fullmatch(r"https://x\.com/([A-Za-z0-9_]{1,15})/?", profile_url)
    if not match:
        raise ValueError("Profile must be an X profile URL, e.g. https://x.com/username.")
    return match.group(1)


def find_accounts() -> list[Path]:
    if not STATE_DIR.exists():
        return []
    return sorted(
        (path for path in STATE_DIR.iterdir()
         if path.is_dir() and re.fullmatch(r"[A-Za-z0-9_]{1,15}", path.name)),
        key=lambda path: path.name.casefold(),
    )


def verify_account(page: Page, handle: str) -> None:
    switcher = page.get_by_test_id("SideNav_AccountSwitcher_Button")
    try:
        expect(switcher.get_by_text(re.compile(rf"^@{re.escape(handle)}$", re.IGNORECASE))).to_be_visible(
            timeout=ACCOUNT_VERIFICATION_WAIT_MS
        )
    except AssertionError as error:
        raise RuntimeError(
            f"Could not verify that the active X account is @{handle}; nothing was submitted."
        ) from error


def profile_post_args(text: str, handle: str) -> dict[str, str]:
    return {"text": " ".join(text.split()), "handle": handle}


def open_profile(page: Page, profile_url: str) -> None:
    page.goto(profile_url, wait_until="domcontentloaded", timeout=PROFILE_LOADING_WAIT_MS)


def post_text(artifact_dir: Path) -> str:
    post_file = artifact_dir / "post.md"
    text = post_file.read_text(encoding="utf-8").strip()
    if not text:
        raise RuntimeError(f"{post_file} is empty")
    return text


def upload_modern_video(page: Page, modal: Locator, video_file: Path) -> None:
    responses: list[Response] = []

    def capture_upload(response: Response) -> None:
        url = urlsplit(response.url)
        if url.hostname in {"upload.x.com", "upload.twitter.com"} and url.path == "/i/media/upload.json":
            responses.append(response)

    page.on("response", capture_upload)
    try:
        modal.locator('input[type="file"]').set_input_files(str(video_file), timeout=0)
        processed = 0
        media_id = None
        finalized = False
        succeeded = False
        while not succeeded:
            while processed < len(responses):
                response = responses[processed]
                processed += 1
                command = parse_qs(urlsplit(response.url).query).get("command", [""])[0]
                if not response.ok:
                    raise RuntimeError(f"X video upload {command} failed with HTTP {response.status}.")
                if command in {"APPEND", "APPENDMULTI"}:
                    continue
                if command not in {"INIT", "FINALIZE", "STATUS"}:
                    raise RuntimeError(f"Unexpected X video upload stage: {command or 'missing'}.")
                result = response.json()
                if not isinstance(result, dict):
                    raise RuntimeError("X returned an invalid video upload response.")
                response_id = result.get("media_id_string")
                if not isinstance(response_id, str) or not response_id:
                    raise RuntimeError(f"X video upload {command} did not return a media ID.")
                if command == "INIT":
                    if media_id is not None:
                        raise RuntimeError("X returned multiple video upload initializations.")
                    media_id = response_id
                    continue
                if response_id != media_id:
                    raise RuntimeError("X returned a mismatched video media ID.")
                if command == "FINALIZE":
                    finalized = True
                elif not finalized:
                    raise RuntimeError("X reported video processing before finalization.")
                processing = result.get("processing_info")
                if processing is None and command == "FINALIZE":
                    succeeded = True
                elif not isinstance(processing, dict):
                    raise RuntimeError("X returned invalid video processing information.")
                elif processing.get("state") == "succeeded":
                    succeeded = True
                elif processing.get("state") == "failed":
                    raise RuntimeError("X video processing failed.")
                elif processing.get("state") not in {"pending", "in_progress"}:
                    raise RuntimeError("X returned an unknown video processing state.")
            if not succeeded:
                page.wait_for_timeout(100)
        expect(modal.get_by_role("button", name="Remove media", exact=True)).to_have_count(1, timeout=0)
        expect(modal.get_by_role("button", name=re.compile("retry", re.I))).to_have_count(0)
    finally:
        page.remove_listener("response", capture_upload)


def prepare_composer(page: Page, text: str, media_files: list[Path]) -> Locator:
    videos = [path for path in media_files if path.suffix.lower() in {".mp4", ".mov"}]
    if any(path.suffix.lower() == ".webm" for path in media_files):
        raise RuntimeError("WebM videos cannot be published; convert the video to MP4 first.")
    if videos and len(media_files) != 1:
        raise RuntimeError("X video posts must contain one video and no other media.")
    page.goto("https://x.com/compose/post", wait_until="load", timeout=PROFILE_LOADING_WAIT_MS)
    legacy = page.locator('[data-slot="xds-modal-body"]')
    modern_modal = page.locator('[role="dialog"][aria-modal="true"]').filter(
        has=page.get_by_test_id("tweetTextarea_0")
    )
    modern_modal.or_(legacy).first.wait_for(state="visible", timeout=PROFILE_LOADING_WAIT_MS)
    modern = bool(modern_modal.count())
    if videos and not modern:
        raise RuntimeError("Video uploads are not verified for the legacy X composer.")
    modal = modern_modal if modern else legacy
    composer = (
        modal.get_by_test_id("tweetTextarea_0")
        if modern
        else modal.get_by_role("textbox", name="What's happening?")
    )
    composer.fill(text, timeout=0)

    if videos and modern:
        upload_modern_video(page, modal, videos[0])
    elif media_files and modern:
        responses: list[Response] = []

        def capture_upload(response: Response) -> None:
            url = urlsplit(response.url)
            if url.hostname in {"upload.x.com", "upload.twitter.com"} and url.path == "/i/media/upload.json":
                responses.append(response)

        page.on("response", capture_upload)
        try:
            modal.locator('input[type="file"]').set_input_files(
                [str(path) for path in media_files], timeout=0
            )
            while len(responses) < len(media_files):
                page.wait_for_timeout(100)
            for response in responses:
                if not response.ok:
                    raise RuntimeError(f"X media upload failed with HTTP {response.status}.")
                result = response.json()
                if not result.get("media_id_string") or result.get("processing_info", {}).get("state", "succeeded") != "succeeded":
                    raise RuntimeError("X did not confirm that media processing completed.")
            attachments = modal.get_by_test_id("attachments")
            expect(modal.get_by_role("button", name="Remove media", exact=True)).to_have_count(
                len(media_files), timeout=0
            )
            expect(attachments.locator('progress, [role="progressbar"]')).to_have_count(0, timeout=0)
            expect(modal.get_by_role("button", name=re.compile("retry", re.I))).to_have_count(0)
        finally:
            page.remove_listener("response", capture_upload)
    elif media_files:
        modal.locator('input[type="file"]').set_input_files(
            [str(path) for path in media_files], timeout=0
        )
        for media_file in media_files:
            modal.get_by_role(
                "button", name=f"Remove {media_file.name}", exact=True
            ).wait_for(state="attached", timeout=0)
        expect(modal.locator("progress")).to_have_count(0, timeout=0)
        for media_file in media_files:
            expect(
                modal.get_by_role(
                    "button", name=f"Retry {media_file.name}", exact=True
                )
            ).to_have_count(0, timeout=0)
    return modal


def submit_post(
    page: Page,
    text: str,
    media_files: list[Path],
    profile_url: str,
    before_submit: Callable[[], None],
) -> str:
    handle = profile_handle(profile_url)
    args = profile_post_args(text, handle)
    print("Checking recent posts on the profile...")
    open_profile(page, profile_url)
    try:
        existing = page.wait_for_function(
            PROFILE_POST_SCRIPT, arg=args, timeout=PROFILE_LOADING_WAIT_MS
        ).json_value()
    except PlaywrightTimeoutError as error:
        raise RuntimeError(
            "Could not read profile posts for duplicate checking; nothing was submitted."
        ) from error
    if isinstance(existing, str):
        raise RuntimeError(
            f"An identical post already appears on the profile: {extract_post_url(existing)}. "
            "Nothing was submitted."
        )
    if existing is not True:
        raise RuntimeError("Could not confirm the profile contents; nothing was submitted.")

    print("Opening the post composer...")
    modal = prepare_composer(page, text, media_files)
    if page.get_by_test_id("typeaheadResult").filter(visible=True).count():
        page.keyboard.press("Escape")
    button = (
        modal.get_by_role("button", name="Post", exact=True)
        if modal.get_attribute("data-slot") == "xds-modal-body"
        else modal.get_by_test_id("tweetButton")
    )
    expect(button).to_be_enabled(timeout=0)
    try:
        button.click(trial=True, timeout=3000)
    except PlaywrightTimeoutError as error:
        editor = modal.get_by_test_id("tweetTextarea_0")
        if editor.count() != 1 or not editor.evaluate("(element) => element === document.activeElement"):
            raise RuntimeError("The Post button is obscured; nothing was submitted.") from error
        page.keyboard.press("Escape")
        try:
            button.click(trial=True, timeout=5000)
        except PlaywrightTimeoutError as retry_error:
            raise RuntimeError("The Post button is still obscured; nothing was submitted.") from retry_error
    before_submit()
    try:
        print("Publishing and verifying the post...")
        def is_post_response(response: Response) -> bool:
            url = urlsplit(response.url)
            return (
                url.hostname in {"x.com", "twitter.com"}
                and re.fullmatch(r"/i/api/graphql/[^/]+/CreateTweet", url.path) is not None
                and response.request.method == "POST"
            )

        with page.expect_response(is_post_response, timeout=SUBMISSION_WAIT_MS) as response_info:
            button.click()
        response = response_info.value
        if not response.ok:
            raise ValueError(f"X post request did not complete successfully (HTTP {response.status}).")
        result = response.json()
        if not isinstance(result, dict) or result.get("errors"):
            raise ValueError("X did not confirm successful post creation.")
        data = result.get("data")
        create_tweet = data.get("create_tweet") if isinstance(data, dict) else None
        tweet_results = create_tweet.get("tweet_results") if isinstance(create_tweet, dict) else None
        tweet = tweet_results.get("result") if isinstance(tweet_results, dict) else None
        post_id = tweet.get("rest_id") if isinstance(tweet, dict) else None
        if not isinstance(post_id, str) or not re.fullmatch(r"\d+", post_id):
            raise ValueError("X did not return a valid created post ID.")
        expect(modal).to_be_hidden(timeout=0)
        open_profile(page, profile_url)
        for attempt in range(VERIFICATION_ATTEMPTS):
            if attempt:
                print("Post not yet visible; refreshing the profile...")
                page.reload(wait_until="domcontentloaded", timeout=PROFILE_LOADING_WAIT_MS)
            try:
                result = page.wait_for_function(
                    PROFILE_POST_SCRIPT,
                    arg={
                        **args,
                        "waitForMatch": True,
                        "postId": post_id,
                        "requireVideo": any(
                            path.suffix.lower() in {".mp4", ".mov"} for path in media_files
                        ),
                    },
                    timeout=VERIFICATION_WAIT_MS,
                ).json_value()
            except PlaywrightTimeoutError:
                if attempt + 1 == VERIFICATION_ATTEMPTS:
                    raise
                continue
            if not isinstance(result, str):
                raise ValueError("The matching profile item has no valid post URL.")
            return extract_post_url(result)
        raise RuntimeError("Could not verify the post on the profile.")
    except (PlaywrightError, ValueError, AssertionError) as error:
        raise RuntimeError(
            "Could not verify the post on the profile. It may have been published; "
            "check X before trying again."
        ) from error


def publish(artifact_dir: Path, profile_url: str) -> None:
    handle = profile_handle(profile_url)
    session_file = STATE_DIR / handle / "x-session.json"
    if not session_file.is_file():
        raise RuntimeError(
            f"X session not found at {session_file}. Run: "
            f".venv/bin/python .agents/skills/x-login/scripts/login_x.py --account {handle}"
        )

    state = load_state(artifact_dir)
    if state.get("posted"):
        raise RuntimeError("This artifact is already marked as posted; nothing was submitted.")
    if state.get("submissionPending"):
        raise RuntimeError(
            "A previous submission is unverified and may have been published. "
            "Check X and reconcile the artifact state before trying again."
        )
    text = post_text(artifact_dir)
    media_files = [
        path
        for path in sorted(artifact_dir.iterdir())
        if path.is_file()
        and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".mov", ".webm"}
    ]

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context(storage_state=str(session_file))
        page = context.new_page()
        open_profile(page, profile_url)
        verify_account(page, handle)

        def mark_pending() -> None:
            state["submissionPending"] = True
            state["submissionPendingAccount"] = handle
            state["modifiedAt"] = iso_now()
            save_state(artifact_dir, state)

        post_url = submit_post(page, text, media_files, profile_url, mark_pending)

        now = iso_now()
        state.pop("submissionPending", None)
        state.pop("submissionPendingAccount", None)
        state.update(
            {
                "posted": True,
                "url": post_url,
                "postedAt": now,
                "modifiedAt": now,
            }
        )
        save_state(artifact_dir, state)
        print(f"Posted: {state['url']}")
        context.storage_state(path=str(session_file))
        browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish a local post to X")
    parser.add_argument("--list", action="store_true", help="List local posts")
    parser.add_argument("--list-accounts", action="store_true", help="List configured account folders")
    parser.add_argument("--interactive", action="store_true", help="Select a post interactively")
    parser.add_argument("--artifact", type=Path, help="Artifact directory to publish")
    parser.add_argument("--profile", help="X profile URL to verify the published post")
    args = parser.parse_args()

    if args.list_accounts:
        accounts = find_accounts()
        if not accounts:
            print("No account folders found in state/.")
            return
        for account in accounts:
            status = "ready" if (account / "x-session.json").is_file() else "missing session"
            print(f"[{status}] {account.name}")
        return

    posts = find_posts()
    if args.list:
        if not posts:
            print("No local posts found.")
            return
        for post in posts:
            state = load_state(post)
            status = "posted" if state.get("posted") else (
                "pending verification" if state.get("submissionPending") else "draft"
            )
            print(f"[{status}] {relative_label(post)}")
        return

    if args.artifact:
        artifact_dir = args.artifact.resolve()
    elif args.interactive:
        if not posts:
            raise RuntimeError("No local posts found.")
        artifact_dir = select_post(posts)
    else:
        parser.print_help()
        return

    if not args.profile:
        parser.error("--profile is required to publish a post")
    publish(artifact_dir, args.profile)


if __name__ == "__main__":
    main()
