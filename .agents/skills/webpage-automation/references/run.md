# Run a webpage automation

Use this workflow only to execute an existing
`artifacts/_automation/{domain-slug}/play_{script-slug}/run.py`. Do not edit the
workflow's `info.yaml`, inputs, steps, authentication helper, page objects, or
play script while running it.

## Select and review

If the user has not specified which automation to run, ask for the domain and
script slug. Read the selected play script, its `steps.md`, and the page-object
methods it calls to summarize the intended actions, including consequential
actions inside those methods. Confirm required parameter values in its
`inputs.yaml`; values in that file are the script's parameters.

Before execution, describe any action that submits, publishes, purchases,
deletes, or otherwise changes external state, and get explicit user approval.
Do not infer approval from a request to author or inspect a script.

## Execute

Run the shared runtime from the repository root:

```bash
.venv/bin/python .agents/skills/webpage-automation/scripts/runtime.py \
  --script artifacts/_automation/{domain-slug}/play_{script-slug}/run.py
```

The runtime loads the domain's `info.yaml` and selected script's
`play_{script-slug}/inputs.yaml`, validates them, creates a unique timestamped
output directory, starts headed Chromium, opens the configured URL, and invokes
the script's synchronous `run(context)` function. When `auth_required: true`,
it loads `state/session.json` into the browser context before navigation. A
missing or invalid session fails the run; offer the
[`auth` workflow](auth.md) for human-confirmed authentication before retrying.
If `auth.py` provides `verify_session(page)`, the runtime checks it after
navigation and stops on failure. Without a verifier it warns that the saved session has not
been verified; it cannot detect every expired session. Before invoking the
runtime through this skill, apply the entrypoint's gate when `auth_required` is
absent, even though the runtime itself supports legacy unauthenticated files.

The script receives parsed parameters as `context.inputs`; it must save
requested artifacts to `context.output_dir`. Use `context.logger` for consistent
task output.

The runtime reads environment variables from the current process. Its
`context.set_env(name, value)` helper changes the environment only for the
runtime process; it does not persist values to a file. Do not print secrets.
Authentication state is managed by the domain-specific authentication flow,
not by environment persistence in the runtime.

On completion, the runtime prints a standardized success or failure summary,
duration, and output directory. It closes browser resources it started even if
the script fails. To run headless, add `--headless`. To keep the owned browser
open until Enter is pressed for debugging, add `--keep-open`; this option
requires an interactive terminal.

The output directory is selected by `info.yaml`'s `output_dir` template, or
defaults to
`artifacts/_automation/{domain-slug}/_output/{script-slug}/run-{year}-{month}-{date}-{hhMMss}/`.
Each run gets a fresh folder. The runtime never closes the separate persistent
`bootstrap/browser_session.py` session.

To opt into a persistent Chromium profile, add `--profile <name>` to the
runtime command. The lower-case kebab-case name resolves to
`state/profile-<name>/`; the runtime creates it if necessary. Profiles persist
cookies and other browser data and must remain private and uncommitted. Do not
open the same profile concurrently. This option cannot be combined with
`auth_required: true`; those workflows continue to use their saved sessions.

Report the exit result and output directory. Do not claim success if the
runtime reports an error.
