"""Domain classes — the new canonical implementations.

Each domain class holds the authoritative logic for its functional area.
Deprecated module-level functions forward to these classes via
``legacy_wrappers.forward_to`` or ``legacy_wrappers.emit_deprecation``.
"""

from __future__ import annotations

import json
import os
import re
import warnings
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from jinja2 import Environment


# ---------------------------------------------------------------------------
# Replay domain
# ---------------------------------------------------------------------------


class ReplayStore:
    """Canonical replay storage implementation.

    Replaces module-level functions in ``cookiecutter.replay``.

    Usage::

        ReplayStore.dump(replay_dir, "my_template", context)
        context = ReplayStore.load(replay_dir, "my_template")
        path = ReplayStore.get_file_name(replay_dir, "my_template")
    """

    @staticmethod
    def get_file_name(replay_dir: Path | str, template_name: str) -> str:
        """Get the name of the replay file for a given template."""
        suffix = '.json' if not template_name.endswith('.json') else ''
        file_name = f'{template_name}{suffix}'
        return os.path.join(replay_dir, file_name)

    @staticmethod
    def dump(replay_dir: Path | str, template_name: str, context: dict[str, Any]) -> None:
        """Write context data to a replay file."""
        from cookiecutter.utils import make_sure_path_exists

        make_sure_path_exists(replay_dir)

        if 'cookiecutter' not in context:
            msg = 'Context is required to contain a cookiecutter key'
            raise ValueError(msg)

        replay_file = ReplayStore.get_file_name(replay_dir, template_name)
        with open(replay_file, 'w', encoding='utf-8') as outfile:
            json.dump(context, outfile, indent=2)

    @staticmethod
    def load(replay_dir: Path | str, template_name: str) -> dict[str, Any]:
        """Read context data from a replay file."""
        replay_file = ReplayStore.get_file_name(replay_dir, template_name)
        with open(replay_file, 'r', encoding='utf-8') as infile:
            context: dict[str, Any] = json.load(infile)

        if 'cookiecutter' not in context:
            msg = 'Context is required to contain a cookiecutter key'
            raise ValueError(msg)

        return context


# ---------------------------------------------------------------------------
# Cache domain
# ---------------------------------------------------------------------------


class CacheManager:
    """Canonical cache management implementation.

    Replaces ad-hoc cache prompting and zip caching logic scattered across
    ``cookiecutter.prompt``, ``cookiecutter.zipfile``, and
    ``cookiecutter.vcs``.

    Usage::

        CacheManager.prompt_and_delete(cached_path, no_input=False)
    """

    @staticmethod
    def prompt_and_delete(path: Path | str, no_input: bool = False) -> bool:
        """Ask if it's okay to delete a previously-cached file/directory.

        :param path: Previously downloaded zipfile or cloned repo.
        :param no_input: Suppress prompt and just delete.
        :return: True if the content was deleted.
        """
        from cookiecutter.prompt import read_user_yes_no
        from cookiecutter.utils import rmtree

        if no_input:
            ok_to_delete = True
        else:
            question = (
                f"You've downloaded {path} before. "
                f"Is it okay to delete and re-download it?"
            )
            ok_to_delete = read_user_yes_no(question, 'yes')

        if ok_to_delete:
            if os.path.isdir(path):
                rmtree(path)
            else:
                os.remove(path)
            return True

        ok_to_reuse = read_user_yes_no(
            "Do you want to re-use the existing version?", 'yes'
        )
        if ok_to_reuse:
            return False

        import sys
        sys.exit()


# ---------------------------------------------------------------------------
# Hook domain
# ---------------------------------------------------------------------------


class HookRunner:
    """Canonical hook execution implementation.

    Centralizes hook discovery and execution.  The old
    ``generate._run_hook_from_repo_dir`` forwards to
    ``HookRunner.run_from_repo_dir`` which delegates to
    ``hooks.run_hook_from_repo_dir``.

    Usage::

        HookRunner.run_from_repo_dir(
            repo_dir, 'pre_gen_project', project_dir, context, False
        )
    """

    @staticmethod
    def run_from_repo_dir(
        repo_dir: Path | str,
        hook_name: str,
        project_dir: Path | str,
        context: dict[str, Any],
        delete_project_on_failure: bool,
    ) -> None:
        """Run a hook from the repo directory.

        Delegates to ``cookiecutter.hooks.run_hook_from_repo_dir``.
        """
        from cookiecutter.hooks import run_hook_from_repo_dir as _impl

        _impl(repo_dir, hook_name, project_dir, context, delete_project_on_failure)


# ---------------------------------------------------------------------------
# Context domain
# ---------------------------------------------------------------------------


class ContextBuilder:
    """Canonical context and nested template selection implementation.

    Centralizes the logic for choosing a nested template, supporting both
    the new-style ``templates`` key and the old-style ``template`` key
    (with a deprecation warning).

    Usage::

        ContextBuilder.choose_nested_template(context, repo_dir, no_input)
    """

    @staticmethod
    def choose_nested_template(
        context: dict[str, Any],
        repo_dir: Path | str,
        no_input: bool = False,
    ) -> str:
        """Select a nested template from cookiecutter context.

        Supports two styles:

        **New-style** (preferred)::

            "templates": {
                "Option 1": {"path": "./subdir1"},
                "Option 2": {"path": "./subdir2"}
            }

        **Old-style** (deprecated, emits warning)::

            "template": ["(./subdir1) Option 1", "(./subdir2) Option 2"]

        :param context: Cookiecutter context dict.
        :param repo_dir: Repository directory.
        :param no_input: Skip prompts and use defaults.
        :returns: Absolute path to the selected template.
        """
        from cookiecutter.utils import create_env_with_context
        from cookiecutter.deprecation.legacy_wrappers import emit_deprecation

        cookiecutter_dict: OrderedDict[str, Any] = OrderedDict([])
        env = create_env_with_context(context)
        prefix = ""
        prompts = context['cookiecutter'].pop('__prompts__', {})

        key = "templates"
        config = context['cookiecutter'].get(key, {})

        if config:
            val = ContextBuilder._prompt_choice_for_template(key, config, no_input)
            template = config[val]["path"]
        else:
            emit_deprecation(
                deprecated_name="choose_nested_template (old-style 'template' key)",
                module="cookiecutter.prompt",
                removed_in="3.0.0",
                use_instead=(
                    "cookiecutter.prompt.choose_nested_template "
                    "with 'templates' key"
                ),
                category="context",
                extra_note=(
                    "The old-style 'template' key with regex path extraction "
                    "is deprecated. Use the new-style 'templates' key with "
                    "structured {title, description, path} objects."
                ),
                stacklevel=3,
            )
            key = "template"
            config = context['cookiecutter'].get(key, [])
            val = ContextBuilder._prompt_choice_for_config(
                cookiecutter_dict, env, key, config, no_input, prompts, prefix
            )
            template = re.search(r'\((.+)\)', val).group(1)

        template_path = Path(template) if template else None
        if not (template_path and not template_path.is_absolute()):
            msg = "Illegal template path"
            raise ValueError(msg)

        repo_dir_resolved = Path(repo_dir).resolve()
        resolved = (repo_dir_resolved / template_path).resolve()
        return f"{resolved}"

    @staticmethod
    def _prompt_choice_for_template(
        key: str, options: dict, no_input: bool
    ) -> str:
        """Prompt user with template options (new-style)."""
        from cookiecutter.prompt import read_user_choice

        opts = list(options.keys())
        prompts = {"templates": ContextBuilder._prompts_from_options(options)}
        return opts[0] if no_input else read_user_choice(key, opts, prompts, "")

    @staticmethod
    def _prompts_from_options(options: dict) -> dict:
        """Generate human-readable labels for template options."""
        prompts = {"__prompt__": "Select a template"}
        for option_key, option_value in options.items():
            title = str(option_value.get("title", option_key))
            description = option_value.get("description", option_key)
            label = title if title == description else f"{title} ({description})"
            prompts[option_key] = label
        return prompts

    @staticmethod
    def _prompt_choice_for_config(
        cookiecutter_dict: dict[str, Any],
        env: Environment,
        key: str,
        options: list,
        no_input: bool,
        prompts: dict | None = None,
        prefix: str = "",
    ) -> Any:
        """Prompt user with config choices (old-style fallback)."""
        from cookiecutter.prompt import prompt_choice_for_config as _impl

        return _impl(
            cookiecutter_dict, env, key, options, no_input, prompts, prefix
        )


# -- Domain singleton instances (convenience) --
# These are the canonical instances that forwarding wrappers delegate to.

replay_store = ReplayStore()
cache_manager = CacheManager()
hook_runner = HookRunner()
context_builder = ContextBuilder()