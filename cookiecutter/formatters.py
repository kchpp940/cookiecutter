"""Standard formatters for user-visible output.

This module provides the OutputPresenter — a single, centralized class
that formats ALL user-visible text produced by Cookiecutter, including:

- Success summaries
- Dry-run previews
- Replay/cache management output
- Error/exception messages
- Verbose/debug details

CLI code creates an OutputPresenter and calls its methods; it never
builds output strings directly.  The core generation layer (main.py)
returns an OutputResult data object and never formats text.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

    from cookiecutter.exceptions import (
        CookiecutterException,
        UndefinedVariableInTemplate,
    )


# ---------------------------------------------------------------------------
# Data object – the only thing main.py returns to the CLI
# ---------------------------------------------------------------------------

@dataclass
class OutputResult:
    """Carries raw generation data from the core layer to the CLI layer.

    The core generation pipeline (main.cookiecutter) populates this
    object and returns it.  The CLI passes it to OutputPresenter to
    produce formatted user-visible text.

    Instances are *path-like*: ``str(result)`` and ``os.fspath(result)``
    both return ``project_dir``, so callers that treat the return value
    as a plain string continue to work without modification.
    """

    project_dir: str
    template: str
    context: dict[str, Any]
    output_dir: str
    dry_run: bool = False

    def __str__(self) -> str:
        return self.project_dir

    def __fspath__(self) -> str:
        return self.project_dir


# ---------------------------------------------------------------------------
# Internal helper
# ---------------------------------------------------------------------------

def _safe_json(obj: Any, **kwargs: Any) -> str:
    """JSON-serialize *obj*, falling back to ``repr`` on failure."""
    try:
        return json.dumps(obj, **kwargs)
    except TypeError:
        return repr(obj)


# ---------------------------------------------------------------------------
# Presenter – every user-visible string lives here
# ---------------------------------------------------------------------------

class OutputPresenter:
    """Centralized formatter for every type of output Cookiecutter emits.

    Methods are organised into five groups matching the original request:

    1. Success summary      – ``format_success``
    2. Dry-run preview      – ``format_dry_run``
    3. Replay / cache       – ``format_replay_loaded``, ``format_replay_saved``,
                               ``format_cache_cleanup``
    4. Exception / error    – ``format_exception``,
                               ``format_undefined_variable_error``,
                               ``format_template_list_error``
    5. Verbose / debug      – ``format_verbose_context``,
                               ``format_verbose_replay_context``,
                               ``format_verbose_prompting_context``,
                               ``format_verbose_repo_dir``

    The CLI layer instantiates this class once and calls the methods it
    needs.  The core layer NEVER imports or uses this class.
    """

    # -- 1. Success summary -----------------------------------------------

    @staticmethod
    def format_success(result: OutputResult) -> str:
        """Return a short message confirming successful generation."""
        return f"Project generated successfully at {result.project_dir}"

    # -- 2. Dry-run preview -----------------------------------------------

    @staticmethod
    def format_dry_run(result: OutputResult) -> str:
        """Return a preview of what *would* be generated."""
        lines = [
            "=== Dry Run Preview ===",
            f"Template: {result.template}",
            f"Output directory: {os.path.abspath(result.output_dir)}",
            "",
        ]

        cc = result.context.get("cookiecutter", {})
        visible = {k: v for k, v in cc.items() if not k.startswith("_")}

        if visible:
            lines.append("Resolved variables:")
            for key, value in visible.items():
                lines.append(f"  {key}: {value!r}")

        return "\n".join(lines)

    # -- Template list (bonus, used by --list-installed) ------------------

    @staticmethod
    def format_template_list(names: Iterable[str]) -> str:
        """Return a formatted listing of installed template names."""
        name_list = list(names)
        lines = [f"{len(name_list)} installed templates:"]
        for name in sorted(name_list):
            lines.append(f" * {name}")
        return "\n".join(lines)

    # -- 3. Replay / cache management -------------------------------------

    @staticmethod
    def format_replay_loaded(template_name: str, replay_file: str) -> str:
        """Return a message indicating replay data was loaded from disk."""
        return f"Loaded replay data for '{template_name}' from {replay_file}"

    @staticmethod
    def format_replay_saved(template_name: str, replay_file: str) -> str:
        """Return a message indicating replay data was saved to disk."""
        return f"Saved replay data for '{template_name}' to {replay_file}"

    @staticmethod
    def format_cache_cleanup(repo_dir: str) -> str:
        """Return a debug message about cache cleanup."""
        return f"Cleaning up cached repository at {repo_dir}"

    # -- 4. Exception / error messages ------------------------------------

    @staticmethod
    def format_exception(exc: CookiecutterException) -> str:
        """Return the string representation of a standard exception."""
        return str(exc)

    @staticmethod
    def format_undefined_variable_error(
        exc: UndefinedVariableInTemplate,
    ) -> str:
        """Return a detailed error with context for an undefined variable."""
        lines = [
            str(exc.message),
            f"Error message: {exc.error.message}",
        ]
        context_str = _safe_json(exc.context, indent=4, sort_keys=True)
        lines.append(f"Context: {context_str}")
        return "\n".join(lines)

    @staticmethod
    def format_template_list_error(cookiecutter_folder: str) -> str:
        """Return the error when the templates folder is missing."""
        return (
            f"Error: Cannot list installed templates. "
            f"Folder does not exist: {cookiecutter_folder}"
        )

    # -- 5. Verbose / debug details ---------------------------------------

    @staticmethod
    def format_verbose_context(context: dict[str, Any]) -> str:
        """Return the fully resolved context for --verbose output."""
        return f"Resolved context: {_safe_json(context, indent=2, sort_keys=True)}"

    @staticmethod
    def format_verbose_replay_context(
        context_from_replayfile: dict[str, Any],
    ) -> str:
        """Return replay-loaded context for --verbose output."""
        return f"Replay context: {_safe_json(context_from_replayfile, indent=2)}"

    @staticmethod
    def format_verbose_prompting_context(
        context_for_prompting: dict[str, Any],
    ) -> str:
        """Return the prompting context for --verbose output."""
        return f"Prompting context: {_safe_json(context_for_prompting, indent=2)}"

    @staticmethod
    def format_verbose_repo_dir(repo_dir: str) -> str:
        """Return the resolved repository directory for --verbose."""
        return f"repo_dir is {repo_dir}"
