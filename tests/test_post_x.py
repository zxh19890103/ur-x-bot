import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import yaml
from playwright.sync_api import (
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / ".agents/skills/x-publish-post/scripts")
)
import post_x


class PostFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(headless=True)
        self.page = self.browser.new_page()
        self.submissions = 0
        self.submitted_with_upload_done = False
        self.existing = False
        self.unrecognized_profile = False
        self.unrecognized_after_submit = False
        self.modern_composer = False
        self.extra_post_button = False
        self.outside_post_button = False
        self.composer_suggestions = False
        self.empty_typeahead_overlay = False
        self.upload_status = 202
        self.profile_visits = 0
        self.visible_after_visit = 1
        self.delayed_profile_visit = None
        self.delayed_submit = False
        self.submit_status = 200
        self.created_id = "222"
        self.submit_response_body = None
        self.video_processing_status = "succeeded"
        self.video_upload_started = False
        self.profile_has_video = True

        def route_request(route) -> None:
            if route.request.url == "https://x.com/testuser":
                self.profile_visits += 1
                items = """
                  <div role="article" data-testid="tweet">
                    <a href="/testuser/status/111"><time>Yesterday</time></a>
                    <div data-testid="tweetText">An older post</div>
                  </div>
                  <div role="article" data-testid="tweet">
                    <a href="/otheruser/status/333"><time>Yesterday</time></a>
                    <div data-testid="tweetText">A test post</div>
                  </div>
                """
                if self.existing or (
                    self.submissions and self.profile_visits >= self.visible_after_visit
                ):
                    items += """
                      <div role="article" data-testid="tweet">
                        <a href="/testuser/status/222"><time>Now</time></a>
                        <div data-testid="tweetText">A test post</div>
                    """ + (
                        '<div data-testid="videoPlayer"></div>'
                        if self.video_upload_started and self.profile_has_video else ""
                    ) + "</div>"
                if self.unrecognized_profile or (
                    self.unrecognized_after_submit and self.submissions
                ):
                    items = """
                      <div role="article">
                        <a href="/testuser/status/111"><time>Yesterday</time></a>
                        <div>Unrecognized post text markup</div>
                      </div>
                    """
                if self.profile_visits == self.delayed_profile_visit:
                    items = (
                        '<div role="article">Loading...</div>'
                        '<template id="loaded">' + items + '</template>'
                        "<script>setTimeout(() => {"
                        "document.body.innerHTML = document.querySelector('#loaded').innerHTML;"
                        "}, 300)</script>"
                    )
                route.fulfill(content_type="text/html", body=items)
            elif route.request.url == "https://x.com/compose/post":
                if self.modern_composer:
                    route.fulfill(
                        content_type="text/html",
                        body=(("<script>window.delaySubmit = true;</script>" if self.delayed_submit else "")
                        + ('<div role="dialog" aria-modal="true"><button data-testid="tweetButton">Post</button></div>' if self.outside_post_button else "") + """
                        <div role="dialog" aria-modal="true">
                          <div data-testid="tweetTextarea_0" role="textbox"
                            contenteditable="true"
                            oninput="document.querySelector('#submit').disabled = !this.innerText"></div>
                          <div data-testid="attachments"></div>
                          <input type="file" multiple onchange="
                            for (const file of this.files) {
                              const remove = document.createElement('button');
                              remove.setAttribute('aria-label', 'Remove media');
                              document.querySelector('[data-testid=attachments]').append(remove);
                              const url = 'https://upload.x.com/i/media/upload.json';
                              if (file.type.startsWith('video/')) {
                                window.videoProcessingDone = false;
                                fetch(url + '?command=INIT', {method: 'POST'})
                                  .then(() => fetch(url + '?command=APPENDMULTI', {method: 'POST'}))
                                  .then(() => fetch(url + '?command=FINALIZE', {method: 'POST'}))
                                  .then(() => setTimeout(() => fetch(url + '?command=STATUS')
                                    .then(response => response.json())
                                    .then(data => { window.videoProcessingDone =
                                      data.processing_info.state === 'succeeded'; }), 300));
                              } else {
                                fetch(url, {method: 'POST'});
                              }
                            }
                          ">
                          """ + ('<button type="button">Post</button>' if self.extra_post_button else "") + """
                          <button id="submit" data-testid="tweetButton" disabled onclick="
                            if (window.delaySubmit) {
                              this.closest('[role=dialog]').remove();
                              setTimeout(() => fetch('/i/api/graphql/test/CreateTweet?ready=' +
                                (window.videoProcessingDone !== false), {method: 'POST'}), 500);
                            } else {
                              fetch('/i/api/graphql/test/CreateTweet?ready=' +
                                (window.videoProcessingDone !== false), {method: 'POST'}).then(() =>
                                this.closest('[role=dialog]').remove());
                            }">Post</button>
                        </div>
                        """ + ("""
                        <div id="empty-typeahead-overlay" style="position:fixed;inset:0;z-index:100"></div>
                        <script>
                          document.addEventListener('keydown', event => {
                            if (event.key === 'Escape') {
                              document.querySelector('#empty-typeahead-overlay').remove();
                              window.dismissedEmptyTypeahead = true;
                            }
                          });
                        </script>
                        """ if self.empty_typeahead_overlay else "") + ("""
                        <div data-testid="typeaheadResult" style="position:fixed;inset:0">
                          Suggestion
                        </div>
                        <script>
                          document.addEventListener('keydown', event => {
                            if (event.key === 'Escape')
                              document.querySelector('[data-testid=typeaheadResult]').remove();
                          });
                        </script>
                        """ if self.composer_suggestions else "")),
                    )
                    return
                route.fulfill(
                    content_type="text/html",
                    body="""
                    <button>Post</button>
                    <div data-slot="xds-modal-body">
                      <textarea aria-label="What's happening?"
                        oninput="document.querySelector('#submit').disabled = !this.value"></textarea>
                      <div id="previews"></div>
                      <input type="file" multiple onchange="
                        window.uploadComplete = false;
                        for (const file of this.files) {
                          const remove = document.createElement('button');
                          remove.type = 'button';
                          remove.setAttribute('aria-label', 'Remove ' + file.name);
                          document.querySelector('#previews').append(remove);
                        }
                        const progress = document.createElement('progress');
                        document.querySelector('#previews').append(progress);
                        setTimeout(() => { progress.remove(); window.uploadComplete = true; }, 500);
                      ">
                      <button id="submit" disabled onclick="
                        this.disabled = true;
                        fetch('/i/api/graphql/test/CreateTweet?ready=' + (window.uploadComplete !== false), {method: 'POST'}).then(() =>
                          setTimeout(() => this.closest('[data-slot]').remove(), 100))">
                        Post
                      </button>
                    </div>
                    """,
                )
            elif route.request.url.startswith("https://x.com/i/api/graphql/test/CreateTweet?"):
                self.submissions += 1
                self.submitted_with_upload_done = route.request.url.endswith("ready=true")
                route.fulfill(
                    status=self.submit_status,
                    content_type="application/json",
                    body=self.submit_response_body or (
                        '{"data":{"create_tweet":{"tweet_results":{"result":{"rest_id":"'
                        + self.created_id + '"}}}}}'
                    ),
                )
            elif route.request.url.startswith("https://upload.x.com/i/media/upload.json"):
                command = parse_qs(urlsplit(route.request.url).query).get("command", [""])[0]
                if command in {"INIT", "APPENDMULTI", "FINALIZE", "STATUS"}:
                    if command == "INIT":
                        self.video_upload_started = True
                    if command == "APPENDMULTI":
                        route.fulfill(status=204, headers={"Access-Control-Allow-Origin": "*"})
                        return
                    processing = (
                        ',"processing_info":{"state":"pending"}'
                        if command == "FINALIZE" else
                        ',"processing_info":{"state":"' + self.video_processing_status + '"}'
                        if command == "STATUS" else ""
                    )
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        headers={"Access-Control-Allow-Origin": "*"},
                        body='{"media_id_string":"123"' + processing + '}',
                    )
                    return
                route.fulfill(
                    status=self.upload_status,
                    content_type="application/json",
                    headers={"Access-Control-Allow-Origin": "*"},
                    body='{"media_id_string":"123"}',
                )
            else:
                route.abort()

        self.page.route("https://x.com/**", route_request)
        self.page.route("https://upload.x.com/**", route_request)

    def tearDown(self) -> None:
        self.browser.close()
        self.playwright.stop()

    def test_submits_and_verifies_matching_profile_post(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "image.png"
            media.write_bytes(b"synthetic test image")
            url = post_x.submit_post(
                self.page, "A test post", [media], "https://x.com/testuser", lambda: None
            )
        self.assertEqual(self.submissions, 1)
        self.assertTrue(self.submitted_with_upload_done)
        self.assertEqual(url, "https://x.com/testuser/status/222")

    def test_modern_composer_waits_for_media_upload(self) -> None:
        self.modern_composer = True
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "image.png"
            media.write_bytes(b"synthetic test image")
            url = post_x.submit_post(
                self.page, "A test post", [media], "https://x.com/testuser", lambda: None
            )
        self.assertEqual(self.submissions, 1)
        self.assertEqual(url, "https://x.com/testuser/status/222")

    def test_video_waits_for_processing_before_submission(self) -> None:
        self.modern_composer = True
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "video.mp4"
            video.write_bytes(b"synthetic test video")
            url = post_x.submit_post(
                self.page, "A test post", [video], "https://x.com/testuser", lambda: None
            )
        self.assertEqual(url, "https://x.com/testuser/status/222")
        self.assertTrue(self.submitted_with_upload_done)
        self.assertEqual(self.submissions, 1)

    def test_modern_composer_targets_post_button_by_test_id(self) -> None:
        self.modern_composer = True
        self.extra_post_button = True
        url = post_x.submit_post(
            self.page, "A test post", [], "https://x.com/testuser", lambda: None
        )
        self.assertEqual(url, "https://x.com/testuser/status/222")
        self.assertEqual(self.submissions, 1)

    def test_composer_dialog_scopes_duplicate_post_button_test_ids(self) -> None:
        self.modern_composer = True
        self.outside_post_button = True
        url = post_x.submit_post(
            self.page, "A test post", [], "https://x.com/testuser", lambda: None
        )
        self.assertEqual(url, "https://x.com/testuser/status/222")
        self.assertEqual(self.submissions, 1)

    def test_empty_typeahead_overlay_dismissed_before_submitting(self) -> None:
        self.modern_composer = True
        self.empty_typeahead_overlay = True
        dismissed_before_submit = []
        with patch.object(post_x, "SUBMISSION_WAIT_MS", 1500):
            url = post_x.submit_post(
                self.page, "A test post", [], "https://x.com/testuser",
                lambda: dismissed_before_submit.append(
                    self.page.evaluate("window.dismissedEmptyTypeahead")
                ),
            )
        self.assertEqual(url, "https://x.com/testuser/status/222")
        self.assertEqual(dismissed_before_submit, [True])
        self.assertEqual(self.submissions, 1)

    def test_failed_video_processing_prevents_submission(self) -> None:
        self.modern_composer = True
        self.video_processing_status = "failed"
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "video.mp4"
            video.write_bytes(b"synthetic test video")
            with self.assertRaisesRegex(RuntimeError, "video processing failed"):
                post_x.submit_post(
                    self.page, "A test post", [video], "https://x.com/testuser", lambda: None
                )
        self.assertEqual(self.submissions, 0)

    def test_video_post_requires_visible_video_in_profile(self) -> None:
        self.modern_composer = True
        self.profile_has_video = False
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "video.mp4"
            video.write_bytes(b"synthetic test video")
            with patch.object(post_x, "VERIFICATION_WAIT_MS", 100):
                with self.assertRaisesRegex(RuntimeError, "may have been published"):
                    post_x.submit_post(
                        self.page, "A test post", [video], "https://x.com/testuser", lambda: None
                    )
        self.assertEqual(self.submissions, 1)

    def test_video_cannot_be_mixed_with_other_media(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "one video and no other media"):
            post_x.prepare_composer(self.page, "A test post", [Path("video.mp4"), Path("image.png")])
        self.assertEqual(self.submissions, 0)

    def test_webm_video_is_not_silently_ignored(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "WebM videos cannot be published"):
            post_x.prepare_composer(self.page, "A test post", [Path("video.webm")])
        self.assertEqual(self.submissions, 0)

    def test_legacy_composer_does_not_submit_unverified_video(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "not verified for the legacy X composer"):
            post_x.prepare_composer(self.page, "A test post", [Path("video.mp4")])
        self.assertEqual(self.submissions, 0)

    def test_waits_for_submission_after_composer_closes(self) -> None:
        self.modern_composer = True
        self.delayed_submit = True
        with patch.object(post_x, "VERIFICATION_WAIT_MS", 500):
            url = post_x.submit_post(
                self.page, "A test post", [], "https://x.com/testuser", lambda: None
            )
        self.assertEqual(url, "https://x.com/testuser/status/222")
        self.assertEqual(self.submissions, 1)

    def test_failed_submission_response_does_not_verify_profile(self) -> None:
        self.submit_status = 403
        with self.assertRaisesRegex(RuntimeError, "may have been published"):
            post_x.submit_post(
                self.page, "A test post", [], "https://x.com/testuser", lambda: None
            )
        self.assertEqual(self.submissions, 1)
        self.assertEqual(self.profile_visits, 1)

    def test_graphql_error_does_not_verify_profile(self) -> None:
        self.submit_response_body = '{"errors":[{"message":"Post failed"}]}'
        with self.assertRaisesRegex(RuntimeError, "may have been published"):
            post_x.submit_post(
                self.page, "A test post", [], "https://x.com/testuser", lambda: None
            )
        self.assertEqual(self.submissions, 1)
        self.assertEqual(self.profile_visits, 1)

    def test_verification_requires_submitted_post_id(self) -> None:
        self.created_id = "444"
        with patch.object(post_x, "VERIFICATION_WAIT_MS", 100):
            with self.assertRaisesRegex(RuntimeError, "may have been published"):
                post_x.submit_post(
                    self.page, "A test post", [], "https://x.com/testuser", lambda: None
                )
        self.assertEqual(self.submissions, 1)

    def test_dismisses_suggestion_overlay_before_submitting(self) -> None:
        self.modern_composer = True
        self.composer_suggestions = True
        url = post_x.submit_post(
            self.page, "A test post", [], "https://x.com/testuser", lambda: None
        )
        self.assertEqual(self.submissions, 1)
        self.assertEqual(url, "https://x.com/testuser/status/222")

    def test_modern_composer_does_not_submit_failed_upload(self) -> None:
        self.modern_composer = True
        self.upload_status = 500
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "image.png"
            media.write_bytes(b"synthetic test image")
            with self.assertRaisesRegex(RuntimeError, "media upload failed"):
                post_x.submit_post(
                    self.page, "A test post", [media], "https://x.com/testuser", lambda: None
                )
        self.assertEqual(self.submissions, 0)

    def test_existing_post_prevents_duplicate_submission(self) -> None:
        self.existing = True
        with self.assertRaisesRegex(RuntimeError, "already appears"):
            post_x.submit_post(self.page, "A test post", [], "https://x.com/testuser", lambda: None)
        self.assertEqual(self.submissions, 0)

    def test_unrecognized_post_markup_prevents_submission(self) -> None:
        self.unrecognized_profile = True
        with patch.object(post_x, "PROFILE_LOADING_WAIT_MS", 200):
            with self.assertRaisesRegex(RuntimeError, "Could not read profile posts"):
                post_x.submit_post(self.page, "A test post", [], "https://x.com/testuser", lambda: None)
        self.assertEqual(self.submissions, 0)

    def test_legacy_post_markup_still_matches(self) -> None:
        self.page.goto("https://x.com/testuser")
        self.page.set_content("""
          <div role="article" data-href="/testuser/status/222">
            <span id="new-text">A test post</span>
          </div>
        """)
        result = self.page.evaluate(
            post_x.PROFILE_POST_SCRIPT,
            post_x.profile_post_args("A test post", "testuser"),
        )
        self.assertEqual(result, "/testuser/status/222")

    def test_failed_verification_warns_before_retry(self) -> None:
        wait_for_function = self.page.wait_for_function

        def wait_or_timeout(expression, *, arg, timeout):
            if arg.get("waitForMatch"):
                raise PlaywrightTimeoutError("timeout")
            return wait_for_function(expression, arg=arg, timeout=timeout)

        with patch.object(
            self.page, "wait_for_function", side_effect=wait_or_timeout
        ):
            with self.assertRaisesRegex(RuntimeError, "may have been published"):
                post_x.submit_post(self.page, "A test post", [], "https://x.com/testuser", lambda: None)
        self.assertEqual(self.submissions, 1)

    def test_refreshes_stale_profile_without_resubmitting(self) -> None:
        self.visible_after_visit = 3
        with patch.object(post_x, "VERIFICATION_WAIT_MS", 100):
            url = post_x.submit_post(
                self.page, "A test post", [], "https://x.com/testuser", lambda: None
            )
        self.assertEqual(url, "https://x.com/testuser/status/222")
        self.assertEqual(self.profile_visits, 3)
        self.assertEqual(self.submissions, 1)

    def test_waits_for_profile_posts_to_hydrate_after_submission(self) -> None:
        self.delayed_profile_visit = 2
        with patch.object(post_x, "VERIFICATION_WAIT_MS", 2000):
            url = post_x.submit_post(
                self.page, "A test post", [], "https://x.com/testuser", lambda: None
            )
        self.assertEqual(url, "https://x.com/testuser/status/222")
        self.assertEqual(self.submissions, 1)

    def test_waits_for_profile_posts_before_duplicate_check(self) -> None:
        self.delayed_profile_visit = 1
        self.existing = True
        with patch.object(self.page, "wait_for_function", wraps=self.page.wait_for_function) as wait:
            with self.assertRaisesRegex(RuntimeError, "already appears"):
                post_x.submit_post(
                    self.page, "A test post", [], "https://x.com/testuser", lambda: None
                )
        self.assertEqual(wait.call_args.kwargs["timeout"], 0)
        self.assertEqual(self.submissions, 0)

    def test_unreadable_profile_is_refreshed_without_resubmitting(self) -> None:
        self.unrecognized_after_submit = True
        with patch.object(post_x, "VERIFICATION_WAIT_MS", 200):
            with self.assertRaisesRegex(RuntimeError, "may have been published"):
                post_x.submit_post(
                    self.page, "A test post", [], "https://x.com/testuser", lambda: None
                )
        self.assertEqual(self.profile_visits, 1 + post_x.VERIFICATION_ATTEMPTS)
        self.assertEqual(self.submissions, 1)

    def test_rejects_non_profile_and_other_domain_urls(self) -> None:
        for value in ("", "https://example.com/testuser", "https://x.com/user/status/123"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                post_x.profile_handle(value)

    def test_verifies_active_account_exactly(self) -> None:
        self.page.set_content(
            '<button data-testid="SideNav_AccountSwitcher_Button"><span>@TestUser2</span></button>'
        )
        with patch.object(post_x, "ACCOUNT_VERIFICATION_WAIT_MS", 200):
            with self.assertRaisesRegex(RuntimeError, "nothing was submitted"):
                post_x.verify_account(self.page, "testuser")
        post_x.verify_account(self.page, "testuser2")

    def test_rejects_non_status_and_other_domains(self) -> None:
        for value in ("", "/home", "https://example.com/user/status/123"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                post_x.extract_post_url(value)


class StateTests(unittest.TestCase):
    def test_lists_account_folders_and_uses_selected_session(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state_dir = root / "state"
            for name in ("alpha", "beta"):
                (state_dir / name).mkdir(parents=True)
                (state_dir / name / "x-session.json").write_text("{}", encoding="utf-8")
            (state_dir / "invalid-account").mkdir()
            artifact = root / "draft"
            artifact.mkdir()
            (artifact / "post.md").write_text("A test post", encoding="utf-8")
            with (
                patch.object(post_x, "STATE_DIR", state_dir),
                patch.object(post_x, "sync_playwright") as playwright,
                patch.object(post_x, "open_profile"),
                patch.object(post_x, "verify_account") as verify,
                patch.object(post_x, "submit_post", return_value="https://x.com/beta/status/222"),
            ):
                self.assertEqual([path.name for path in post_x.find_accounts()], ["alpha", "beta"])
                post_x.publish(artifact, "https://x.com/beta")
                browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
                browser.new_context.assert_called_once_with(
                    storage_state=str(state_dir / "beta" / "x-session.json")
                )
                verify.assert_called_once_with(browser.new_context.return_value.new_page.return_value, "beta")
                browser.new_context.return_value.storage_state.assert_called_once_with(
                    path=str(state_dir / "beta" / "x-session.json")
                )

    def test_wrong_active_account_prevents_submission(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = root / "state" / "testuser" / "x-session.json"
            session.parent.mkdir(parents=True)
            session.write_text("{}", encoding="utf-8")
            artifact = root / "draft"
            artifact.mkdir()
            (artifact / "post.md").write_text("A test post", encoding="utf-8")
            with (
                patch.object(post_x, "STATE_DIR", root / "state"),
                patch.object(post_x, "sync_playwright"),
                patch.object(post_x, "open_profile"),
                patch.object(post_x, "verify_account", side_effect=RuntimeError("wrong account")),
                patch.object(post_x, "submit_post") as submit,
                self.assertRaisesRegex(RuntimeError, "wrong account"),
            ):
                post_x.publish(artifact, "https://x.com/testuser")
            submit.assert_not_called()
            self.assertFalse((artifact / "state.yml").exists())

    def test_already_posted_artifact_is_not_submitted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "state.yml").write_text(
                yaml.safe_dump({"posted": True}), encoding="utf-8"
            )
            session = path / "state" / "testuser" / "x-session.json"
            session.parent.mkdir(parents=True)
            session.write_text("{}", encoding="utf-8")
            with (
                patch.object(post_x, "STATE_DIR", path / "state"),
                patch.object(post_x, "sync_playwright") as playwright,
                self.assertRaisesRegex(RuntimeError, "already marked as posted"),
            ):
                post_x.publish(path, "https://x.com/testuser")
            playwright.assert_not_called()

    def test_records_pending_until_verified_and_blocks_retry(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "post.md").write_text("A test post", encoding="utf-8")
            state_file = path / "state.yml"
            original = {"posted": False, "url": None, "wroteAt": "2026-01-01"}
            state_file.write_text(yaml.safe_dump(original), encoding="utf-8")
            session = path / "state" / "testuser" / "x-session.json"
            session.parent.mkdir(parents=True)
            session.write_text("{}", encoding="utf-8")
            with (
                patch.object(post_x, "STATE_DIR", path / "state"),
                patch.object(post_x, "sync_playwright"),
                patch.object(post_x, "open_profile"),
                patch.object(post_x, "verify_account"),
                patch.object(post_x, "submit_post") as submit,
            ):
                def fail_after_submission(page, text, media, profile, before_submit):
                    before_submit()
                    raise RuntimeError("verification failed")

                submit.side_effect = fail_after_submission
                with self.assertRaisesRegex(RuntimeError, "verification failed"):
                    post_x.publish(path, "https://x.com/testuser")
                pending = yaml.safe_load(state_file.read_text())
                self.assertTrue(pending["submissionPending"])
                self.assertEqual(pending["submissionPendingAccount"], "testuser")
                self.assertFalse(pending["posted"])
                with self.assertRaisesRegex(RuntimeError, "previous submission is unverified"):
                    post_x.publish(path, "https://x.com/testuser")
                self.assertEqual(submit.call_count, 1)

                state_file.write_text(yaml.safe_dump(original), encoding="utf-8")
                def succeed_after_submission(page, text, media, profile, before_submit):
                    before_submit()
                    return "https://x.com/testuser/status/222"

                submit.side_effect = succeed_after_submission
                post_x.publish(path, "https://x.com/testuser")
                saved = yaml.safe_load(state_file.read_text())
                self.assertTrue(saved["posted"])
                self.assertNotIn("submissionPending", saved)
                self.assertNotIn("submissionPendingAccount", saved)
                self.assertEqual(saved["url"], "https://x.com/testuser/status/222")
                self.assertIsNotNone(saved["postedAt"])
                self.assertEqual(saved["wroteAt"], original["wroteAt"])


class RelocationTests(unittest.TestCase):
    def test_copied_skills_use_target_repository_paths(self) -> None:
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            target = (Path(directory) / "target").resolve()
            shutil.copytree(
                source / ".agents/skills",
                target / ".agents/skills",
                ignore=shutil.ignore_patterns("__pycache__"),
            )
            post = target / "artifacts/topic/draft"
            post.mkdir(parents=True)
            (post / "post.md").write_text("Example post", encoding="utf-8")
            scripts = [
                target / ".agents/skills/x-login/scripts/login_x.py",
                target / ".agents/skills/x-login/scripts/open_x_with_cookies.py",
                target / ".agents/skills/x-publish-post/scripts/post_x.py",
            ]
            for script in scripts:
                with self.subTest(script=script.name):
                    result = subprocess.run(
                        [
                            sys.executable,
                            "-c",
                            "import runpy,sys; from pathlib import Path; "
                            "sys.path.insert(0,str(Path(sys.argv[1]).parent)); "
                            "m=runpy.run_path(sys.argv[1]); print(m['ROOT'])",
                            str(script),
                        ],
                        cwd=directory,
                        capture_output=True,
                        text=True,
                        check=True,
                    )
                    self.assertEqual(
                        result.stdout.splitlines(),
                        [str(target)],
                    )
            result = subprocess.run(
                [sys.executable, str(scripts[2]), "--list"],
                cwd=directory,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("[draft] topic/draft", result.stdout)


if __name__ == "__main__":
    unittest.main()
