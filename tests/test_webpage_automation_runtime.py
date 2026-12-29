import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1]
        / ".agents/skills/webpage-automation/scripts"
    ),
)
import runtime


class WebpageAutomationRuntimeTests(unittest.TestCase):
    def test_play_template_requires_a_workflow_implementation(self) -> None:
        template = Path(runtime.__file__).with_name("play.py.template")
        with tempfile.TemporaryDirectory() as directory:
            play_dir = Path(directory) / "domain" / "play_example"
            play_dir.mkdir(parents=True)
            play_script = play_dir / "run.py"
            play_script.write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

            with self.assertRaisesRegex(NotImplementedError, "page objects"):
                runtime._invoke_play_script(play_script, object())

    def test_load_inputs_returns_parameter_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inputs.yaml"
            path.write_text(
                "inputs:\n"
                "  query:\n"
                "    description: Search text\n"
                "    required: true\n"
                "    value: river\n",
                encoding="utf-8",
            )

            self.assertEqual(runtime.load_inputs(path), {"query": "river"})

    def test_load_inputs_rejects_missing_required_value(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inputs.yaml"
            path.write_text(
                "inputs:\n"
                "  query:\n"
                "    description: Search text\n"
                "    required: true\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(RuntimeError, "Required input 'query'"):
                runtime.load_inputs(path)

    def test_resolve_output_directory_expands_run_template(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            info = {
                "output_dir": (
                    "artifacts/_automation/example-com/_output/{script_slug}/"
                    "run-{year}-{month}-{date}-{hhMMss}/"
                )
            }
            started_at = datetime(2026, 12, 28, 9, 38, 29)

            output = runtime.resolve_output_directory(
                root, "example-com", "search", info, started_at
            )

            self.assertEqual(
                output,
                root
                / "artifacts/_automation/example-com/_output/search/"
                "run-2026-12-28-093829",
            )

    def test_resolve_output_directory_uses_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            started_at = datetime(2026, 12, 28, 9, 38, 29)

            output = runtime.resolve_output_directory(
                root, "example-com", "search", {}, started_at
            )

            self.assertEqual(
                output,
                root
                / "artifacts/_automation/example-com/_output/search/"
                "run-2026-12-28-093829",
            )

    def test_play_script_can_import_shared_domain_page_objects(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            domain = Path(directory) / "example-com"
            play_dir = domain / "play_search"
            play_dir.mkdir(parents=True)
            pages = domain / "pages"
            pages.mkdir()
            (pages / "__init__.py").write_text("", encoding="utf-8")
            play_path = play_dir / "run.py"
            marker_path = domain / "page-called"
            (pages / "search.py").write_text(
                "from pathlib import Path\n"
                "def perform():\n"
                "    Path(__file__).parent.parent.joinpath('page-called').write_text('called')\n",
                encoding="utf-8",
            )
            play_path.write_text(
                "from pages.search import perform\n"
                "def run(context):\n"
                "    perform()\n",
                encoding="utf-8",
            )

            with patch.dict(sys.modules):
                runtime._invoke_play_script(play_path, object())

            self.assertEqual(marker_path.read_text(encoding="utf-8"), "called")

    def test_script_path_requires_new_play_directory_layout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            domain = root / "artifacts" / "_automation" / "example-com"
            play_dir = domain / "play_search"
            play_dir.mkdir(parents=True)
            script = play_dir / "run.py"
            script.touch()
            legacy = domain / "play_search.py"
            legacy.touch()
            self.assertEqual(runtime.validate_script_path(script, root), script)
            with self.assertRaisesRegex(RuntimeError, "Migrate"):
                runtime.validate_script_path(legacy, root)
            with self.assertRaises(RuntimeError):
                runtime.validate_script_path(domain / "search" / "run.py", root)

    def test_environment_helpers_use_process_environment(self) -> None:
        name = "WEBPAGE_AUTOMATION_TEST_VALUE"
        previous = os.environ.get(name)
        try:
            runtime.AutomationContext.set_env(name, "temporary")
            self.assertEqual(runtime.AutomationContext.get_env(name), "temporary")
        finally:
            if previous is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = previous

    def test_main_runs_script_and_closes_owned_browser(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            domain = root / "artifacts" / "_automation" / "example-com"
            play_dir = domain / "play_search"
            play_dir.mkdir(parents=True)
            script_path = play_dir / "run.py"
            script_path.write_text(
                "def run(context):\n"
                "    assert context.inputs['query'] == 'river'\n"
                "    assert context.domain_slug == 'example-com'\n"
                "    assert context.script_slug == 'search'\n"
                "    context.set_env('WEBPAGE_AUTOMATION_RUN_VALUE', 'temporary')\n"
                "    (context.output_dir / 'finished.txt').write_text(context.run_id)\n",
                encoding="utf-8",
            )
            (domain / "info.yaml").write_text(
                "url: https://example.com/\n"
                "domain_slug: example-com\n"
                "output_dir: "
                "artifacts/_automation/example-com/_output/{script_slug}/"
                "run-{year}-{month}-{date}-{hhMMss}/\n",
                encoding="utf-8",
            )
            (play_dir / "inputs.yaml").write_text(
                "inputs:\n"
                "  query:\n"
                "    description: Search query\n"
                "    value: river\n",
                encoding="utf-8",
            )

            playwright_manager = MagicMock()
            playwright = playwright_manager.__enter__.return_value
            browser = playwright.chromium.launch.return_value
            browser_context = browser.new_context.return_value
            page = browser_context.new_page.return_value
            env_name = "WEBPAGE_AUTOMATION_RUN_VALUE"
            previous = os.environ.get(env_name)
            try:
                with (
                    patch.object(runtime, "REPOSITORY_ROOT", root),
                    patch.object(runtime, "sync_playwright", return_value=playwright_manager),
                ):
                    status = runtime.main(
                        ["--script", str(script_path.relative_to(root))]
                    )
                self.assertEqual(status, 0)
                self.assertEqual(os.environ.get(env_name), previous)
            finally:
                if previous is None:
                    os.environ.pop(env_name, None)
                else:
                    os.environ[env_name] = previous

            browser.new_context.assert_called_once_with(accept_downloads=True)
            page.goto.assert_called_once_with(
                "https://example.com/",
                wait_until="domcontentloaded",
                timeout=90_000,
            )
            browser_context.close.assert_called_once()
            browser.close.assert_called_once()
            playwright_manager.__exit__.assert_called_once()
            output_files = list(
                (
                    root
                    / "artifacts/_automation/example-com/_output/search"
                ).glob("run-*/finished.txt")
            )
            self.assertEqual(len(output_files), 1)

    def test_authenticated_run_loads_state_and_checks_verifier(self) -> None:
        for state in ("missing", "valid", "expired"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                domain = root / "artifacts" / "_automation" / "example-com"
                play_dir = domain / "play_search"
                play_dir.mkdir(parents=True)
                script = play_dir / "run.py"
                script.write_text(
                    "def run(context):\n"
                    "    (context.output_dir / 'finished.txt').touch()\n",
                    encoding="utf-8",
                )
                (domain / "info.yaml").write_text(
                    "url: https://example.com/\n"
                    "domain_slug: example-com\n"
                    "auth_required: true\n",
                    encoding="utf-8",
                )
                (play_dir / "inputs.yaml").write_text(
                    "inputs: {}\n", encoding="utf-8"
                )
                (domain / "auth.py").write_text(
                    f"def verify_session(page):\n    return {state == 'valid'}\n",
                    encoding="utf-8",
                )
                session = domain / "state" / "session.json"
                if state != "missing":
                    session.parent.mkdir()
                    session.write_text("{}", encoding="utf-8")

                manager = MagicMock()
                browser = manager.__enter__.return_value.chromium.launch.return_value
                with (
                    patch.object(runtime, "REPOSITORY_ROOT", root),
                    patch.object(runtime, "sync_playwright", return_value=manager) as start,
                ):
                    status = runtime.main(["--script", str(script)])

                if state == "missing":
                    self.assertEqual(status, 1)
                    start.assert_not_called()
                else:
                    browser.new_context.assert_called_once_with(
                        accept_downloads=True, storage_state=str(session.resolve())
                    )
                    browser.close.assert_called_once()
                    self.assertEqual(status, 0 if state == "valid" else 1)
                    outputs = list(domain.glob("_output/search/run-*/finished.txt"))
                    self.assertEqual(len(outputs), 1 if state == "valid" else 0)

    def test_profile_is_opt_in_and_persistent_context_is_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            domain = root / "artifacts" / "_automation" / "example-com"
            play_dir = domain / "play_search"
            play_dir.mkdir(parents=True)
            script = play_dir / "run.py"
            script.write_text(
                "def run(context):\n"
                "    assert context.browser is context.browser_context.browser\n",
                encoding="utf-8",
            )
            (domain / "info.yaml").write_text(
                "url: https://example.com/\ndomain_slug: example-com\nauth_required: false\n",
                encoding="utf-8",
            )
            (play_dir / "inputs.yaml").write_text("inputs: {}\n", encoding="utf-8")
            manager = MagicMock()
            chromium = manager.__enter__.return_value.chromium
            context = chromium.launch_persistent_context.return_value
            with (
                patch.object(runtime, "REPOSITORY_ROOT", root),
                patch.object(runtime, "sync_playwright", return_value=manager),
            ):
                status = runtime.main(["--script", str(script), "--profile", "xhzhang"])
            self.assertEqual(status, 0)
            profile = root / "state" / "profile-xhzhang"
            self.assertTrue(profile.is_dir())
            chromium.launch_persistent_context.assert_called_once_with(
                user_data_dir=str(profile), headless=False, accept_downloads=True
            )
            chromium.launch.assert_not_called()
            context.close.assert_called_once()

    def test_profile_rejects_invalid_name_and_authenticated_workflow(self) -> None:
        with self.assertRaises(SystemExit):
            runtime._parse_args(["--script", "run.py", "--profile", "../outside"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            domain = root / "artifacts" / "_automation" / "example-com"
            play_dir = domain / "play_search"
            play_dir.mkdir(parents=True)
            script = play_dir / "run.py"
            script.write_text("def run(context): pass\n", encoding="utf-8")
            (domain / "info.yaml").write_text(
                "url: https://example.com/\ndomain_slug: example-com\nauth_required: true\n",
                encoding="utf-8",
            )
            (play_dir / "inputs.yaml").write_text("inputs: {}\n", encoding="utf-8")
            with (
                patch.object(runtime, "REPOSITORY_ROOT", root),
                patch.object(runtime, "sync_playwright") as start,
            ):
                status = runtime.main(["--script", str(script), "--profile", "xhzhang"])
            self.assertEqual(status, 1)
            start.assert_not_called()

    def test_workflows_in_one_domain_use_their_own_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            domain = root / "artifacts" / "_automation" / "example-com"
            domain.mkdir(parents=True)
            (domain / "info.yaml").write_text(
                "url: https://example.com/\ndomain_slug: example-com\n",
                encoding="utf-8",
            )
            scripts = []
            for slug in ("first", "second"):
                play_dir = domain / f"play_{slug}"
                play_dir.mkdir()
                script = play_dir / "run.py"
                script.write_text(
                    "def run(context):\n"
                    "    (context.output_dir / 'value.txt').write_text("
                    "context.inputs['query'])\n",
                    encoding="utf-8",
                )
                (play_dir / "inputs.yaml").write_text(
                    f"inputs:\n  query:\n    description: Search\n    value: {slug}\n",
                    encoding="utf-8",
                )
                scripts.append(script)

            with (
                patch.object(runtime, "REPOSITORY_ROOT", root),
                patch.object(runtime, "sync_playwright"),
            ):
                for script in scripts:
                    self.assertEqual(runtime.main(["--script", str(script)]), 0)

            for slug in ("first", "second"):
                results = list((domain / "_output" / slug).glob("run-*/value.txt"))
                self.assertEqual(len(results), 1)
                self.assertEqual(results[0].read_text(encoding="utf-8"), slug)

    def test_info_rejects_non_boolean_auth_required(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "info.yaml"
            path.write_text(
                'url: https://example.com/\ndomain_slug: example-com\nauth_required: "true"\n',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "must be a boolean"):
                runtime.load_info(path, "example-com")


if __name__ == "__main__":
    unittest.main()
