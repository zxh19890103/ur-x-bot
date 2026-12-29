from __future__ import annotations

import argparse
import importlib.util
import logging
import os
import re
import sys
import time
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

import yaml
from playwright.sync_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    Page,
    sync_playwright,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
SLUG_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
ENV_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
OUTPUT_TOKENS = {"script_slug", "year", "month", "date", "hhMMss"}
DEFAULT_OUTPUT_TEMPLATE = (
    "artifacts/_automation/{domain_slug}/_output/{script_slug}/"
    "run-{year}-{month}-{date}-{hhMMss}/"
)


@dataclass
class AutomationContext:
    info: dict[str, Any]
    inputs: dict[str, Any]
    script_path: Path
    output_dir: Path
    run_id: str
    browser: Browser
    browser_context: BrowserContext
    page: Page
    logger: logging.Logger

    @property
    def domain_slug(self) -> str:
        return str(self.info["domain_slug"])

    @property
    def script_slug(self) -> str:
        return self.script_path.parent.name.removeprefix("play_")

    @staticmethod
    def get_env(name: str, default: str | None = None) -> str | None:
        if not ENV_NAME_PATTERN.fullmatch(name):
            raise ValueError(f"Invalid environment variable name: {name!r}")
        return os.environ.get(name, default)

    @staticmethod
    def set_env(name: str, value: str) -> None:
        if not ENV_NAME_PATTERN.fullmatch(name):
            raise ValueError(f"Invalid environment variable name: {name!r}")
        if not isinstance(value, str):
            raise TypeError("Environment variable values must be strings.")
        os.environ[name] = value


def _read_yaml_mapping(path: Path, label: str) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise RuntimeError(f"Unable to read {label} at {path}: {error}") from error

    try:
        value = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise RuntimeError(f"Invalid YAML in {label} at {path}: {error}") from error
    if not isinstance(value, dict):
        raise RuntimeError(f"{label} at {path} must contain a YAML mapping.")
    return value


def load_info(path: Path, domain_slug: str) -> dict[str, Any]:
    info = _read_yaml_mapping(path, "info.yaml")
    url = info.get("url")
    if not isinstance(url, str) or not url.strip():
        raise RuntimeError(f"{path} must define a non-empty 'url'.")
    parsed_url = urlsplit(url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        raise RuntimeError(f"{path} 'url' must be an absolute HTTP(S) URL.")

    configured_slug = info.get("domain_slug")
    if configured_slug != domain_slug:
        raise RuntimeError(
            f"{path} domain_slug must match its folder name {domain_slug!r}."
        )
    if not isinstance(configured_slug, str) or not SLUG_PATTERN.fullmatch(configured_slug):
        raise RuntimeError(f"{path} domain_slug must be lower-case kebab-case.")

    if "auth_required" in info and not isinstance(info["auth_required"], bool):
        raise RuntimeError(f"{path} 'auth_required' must be a boolean.")

    output_template = info.get("output_dir")
    if output_template is not None and not isinstance(output_template, str):
        raise RuntimeError(f"{path} 'output_dir' must be a string when provided.")
    if isinstance(output_template, str) and output_template.strip():
        found_tokens = set(re.findall(r"\{([^{}]+)\}", output_template))
        missing_tokens = OUTPUT_TOKENS - found_tokens
        if missing_tokens:
            missing = ", ".join(sorted(missing_tokens))
            raise RuntimeError(
                f"{path} 'output_dir' must include these template tokens: {missing}."
            )
    return info


def load_inputs(path: Path) -> dict[str, Any]:
    document = _read_yaml_mapping(path, "script inputs")
    definitions = document.get("inputs")
    if not isinstance(definitions, dict):
        raise RuntimeError(f"{path} must define an 'inputs' mapping.")

    values: dict[str, Any] = {}
    for name, definition in definitions.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise RuntimeError(f"{path} contains an invalid input name: {name!r}.")
        if not isinstance(definition, dict):
            raise RuntimeError(f"Input {name!r} in {path} must be a mapping.")

        description = definition.get("description")
        if not isinstance(description, str) or not description.strip():
            raise RuntimeError(f"Input {name!r} in {path} needs a description.")
        required = definition.get("required", True)
        if not isinstance(required, bool):
            raise RuntimeError(f"Input {name!r} in {path} has a non-boolean required flag.")

        if "value" not in definition:
            if required:
                raise RuntimeError(f"Required input {name!r} has no value in {path}.")
            values[name] = None
            continue

        value = definition["value"]
        if required and (value is None or (isinstance(value, str) and not value.strip())):
            raise RuntimeError(f"Required input {name!r} has no value in {path}.")
        values[name] = value
    return values


def validate_script_path(path: Path, repository_root: Path = REPOSITORY_ROOT) -> Path:
    candidate = path if path.is_absolute() else repository_root / path
    script_path = candidate.resolve()
    automation_root = (repository_root / "artifacts" / "_automation").resolve()
    try:
        relative_path = script_path.relative_to(automation_root)
    except ValueError as error:
        raise RuntimeError(
            f"Play script must be inside {automation_root}."
        ) from error

    if (
        len(relative_path.parts) != 3
        or script_path.name != "run.py"
        or not script_path.parent.name.startswith("play_")
        or not SLUG_PATTERN.fullmatch(script_path.parent.name.removeprefix("play_"))
    ):
        raise RuntimeError(
            "Play script must be at {domain}/play_{slug}/run.py. "
            "Migrate any legacy flat-layout files first."
        )
    if not script_path.is_file():
        raise FileNotFoundError(f"Play script does not exist: {script_path}")
    return script_path


def resolve_output_directory(
    repository_root: Path,
    domain_slug: str,
    script_slug: str,
    info: dict[str, Any],
    started_at: datetime,
) -> Path:
    template = info.get("output_dir")
    if not isinstance(template, str) or not template.strip():
        template = DEFAULT_OUTPUT_TEMPLATE

    values = {
        "domain_slug": domain_slug,
        "script_slug": script_slug,
        "year": started_at.strftime("%Y"),
        "month": started_at.strftime("%m"),
        "date": started_at.strftime("%d"),
        "hhMMss": started_at.strftime("%H%M%S"),
    }

    token_pattern = re.compile(r"\{([^{}]+)\}")

    def replace_token(match: re.Match[str]) -> str:
        token = match.group(1)
        if token not in values:
            raise RuntimeError(f"Unsupported output_dir template token: {{{token}}}.")
        return values[token]

    output_value = token_pattern.sub(replace_token, template)
    if "{" in output_value or "}" in output_value:
        raise RuntimeError("Malformed braces in info.yaml output_dir template.")
    output_path = Path(output_value)
    if not output_path.is_absolute():
        output_path = repository_root / output_path
    return output_path.resolve()


def create_output_directory(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise FileExistsError(
            f"Run output directory already exists; refusing to reuse it: {path}"
        ) from error


def _load_play_module(script_path: Path) -> ModuleType:
    module_name = (
        f"_webpage_automation_{script_path.parent.parent.name}_{script_path.parent.name}"
    )
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load play script: {script_path}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _invoke_play_script(script_path: Path, context: AutomationContext) -> None:
    domain_path = str(script_path.parent.parent)
    add_domain_path = domain_path not in sys.path
    if add_domain_path:
        sys.path.insert(0, domain_path)
    try:
        module = _load_play_module(script_path)
        run = getattr(module, "run", None)
        if not callable(run):
            raise RuntimeError(
                f"{script_path} must define a synchronous run(context) function."
            )
        run(context)
    finally:
        if add_domain_path:
            sys.path.remove(domain_path)


def _verify_session(domain_dir: Path, page: Page, logger: logging.Logger) -> None:
    auth_file = domain_dir / "auth.py"
    if not auth_file.is_file():
        logger.warning("No auth.py session verifier; authentication has not been verified.")
        return
    spec = importlib.util.spec_from_file_location("_webpage_automation_auth", auth_file)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load authentication helper: {auth_file}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    verify = getattr(module, "verify_session", None)
    if verify is None:
        logger.warning("No session verifier in auth.py; authentication has not been verified.")
        return
    if not callable(verify):
        raise RuntimeError("auth.py verify_session must be a function.")
    verified = verify(page)
    if not isinstance(verified, bool):
        raise RuntimeError("auth.py verify_session must return a boolean.")
    if not verified:
        raise RuntimeError("Saved session is not authenticated. Run auth.py again.")


def _make_logger() -> logging.Logger:
    logger = logging.Logger(f"webpage_automation.{os.getpid()}.{time.monotonic_ns()}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    logger.addHandler(handler)
    return logger


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a webpage automation through the shared Playwright runtime."
    )
    parser.add_argument(
        "--script",
        required=True,
        help="Path to artifacts/_automation/{domain}/play_{slug}/run.py",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run Chromium without a visible browser window.",
    )
    parser.add_argument(
        "--keep-open",
        action="store_true",
        help="Wait for Enter before closing the browser (interactive terminal only).",
    )
    parser.add_argument(
        "--profile",
        help="Use a persistent profile named state/profile-{name}.",
    )
    args = parser.parse_args(argv)
    if args.headless and args.keep_open:
        parser.error("--keep-open cannot be used with --headless.")
    if args.profile is not None and not SLUG_PATTERN.fullmatch(args.profile):
        parser.error("--profile must be a lower-case kebab-case name.")
    return args


def _wait_for_enter(logger: logging.Logger) -> None:
    if not sys.stdin.isatty():
        logger.warning("--keep-open requested without an interactive terminal; closing browser.")
        return
    try:
        input("Browser is still open. Press Enter to close it...")
    except EOFError:
        logger.warning("Input closed; closing browser.")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    logger = _make_logger()
    environment_before = os.environ.copy()
    started_at = datetime.now()
    started_clock = time.monotonic()
    run_id = started_at.strftime("%Y-%m-%d-%H%M%S")
    output_dir: Path | None = None
    status = 1

    try:
        script_path = validate_script_path(Path(args.script), REPOSITORY_ROOT)
        play_dir = script_path.parent
        domain_dir = play_dir.parent
        domain_slug = domain_dir.name
        script_slug = play_dir.name.removeprefix("play_")
        info_path = domain_dir / "info.yaml"
        inputs_path = play_dir / "inputs.yaml"
        info = load_info(info_path, domain_slug)
        inputs = load_inputs(inputs_path)
        auth_required = info.get("auth_required", False)
        session_path = domain_dir / "state" / "session.json"
        if args.profile is not None and auth_required:
            raise RuntimeError(
                "Persistent profiles cannot be combined with auth_required: true; "
                "use the saved session workflow instead."
            )
        if "auth_required" not in info and (
            (domain_dir / "auth.py").exists() or session_path.exists()
        ):
            logger.warning(
                "info.yaml omits auth_required; saved authentication will not be loaded."
            )
        if auth_required and not session_path.is_file():
            raise FileNotFoundError(
                f"Saved session not found at {session_path}; run auth.py first."
            )
        output_dir = resolve_output_directory(
            REPOSITORY_ROOT, domain_slug, script_slug, info, started_at
        )
        create_output_directory(output_dir)

        logger.info("START %s / %s (run %s)", domain_slug, script_slug, run_id)
        logger.info("Output: %s", output_dir)

        with ExitStack() as resources:
            playwright = resources.enter_context(sync_playwright())
            if args.profile is not None:
                profile = REPOSITORY_ROOT / "state" / f"profile-{args.profile}"
                if profile.is_symlink():
                    raise RuntimeError(f"Profile directory must not be a symlink: {profile}")
                profile.mkdir(mode=0o700, parents=True, exist_ok=True)
                browser_context = playwright.chromium.launch_persistent_context(
                    user_data_dir=str(profile),
                    headless=args.headless,
                    accept_downloads=True,
                )
                resources.callback(browser_context.close)
                browser = browser_context.browser
                if browser is None:
                    raise RuntimeError("Persistent context has no browser instance.")
            else:
                browser = playwright.chromium.launch(headless=args.headless)
                resources.callback(browser.close)
                if auth_required:
                    try:
                        browser_context = browser.new_context(
                            accept_downloads=True, storage_state=str(session_path)
                        )
                    except PlaywrightError:
                        raise RuntimeError(
                            "Could not load saved session; run auth.py again."
                        ) from None
                else:
                    browser_context = browser.new_context(accept_downloads=True)
                resources.callback(browser_context.close)
            page = browser_context.new_page()
            page.goto(info["url"], wait_until="domcontentloaded", timeout=90_000)
            if auth_required:
                _verify_session(domain_dir, page, logger)

            context = AutomationContext(
                info=info,
                inputs=inputs,
                script_path=script_path,
                output_dir=output_dir,
                run_id=run_id,
                browser=browser,
                browser_context=browser_context,
                page=page,
                logger=logger,
            )
            try:
                _invoke_play_script(script_path, context)
            except Exception:
                logger.exception("Automation failed.")
                status = 1
            else:
                status = 0

            if args.keep_open:
                _wait_for_enter(logger)
    except Exception:
        logger.exception("Automation could not complete.")
        status = 1
    finally:
        os.environ.clear()
        os.environ.update(environment_before)
        duration = time.monotonic() - started_clock
        result = "SUCCESS" if status == 0 else "FAILED"
        details = f"run {run_id}; duration {duration:.1f}s"
        if output_dir is not None:
            details += f"; output {output_dir}"
        logger.log(logging.INFO if status == 0 else logging.ERROR, "%s: %s", result, details)
        for handler in list(logger.handlers):
            handler.flush()
            logger.removeHandler(handler)
            handler.close()
    return status


if __name__ == "__main__":
    raise SystemExit(main())
