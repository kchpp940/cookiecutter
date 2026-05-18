"""Unified context management for Cookiecutter.

This module provides a centralized ContextResolver that manages all context
operations including:
- Loading context from cookiecutter.json
- Merging default_context from user config
- Merging extra_context from command line
- Processing prompt results
- Saving/loading replay context

All components (main.py, generate.py, replay.py) should only interact with
context through this resolver to ensure type consistency.
"""

from __future__ import annotations

import json
import logging
import os
from collections import OrderedDict
from pathlib import Path
from typing import Any

from rich.prompt import InvalidResponse

from cookiecutter.exceptions import ContextDecodingException
from cookiecutter.prompt import YesNoPrompt

logger = logging.getLogger(__name__)


def coerce_value(
    context_value: Any,
    overwrite_value: Any,
) -> Any:
    """Coerce overwrite value to match the type of context value.

    :param context_value: Original value from template context.
    :param overwrite_value: Value to coerce.
    :return: Coerced value with type matching context_value.
    """
    if isinstance(context_value, bool):
        if isinstance(overwrite_value, str):
            try:
                return YesNoPrompt().process_response(overwrite_value)
            except InvalidResponse as err:
                msg = (
                    f"{overwrite_value} could not be converted to a boolean."
                )
                raise ValueError(msg) from err
        else:
            return bool(overwrite_value)
    elif isinstance(overwrite_value, bool) and isinstance(context_value, str):
        return str(overwrite_value).lower()
    elif isinstance(context_value, int) and isinstance(overwrite_value, str):
        try:
            return int(overwrite_value)
        except ValueError:
            return overwrite_value
    elif isinstance(context_value, float) and isinstance(overwrite_value, str):
        try:
            return float(overwrite_value)
        except ValueError:
            return overwrite_value
    return overwrite_value


def validate_choice(
    variable_name: str,
    choices: list[Any],
    value: Any,
) -> None:
    """Validate that a value is a valid choice.

    :param variable_name: Name of the variable (for error messages).
    :param choices: List of valid choices.
    :param value: Value to validate.
    :raises ValueError: If value is not in choices.
    """
    if value not in choices:
        msg = (
            f"{value} provided for choice variable "
            f"{variable_name}, but the choices are {choices}."
        )
        raise ValueError(msg)


def validate_multichoice(
    variable_name: str,
    choices: list[Any],
    values: list[Any],
) -> None:
    """Validate that all values are valid choices.

    :param variable_name: Name of the variable (for error messages).
    :param choices: List of valid choices.
    :param values: List of values to validate.
    :raises ValueError: If any value is not in choices.
    """
    if not set(values).issubset(set(choices)):
        msg = (
            f"{values} provided for multi-choice variable "
            f"{variable_name}, but valid choices are {choices}"
        )
        raise ValueError(msg)


def deep_merge_dicts(
    base: dict[str, Any],
    overwrite: dict[str, Any],
) -> None:
    """Deep merge overwrite dict into base dict in place.

    :param base: Base dictionary to merge into (modified in place).
    :param overwrite: Dictionary with values to merge.
    """
    for key, value in overwrite.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            deep_merge_dicts(base[key], value)
        else:
            base[key] = value


class ContextResolver:
    """Centralized context manager for Cookiecutter.

    This class is the single source of truth for context data. All context
    modifications (default_context, extra_context, prompt results) must go
    through this resolver to ensure type consistency.

    The resolver maintains two versions of context:
    1. raw_context: The original context from cookiecutter.json (immutable)
    2. resolved_context: The normalized context after all merges (mutable)

    Usage:
        resolver = ContextResolver.from_file(context_file)
        resolver.merge_default_context(default_context)
        resolver.merge_extra_context(extra_context)
        resolver.apply_prompt_results(prompt_results)
        context = resolver.get_context_for_generation()
        resolver.save_replay(replay_dir, template_name)
    """

    def __init__(
        self,
        raw_context: dict[str, Any],
        context_key: str = 'cookiecutter',
    ) -> None:
        """Initialize the context resolver.

        :param raw_context: The original context from cookiecutter.json.
        :param context_key: The top-level key for cookiecutter context.
        """
        self._context_key = context_key
        self._raw_context = raw_context
        self._resolved_context = self._deep_copy(raw_context)
        self._prompted_keys: set[str] = set()

    @classmethod
    def from_file(
        cls,
        context_file: str | Path,
        context_key: str | None = None,
    ) -> 'ContextResolver':
        """Create a ContextResolver from a cookiecutter.json file.

        :param context_file: Path to cookiecutter.json file.
        :param context_key: The top-level key for context. If None, uses filename stem.
        :return: A new ContextResolver instance.
        :raises ContextDecodingException: If JSON file cannot be parsed.
        """
        try:
            with open(context_file, encoding='utf-8') as f:
                obj = json.load(f, object_pairs_hook=OrderedDict)
        except ValueError as e:
            full_fpath = str(Path(context_file).resolve())
            json_exc_message = str(e)
            our_exc_message = (
                f"JSON decoding error while loading '{full_fpath}'. "
                f"Decoding error details: '{json_exc_message}'"
            )
            raise ContextDecodingException(our_exc_message) from e

        if context_key is None:
            file_name = os.path.basename(str(context_file))
            context_key = os.path.splitext(file_name)[0]

        context = OrderedDict([(context_key, obj)])
        return cls(context, context_key)

    @classmethod
    def from_replay_file(
        cls,
        replay_file: str | Path,
        context_key: str = 'cookiecutter',
    ) -> 'ContextResolver':
        """Create a ContextResolver from a replay JSON file.

        :param replay_file: Path to replay JSON file.
        :param context_key: The top-level key for cookiecutter context.
        :return: A new ContextResolver instance.
        """
        with open(replay_file, encoding='utf-8') as f:
            context = json.load(f, object_pairs_hook=OrderedDict)
        return cls(context, context_key)

    @staticmethod
    def _deep_copy(data: Any) -> Any:
        """Create a deep copy of the data."""
        if isinstance(data, dict):
            return OrderedDict((k, ContextResolver._deep_copy(v)) for k, v in data.items())
        elif isinstance(data, list):
            return [ContextResolver._deep_copy(item) for item in data]
        else:
            return data

    def _get_cookiecutter_dict(self) -> dict[str, Any]:
        """Get the cookiecutter context dict."""
        return self._resolved_context.setdefault(self._context_key, OrderedDict())

    def merge_default_context(
        self,
        default_context: dict[str, Any] | None,
    ) -> None:
        """Merge default context from user config.

        :param default_context: Default context from user config.
        """
        if not default_context:
            return

        self._merge_overwrites(
            self._get_cookiecutter_dict(),
            default_context,
            source='default_context',
        )

    def merge_extra_context(
        self,
        extra_context: dict[str, Any] | None,
    ) -> None:
        """Merge extra context from command line.

        :param extra_context: Extra context from command line.
        """
        if not extra_context:
            return

        self._merge_overwrites(
            self._get_cookiecutter_dict(),
            extra_context,
            source='extra_context',
        )

    def _merge_overwrites(
        self,
        context: dict[str, Any],
        overwrite_context: dict[str, Any],
        *,
        source: str,
        in_dictionary_variable: bool = False,
    ) -> None:
        """Merge overwrite values into context with type normalization.

        :param context: Context dictionary to merge into.
        :param overwrite_context: Values to merge.
        :param source: Source of the overwrite (for logging).
        :param in_dictionary_variable: Whether we're in a nested dict.
        """
        for variable, overwrite in overwrite_context.items():
            if variable not in context:
                if not in_dictionary_variable:
                    continue
                context[variable] = overwrite
                continue

            context_value = context[variable]

            if isinstance(context_value, list):
                if in_dictionary_variable:
                    context[variable] = overwrite
                    continue

                if isinstance(overwrite, list):
                    validate_multichoice(variable, context_value, overwrite)
                    context[variable] = overwrite
                else:
                    validate_choice(variable, context_value, overwrite)
                    context_value.remove(overwrite)
                    context_value.insert(0, overwrite)
            elif isinstance(context_value, dict) and isinstance(overwrite, dict):
                deep_merge_dicts(context_value, overwrite)
                context[variable] = context_value
            else:
                context[variable] = coerce_value(context_value, overwrite)

            logger.debug(
                'Context variable %s updated from %s: %s -> %s',
                variable,
                source,
                context_value,
                context[variable],
            )

    def apply_prompt_results(
        self,
        prompt_results: dict[str, Any],
    ) -> None:
        """Apply results from user prompts.

        For choice variables (list values):
        - If prompt returns a list, it must be a valid subset of choices
        - If prompt returns a single value, it is moved to the front of the
          choice list to indicate it as the default, but the full list is
          preserved

        :param prompt_results: Results from prompt_for_config.
        """
        for key, value in prompt_results.items():
            cookiecutter_dict = self._get_cookiecutter_dict()
            if key in cookiecutter_dict:
                original_value = cookiecutter_dict[key]
                if isinstance(original_value, list):
                    if isinstance(value, list):
                        validate_multichoice(key, original_value, value)
                        cookiecutter_dict[key] = value
                    else:
                        value = coerce_value(original_value[0], value)
                        validate_choice(key, original_value, value)
                        original_value.remove(value)
                        original_value.insert(0, value)
                else:
                    value = coerce_value(original_value, value)
                    cookiecutter_dict[key] = value
            else:
                cookiecutter_dict[key] = value
            self._prompted_keys.add(key)

    def get_context_for_prompting(self) -> dict[str, Any]:
        """Get context that still needs prompting.

        Uses the original raw context as the source of variable definitions,
        with values from the current resolved context as defaults. Filters
        out variables that have already been prompted.

        :return: Context dict with only variables that need prompting.
        """
        raw_cookiecutter = self._raw_context.get(self._context_key, {})
        resolved_cookiecutter = self._get_cookiecutter_dict()
        items_for_prompting = {}
        for k, v in raw_cookiecutter.items():
            if k not in self._prompted_keys and not k.startswith('_'):
                items_for_prompting[k] = resolved_cookiecutter.get(k, v)
        return {self._context_key: items_for_prompting}

    def get_original_context(self) -> dict[str, Any]:
        """Get the original raw context from the template.

        This contains the original values from cookiecutter.json before any
        overwrites are applied. Used for `_cookiecutter` to preserve the
        original template options.

        :return: A copy of the original raw context.
        """
        return self._deep_copy(self._raw_context)

    def get_resolved_context(self) -> dict[str, Any]:
        """Get the final normalized context for file generation.

        This contains all merged values after applying default_context,
        extra_context, and prompt results.

        :return: The full resolved context dictionary.
        """
        return self._deep_copy(self._resolved_context)

    def get_replay_context(self) -> dict[str, Any]:
        """Get the context to save for replay.

        This is the same as the resolved context, containing all final
        values that should be used for replay.

        :return: The context dictionary for replay.
        """
        return self.get_resolved_context()

    def save_replay(
        self,
        replay_dir: str | Path,
        template_name: str,
    ) -> str:
        """Save the current resolved context to a replay file.

        :param replay_dir: Directory to save the replay file.
        :param template_name: Name of the template (used for filename).
        :return: Path to the saved replay file.
        """
        from cookiecutter.utils import make_sure_path_exists

        make_sure_path_exists(replay_dir)

        suffix = '.json' if not template_name.endswith('.json') else ''
        replay_file = Path(replay_dir) / f'{template_name}{suffix}'

        with open(replay_file, 'w', encoding='utf-8') as f:
            json.dump(self._resolved_context, f, indent=2)

        logger.debug('Replay saved to %s', replay_file)
        return str(replay_file)

    def load_replay_context(
        self,
        replay_context: dict[str, Any],
    ) -> None:
        """Load context from a replay file.

        This replaces the current resolved context with the one from the
        replay file, but preserves the original raw context.

        :param replay_context: Context loaded from a replay file.
        """
        if self._context_key not in replay_context:
            msg = f'Replay context is required to contain a {self._context_key} key'
            raise ValueError(msg)

        self._resolved_context = self._deep_copy(replay_context)
        self._prompted_keys = set(self._get_cookiecutter_dict().keys())
        logger.debug('Replay context loaded')

    def add_metadata(
        self,
        key: str,
        value: Any,
        private: bool = True,
    ) -> None:
        """Add metadata to the context.

        :param key: Metadata key.
        :param value: Metadata value.
        :param private: If True, prefix key with '_'.
        """
        if private and not key.startswith('_'):
            key = f'_{key}'
        self._get_cookiecutter_dict()[key] = value
