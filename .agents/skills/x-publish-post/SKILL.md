---
name: x-publish-post
description: Select a local X post artifact and publish it after explicit confirmation.
---

# Post a local draft to X

Run all repository Python scripts from the repository root with the local
`.venv/bin/python`, never system Python.

1. Run `.venv/bin/python .agents/skills/x-publish-post/scripts/post_x.py --list` to show available drafts.
2. Ask the user to choose an artifact, unless they already specified one.
3. Run `.venv/bin/python .agents/skills/x-publish-post/scripts/post_x.py --list-accounts` and use `ask_user` to ask which account to use for this publication. Account folders are named after their X usernames. Do not assume a default account. If the chosen account has no session, use the `x-login` skill to set it up.
4. Verify `post.md` and inspect the attached media in the artifact directory.
5. Show the exact text, media, and chosen account to the user and obtain explicit confirmation before running the publishing command. Do not ask again when they have already confirmed the same content and account.
6. Run `.venv/bin/python .agents/skills/x-publish-post/scripts/post_x.py --artifact artifacts/{topic}/{post-slug} --profile https://x.com/{username}`, using the exact selected folder name.
7. Report the verified post URL. Never claim success based only on a click or an HTTP response.

The publisher loads `state/{username}/x-session.json`, verifies the active X
account matches the selected username, and records the selected account when
marking a submission pending. Treat session files as credentials.

The script waits for readable profile posts before checking for duplicates,
verifies uploads, dismisses hashtag suggestions, and waits for X's post-creation
response and the composer to close before navigating. It then verifies the
returned post ID and text on the profile, including a video player for video
posts, refreshing if the post is not yet visible or profile content is still
loading. A video must be the only attachment; WebM must be converted to MP4
before publishing. It records
`submissionPending: true` before clicking Post, and refuses further submissions
for that artifact until its state is reconciled. The duplicate check only covers
posts loaded on the profile; it is not proof that no older duplicate exists.
Profile loading, account verification, composer loading, media upload and the
submission response wait without a time limit; stop the process if they cannot
complete. Profile verification after submission remains bounded, and a stopped
or unverified submission must be reconciled before another attempt.

If submission or verification fails, the post may still appear later. Do not
re-run the publisher or treat its absence from one profile load as proof of
failure. Check the profile and, if necessary, ask the user to verify in X.

- If the post exists, verify its exact text, account, URL, timestamp, and media;
  update `state.yml` with `posted: true`, the URL, the actual `postedAt`, and a
  current UTC `modifiedAt`, then remove `submissionPending` and
  `submissionPendingAccount`.
- If publication is conclusively ruled out, obtain the user's explicit
  confirmation before removing `submissionPending` and
  `submissionPendingAccount` and attempting another submission. Otherwise
  leave the pending state intact and report uncertainty.
