# Authenticate a webpage automation

This workflow establishes the app's authentication requirement and handles
human-confirmed login or reauthentication. It applies to the selected domain
under `artifacts/_automation/{domain-slug}/`.

## Establish the requirement

Read `info.yaml` if it exists. If `auth_required` is already a boolean, keep
that answer and do not ask the requirement question again. If it is absent,
ask whether the app requires authentication unless the user already explicitly
answered. Record `auth_required: true` or `false` in the domain's `info.yaml`,
preserving existing configuration. For a new domain, obtain the target URL and
derive the domain slug before creating `info.yaml` with those fields and the
confirmed boolean.

If existing YAML is malformed or `auth_required` is not a boolean, report the
error instead of silently replacing it. If the user explicitly wants to change
a previously recorded requirement, confirm the new value and update it.

If authentication is not required, return to the requested author or run
workflow; do not create `auth.py`. If the user explicitly asks to sign in while
`auth_required` is false, clarify whether they intend to change the recorded
requirement before changing it or starting login.

## Prepare authentication

When authentication is required, collaborate with the user to create and
validate the domain's `auth.py` if it is not already in place. Authoring must
not create the task's play script until the authentication flow is in place.
An existing valid session does not require the user to sign in again merely
because they are authoring or running.

When login or reauthentication is requested or needed, ask for the login URL
and whether to use manual login or copied Chrome DevTools tab-separated cookie
rows, unless already specified. For cookies, ask the user to place them locally
in `artifacts/_automation/{domain-slug}/state/_raw-cookies.txt`; never request
the contents in chat. Check that credential files are Git-ignored before they
are created. Never print their contents, hard-code secrets, or put credentials
in `inputs.yaml`.

Implement `auth.py` as a standalone headed-browser authentication script. It
must accept a login URL, a choice of manual or cookie login, and a path to a
new confirmation signal file. For cookie login, parse the local DevTools rows,
validate their format and domains against the app's approved cookie domains,
and load them into the browser context before navigating. Use the standalone
`scripts/cookie_parser.py` in this skill: `parse_cookies(text, allowed_domains)`
returns cookies suitable for `context.add_cookies`. Specify an explicit
non-empty collection of approved ASCII hostnames; matching is exact,
case-insensitive, and ignores a leading dot. Subdomains must be approved
separately. The parser preserves valid partition keys using Playwright's
`partitionKey` field and rejects malformed or unapproved partition keys without
printing values. Coordinate approved sign-in and partition-key domains with the
user.

For a domain-level `auth.py`, import the skill-owned parser without copying it:

```python
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / ".agents/skills/webpage-automation/scripts"))
from cookie_parser import parse_cookies
```

Read `_raw-cookies.txt` locally and pass its contents with the user-approved
domain collection to `parse_cookies`. Never log the input or parsed cookies.

## Sign in and save state

After navigation, print a readiness message and wait at most five minutes for
the signal while keeping the browser responsive. Start `auth.py` in the
background with a unique, initially nonexistent signal path in a private
temporary location. Once it reports readiness, ask **Ready or not?** with Yes
and No choices, explaining that Yes replaces any existing saved session. Only
after an explicit Yes, and only while the process is still waiting, create the
signal. On No, decline, cancellation, timeout, or process exit, stop the
script if necessary without creating a signal. Remove the signal after the
process exits. The script must check its deadline before accepting the signal
and must never save state on a timeout or interrupted run.

After receiving the signal, use an app-specific signed-in indicator when one
can be reliably established with the user. Provide `verify_session(page) ->
bool` in `auth.py` for the runtime to check the same indicator, and refuse to
save when verification fails. Make `auth.py` safe to import: browser startup
and interactive login must run only under `if __name__ == "__main__"`. If no
reliable indicator is available, omit the verifier and explicitly tell the
user that their Yes is the only confirmation.

Save Playwright storage state to a private temporary file in the domain's
`state/` directory, then atomically replace `state/session.json` only after
successful confirmation and verification. Restrict credential-file permissions,
clean up the temporary file on errors, and leave the old session unchanged on
No, timeout, cancellation, or error.

After successful authentication, return to the requested author or run
workflow. If authentication is declined or fails, report that and do not
continue a workflow that requires the session.
