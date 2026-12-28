---
name: x-manage-replies
description: Find audience replies to published X post artifacts, like replies from other accounts, and draft responses for user approval.
---

# Process replies to published X posts

Use this skill when the user asks to check or respond to replies on their
published X posts.

Run repository Python scripts from the repository root with `.venv/bin/python`.
Treat `state/{username}/x-session.json` as credentials: never read, display, or
share its contents.

## Browser session

Start one browser session on demand for this workflow; do not keep it running
between tasks. After selecting the posts and deriving the account handle, start
the bridge in a background terminal:

```bash
.venv/bin/python bootstrap/browser_session.py --account {username}
```

Wait for `Browser session ready`, then retain the printed `control_url` and
one-time bearer token for this task. The bridge opens a visible Chromium window
and verifies the signed-in account. If verification fails, stop and use the
`x-login` skill; do not continue in an unverified session.

Use the same bridge for all page inspection and interaction in this workflow.
Send requests to its `control_url` with the printed bearer token:

- `GET /snapshot` to read visible page text and controls
- `GET /inspect?selector=...` to inspect locator matches
- `POST /navigate` with `{"url":"https://x.com/..."}` to open a post
- `POST /reload` to reload the current page
- `POST /wait` with a selector and optional `timeout_ms` to wait for page content
- `POST /click` with `{"selector":"..."}` to click one unique visible element
- `POST /fill` or `/type` with a selector and text to enter content
- `POST /scroll` with a direction to load more content
- `GET /screenshot` to capture the current page

Use only X URLs and inspect the page before interacting. Never expose the
bearer token or saved session contents. Close the bridge with authenticated
`POST /close` when finished and confirm its process exits.

## Find published posts

1. Find artifacts under `artifacts/{topic}/{post-slug}/` that have a `post.md`
   and a `state.yml` with `posted: true` and a valid X status URL in `url`.
   Ignore drafts and artifacts with pending or unverified submissions.
2. Show the user the matching artifact paths and post URLs. Ask which posts to
   check unless they specified an artifact or explicitly asked to check all.
   If none are published, report that and stop.
3. Derive the author handle from each selected post URL. Use
   `state/{username}/x-session.json` for that handle. If the session is missing,
   use the `x-login` skill. Verify the active X account matches the handle
   before interacting with the post.

## Process replies

Use the browser session above to open each selected status URL. Read the
replies that X has loaded for that post; do not claim to have checked replies
that were not visible or could not be loaded. If needed, ask the user whether
to load more replies.

If X shows a "Show probable spam" control, expand it and inspect those replies
as well. Apply the user's like policy to replies there, and make clear in the
summary if X categorized any processed reply as probable spam.

For each reply from an account other than the post author:

1. Skip it if it is already liked. Otherwise like it and verify that X shows it
   as liked. Do not like the published post itself.
2. Show the user the reply text, its author, and a proposed response. Draft a
   concise, context-aware response in the user's voice, or use response text
   supplied by the user. Do not send a reply until the user explicitly approves
   that exact response. Approval of one response does not approve other
   responses.
3. After approval, open the reply composer from that specific audience reply.
   Verify that the composer targets that reply (not just the original post) and
   contains the exact approved text before sending. If the target or text cannot
   be verified, do not submit.
4. Send the response once and verify that it appears in the conversation.
   Report any failed or uncertain action; do not retry a reply submission if X
   may already have accepted it until checking whether it appeared.

Do not respond to the user's own replies. Preserve the meaning of the audience
reply and avoid inventing facts, commitments, or endorsements. If a reply is
ambiguous, sensitive, abusive, or otherwise inappropriate to engage with,
skip drafting a response and explain why; liking still follows the user's
instruction to like all replies from other accounts.

At the end, summarize the posts checked, replies liked, replies answered, and
any replies or actions skipped, failed, or left uncertain. Distinguish replies
visible during this check from replies that may exist outside the loaded
conversation.
