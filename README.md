# AutoPosts

A local Python Playwright project for drafting and posting content to X.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
```

## Sign in to X

```bash
.venv/bin/python .agents/skills/x-login/scripts/login_x.py --account username
```

The browser opens X and waits for you to sign in. After sign-in, press Enter in the
terminal after verifying the account to save the session to
`state/username/x-session.json`.

### Open X with copied cookies

Copy the cookie rows from Chrome DevTools' Application > Cookies table into
`state/username/raw.txt`, preserving the tab-separated columns, then run:

```bash
.venv/bin/python .agents/skills/x-login/scripts/open_x_with_cookies.py --account username
```

The script imports X/Twitter cookies and opens a visible Chromium window. If you
are signed in to the selected account, press Enter in the terminal to save the
session, replacing that account's existing session. Otherwise press Ctrl+C. Both files contain login credentials:
keep them private and never commit or share them. The `state/` directory is
ignored by Git.

## Create a post

Use the `x-draft-post` agent skill in `.agents/skills/x-draft-post/SKILL.md`.
Posts are stored in `artifacts/{topic}/{post-slug}/post.md`.
The skill offers common screenshot sizes or custom dimensions before capture in
a visible browser after user confirmation (within 5 minutes). It can also
capture a silent browser video of up to 30 seconds, starting after user
confirmation and stopping early on request.
Video recording requires `ffmpeg` and `ffprobe` on PATH and produces H.264 MP4.

## Select and publish a local post

```bash
.venv/bin/python .agents/skills/x-publish-post/scripts/post_x.py --list
.venv/bin/python .agents/skills/x-publish-post/scripts/post_x.py --list-accounts
.venv/bin/python .agents/skills/x-publish-post/scripts/post_x.py --interactive --profile https://x.com/username
.venv/bin/python .agents/skills/x-publish-post/scripts/post_x.py --artifact artifacts/topic/post-slug --profile https://x.com/username
```

Choose an account from the username folders under `state/`; its profile is
`https://x.com/username` and its saved session is `state/username/x-session.json`.
The script verifies the signed-in account matches that username before posting.
Publishing starts automatically. The script checks recent profile posts for an
identical draft after they load, waits for attached media to finish processing,
then waits for X's post-creation response and the composer to close. It verifies
the new post's ID and text on the profile, refreshing it if updates are delayed.
For videos it also waits for X to finish processing and checks that the post
contains a video player. Use one video without other attachments.
Before submission it marks the artifact as pending; if verification fails, it
blocks another attempt until the state is reconciled. The pending state records
the selected account. Check X and follow the
recovery steps in the `x-publish-post` skill before retrying.
Each artifact still tracks one publication; use a separate draft artifact to
publish the same content to another account.
The profile must have at least one visible post for the pre-publication check.

## Inspect X in a persistent browser

For interactive page inspection, start a task-scoped browser session from the
repository root:

```bash
.venv/bin/python bootstrap/browser_session.py --account username
```

The script opens headed Chromium using the saved account session, verifies the
active account, and prints a localhost control URL plus a one-time bearer token.
Use that same endpoint for page snapshots, locator inspection, navigation,
waits, reloads, screenshots, and browser actions; do not start a fresh browser
for each probe. After navigation, use `POST /wait` for a page-specific selector
before taking a snapshot. The control API accepts only X and YouTube URLs and
listens only on `127.0.0.1`. Close the session with authenticated `POST /close`
after the task; the browser state is saved back to the ignored `state/`
directory.

To replay the YouTube search flow and save a fresh JSON snapshot and PNG:

```bash
.venv/bin/python bootstrap/replay_youtube_search.py --account username
```

This opens a separate visible browser, searches for “Sexy Dance,” scrolls one
viewport, opens the top visible result, and saves both files in a timestamped
folder under `artifacts/browser-snapshots/youtube-sexy-dance/`.

## Process replies to published posts

Use the `x-manage-replies` agent skill in
`.agents/skills/x-manage-replies/SKILL.md` to check replies on published
artifacts. The skill likes replies from other accounts, then presents each
reply and a proposed response for explicit approval before responding. It does
not like the published post itself.

## Use in another repository

Copy `.agents/skills/` into the target repository. In its Python environment,
install the dependencies from this repository's `requirements.txt` and run
`.venv/bin/python -m playwright install chromium`. Run the commands from the target
repository's root; its `artifacts/` and `state/` directories are used. Add
`state/` to the target repository's `.gitignore` before creating or copying any
login credentials.
