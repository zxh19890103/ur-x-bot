---
name: webpage-automation
description: Authenticate, author, or run reusable, input-driven Python Playwright automations for webpages.
---

# Webpage automation

This skill has three workflows:

- **Auth** establishes the authentication requirement or handles sign-in and
  reauthentication. Follow [`references/auth.md`](references/auth.md).
- **Author** means create a new automation or modify an existing one. Follow
  [`references/author.md`](references/author.md).
- **Run** means execute an existing automation. Follow
  [`references/run.md`](references/run.md).

Identify the target app and domain folder, asking for missing details. Identify
the user's intended workflow; if it is unclear, ask them to choose. If they
request multiple workflows, clarify their order when needed.

Before authoring or running, check the domain's `info.yaml`:

- If the boolean `auth_required` is present, whether `true` or `false`, do not
  ask whether authentication is required again; continue to author or run.
- If the file or field is absent, enter the auth workflow to establish and
  record the requirement, then resume the requested workflow. If the user
  already explicitly supplied the answer, use it rather than asking again.
- If the file is malformed or the field is not a boolean, report the error;
  do not treat it as missing or silently overwrite it.

An explicit request to sign in or reauthenticate also enters auth. When
authentication is required and a session is missing or known to be expired,
offer the auth workflow before continuing. Do not silently start sign-in.

Use the shared runtime at
`.agents/skills/webpage-automation/scripts/runtime.py` to execute play scripts.
Run Python commands from the repository root with `.venv/bin/python`.
