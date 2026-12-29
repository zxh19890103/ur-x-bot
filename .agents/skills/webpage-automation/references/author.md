# Author a webpage automation

This workflow covers both creating a new automation and modifying an existing
one. Work only on the requested workflow and preserve other automations in the
same domain folder.

Run Python commands from the repository root with `.venv/bin/python`. Playwright
and PyYAML are already listed in `requirements.txt`.

## Gather requirements

Use information already provided. Ask only for missing details:

- Target URL and the play workflow's ordered interactions, including expected
  results. Steps are required; if they are missing or unclear, ask the user.
- Which values are fixed and which should be parameters in
  `play_{script-slug}/inputs.yaml`.
- Artifacts to save, if any.

Refine the user's description through discussion into a clear, ordered
specification. Do not invent missing steps or assume approval of the written
specification from a general request to create or modify a script.

Do not invent required parameter values or assume a consequential action is
approved. Before running an automation that submits, publishes, purchases,
deletes, or makes another consequential change, explain the action and get
explicit approval.

## Approve the steps specification

Before inspecting the live app for the play workflow or creating or modifying
its play script or page objects, save the refined steps in
`play_{script-slug}/steps.md` with YAML frontmatter:

```markdown
---
approved: false
---

1. Enter the configured search query.
2. Open the first result.
```

The example is illustrative; write the user's actual actions and expected
results. Present the saved specification to the user and request explicit
approval. Set `approved: true` only after they approve it. If they decline,
cancel, or request changes, leave it `false` and do not proceed with live-app
inspection or implementation.

For an existing workflow, read its steps file first. A missing file, missing or
non-boolean `approved` field, or `approved: false` is not approval; obtain
approval before proceeding. When agreed steps change, set `approved: false`
before revising the specification, then obtain explicit approval of the
revised version before continuing. An unchanged, already approved specification
may be reused.

The separate human-guided auth workflow may open a login page when needed for
authentication, but must not be used to inspect the play workflow before its
steps are approved. Specification approval does not authorize a consequential
live action; obtain separate approval before performing one.

## Inspect the page

Only after the steps specification is approved, inspect the live page before
selecting locators whenever an approved inspection method is available. If the
observed app requires changing the agreed steps, stop, reset `approved` to
`false`, revise the specification with the user, and obtain approval again
before continuing. Start one task-scoped inspector from the repository root and
reuse it for probes:

```bash
.venv/bin/python bootstrap/browser_session.py --url <target-url>
```

For an authenticated app, after the human-confirmed authentication flow has
saved a session, add
`--session artifacts/_automation/{domain-slug}/state/session.json`. Add
`--allow-origin <origin>` for each additional origin approved by the user.
Only supply the origins needed for the task; an origin includes scheme, host,
and non-default port.

For an explicitly requested persistent profile, use
`--profile-dir state/profile-<name>` instead of `--session`. The profile must
already exist and cannot be open in another Chromium process. Unlike a loaded
session file, a persistent profile is modified by browser activity and may
contain credentials. Keep it private.

The inspector prints a control URL and the path of a private temporary bearer
token file. Use the token from that file to authorize requests without printing
or sharing it. Use `/snapshot`, `/inspect`, `/screenshot`, `/navigate`, `/wait`,
and the action endpoints as appropriate; close with authenticated `POST /close`
when finished. The generic inspector never writes back the loaded session.
Page snapshots, screenshots, and locator results can contain sensitive data;
do not expose credentials or unrelated private data.

Origin checks are **best effort**, not a security boundary: Playwright may
follow HTTP redirects to unapproved origins before they can be detected.
Initial navigation requests to unapproved origins are blocked; after an
unapproved redirect, the inspector refuses to inspect or act on the resulting
main page. Subresource requests are not restricted. Tell the user about this
limitation before using the inspector with sensitive sessions. If inspection is
unavailable, ask for page details or evidence and report what was not verified.

## Authentication

Follow the entrypoint's authentication gate before authoring. If authentication
is required and `auth.py` is not in place, use the
[`auth` workflow](auth.md) to create and validate it before creating the play
script. If a required session is missing or known to be expired, offer the auth
workflow before proceeding. Do not ask whether authentication is required
again when a boolean `auth_required` is already recorded.

## Artifact layout

Use lower-case kebab-case slugs. Derive the domain slug from the target
hostname, and the script slug from the task. Keep `info.yaml` at the domain
level; steps and inputs belong to each script.

```text
artifacts/_automation/{domain-slug}/
  info.yaml
  auth.py                              # only when authentication is required
  state/                               # credentials; never commit
    session.json
    _raw-cookies.txt                   # only for cookie login
  pages/                               # reusable route-specific page objects
    __init__.py
    <page-name>.py
  play_{script-slug}/
    inputs.yaml
    steps.md
    run.py
  _output/
    {script-slug}/
      run-{year}-{month}-{date}-{hhMMss}/
```

`info.yaml` contains the domain's base URL, slug, authentication requirement,
and output-directory template—not steps or script inputs. The following
`auth_required` value is only an example; preserve the user's confirmed value:

```yaml
url: "https://example.com/"
domain_slug: "example-com"
auth_required: false
output_dir: "artifacts/_automation/example-com/_output/{script_slug}/run-{year}-{month}-{date}-{hhMMss}/"
```

Use the script slug and run-start timestamp (`YYYY-MM-DD-HHMMSS`) to resolve
the output template. Paths relative to the repository root are supported. If
`output_dir` is missing or empty, use
`artifacts/_automation/{domain-slug}/_output/{script-slug}/run-{year}-{month}-{date}-{hhMMss}/`.
Malformed configuration and filesystem errors must be reported; do not silently
change output locations.

Each `play_{script-slug}/steps.md` contains the approval frontmatter and the
ordered interactions and expected page state; it may also record relevant
inspection findings that do not change the agreed steps. Store every variable
task value in that script's `inputs.yaml`, not in the steps or Python source.
Include a description and actual user-provided value for each parameter. Ask
for required values that are missing.

```yaml
inputs:
  search_query:
    description: Text to enter in the search field
    required: true
    value: "user-provided query"
```

Use `inputs: {}` when a script has no parameters. The runtime validates
required values and passes the resulting parameter mapping as
`context.inputs`.

## Page objects

Put live-app interaction implementations in page objects under the domain's
`pages/` directory. Each page object represents an actual app page or a
coherent group of route variants with the same interface, including dynamic
route segments where appropriate. Use Python-compatible module and class names.
Create `pages/__init__.py` so play scripts can import the page objects.

Inspect the live app to identify its routes and page behavior; don't invent
routes or selectors. Page objects receive the runtime-owned `context.page` and
own their page-specific locators, navigation, waits, and interactions. Pass
variable task values as method arguments rather than hard-coding them. Let
interaction errors propagate to the runtime, and do not launch browsers or
perform actions at import time.

Reuse existing page objects when they match the actual page. Before modifying a
shared page object, inspect its existing callers and preserve their behavior;
validate affected workflows without performing unapproved live actions.
Authentication remains a separate human-confirmed step in `auth.py`.

## Play script contract

The shared runtime owns setup and teardown. A play script must expose a
synchronous `run(context)` function and avoid browser actions at module import
time. The runtime passes a context containing the script's `info`, `inputs`,
`page`, `browser`, `browser_context`, `output_dir`, `run_id`, and `logger`, plus
`get_env(name, default=None)` and `set_env(name, value)` helpers.

Keep `run(context)` focused on orchestrating page-object method calls in the
order documented by the approved steps file. The script must implement those
steps without adding, omitting, or changing the user's agreed interactions.
It reads parameters from `context.inputs`,
passes them to page-object methods, and coordinates any requested outputs under
`context.output_dir`. Put live-page locators and interactions in page objects,
not the play script. For a new play script, copy
`scripts/play.py.template` from this skill to the domain's
`play_{script-slug}/run.py`, add the needed page-object imports, and replace the
placeholder `run(context)` body with the workflow. The placeholder raises an
error until it is implemented; do not overwrite an existing play script with
the template. For example, given verified search and results pages:

```python
from pages.search import SearchPage
from pages.results import ResultsPage


def run(context):
    search = SearchPage(context.page)
    results = ResultsPage(context.page)
    search.perform_search(context.inputs["search_query"])
    results.open_first_result()
```

The example illustrates structure only; actual pages and methods depend on the
app and user-requested workflow. The runtime loads the saved session when
`auth_required` is true and opens the configured URL before calling
`run(context)`. The play script must not call `auth.py` to log in during a run.

## Create or modify

1. Inspect the existing domain folder and requested script before editing.
2. Create or update domain-level `info.yaml`.
3. Gather the required play steps, refine and save the `steps.md` specification,
   and obtain explicit approval as described above.
4. If needed, use the auth workflow to create and validate `auth.py` before the
   play script.
5. Inspect the live app, then create or update the matching `inputs.yaml` and
   route-specific page objects, checking shared callers.
6. Create or modify the play script to follow the approved specification.
7. Validate YAML and Python syntax for the changed play script and page objects
   with the repository's `.venv`. Do not run
   the automation unless the user asks; follow the run workflow and obtain
   explicit approval for consequential actions.

Summarize the files changed, validation performed, and any limits in inspection
or authentication.
