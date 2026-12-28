---
name: x-login
description: Sign in to X manually or import copied browser cookies and save a reusable session.
---

# Sign in to X

Run all repository Python scripts from the repository root with the local
`.venv/bin/python`, never system Python.

Ask which X username to use, unless the user already specified it, and choose
the method with the user if they have not specified one. Use the exact username
as the folder name. Run the command in an interactive terminal from the
repository root. Before creating either file, ensure the repository ignores
`state/` in Git.

- Manual login: `.venv/bin/python .agents/skills/x-login/scripts/login_x.py --account {username}`
- Copied cookies: place the tab-separated Chrome DevTools cookie rows in
  `state/{username}/raw.txt`, then run
  `.venv/bin/python .agents/skills/x-login/scripts/open_x_with_cookies.py --account {username}`.

The browser opens in a visible window. The user completes sign-in or verifies the
imported session, then presses Enter in the terminal to save it to
`state/{username}/x-session.json`. The saved state includes cookies and local
storage. Existing session state for that username will be replaced. The user
must verify the signed-in account matches the username before saving.

Treat both files as credentials: do not read or display their contents, commit
them, or ask the user to share passwords or cookie values in chat.
