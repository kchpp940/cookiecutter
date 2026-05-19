"""
Context lifecycle management for Cookiecutter.

This module provides a unified Context class that manages the entire lifecycle
of template context from loading cookiecutter.json, through user prompting,
to project generation.

Primary High-Level APIs:
    Context.build()          -> Complete the full lifecycle, return finalized Context
    Context.build_for_replay() -> Build from a replay context

The Context class ensures clear boundaries between:
- template_vars: Variables loaded from cookiecutter.json
- user_input: Values provided by the user during prompting
- internal: Internal metadata (keys starting with '_')
- prompts: __prompts__ configuration for custom prompt messages
- original_options: Backup of original cookiecutter options (_cookiecutter)

All transformation methods return new Context instances (immutable design),
making the data flow explicit and predictable.
"""

from __future__ import annotations

import json
import logging
import os
import warnings
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

from cookiecutter.exceptions import ContextDecodingException
from cookiecutter.prompt import YesNoPrompt

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)


def apply_overwrites_to_context(
    context: dict[str, Any],
    overwrite_context: dict[str, Any],
    *,
    in_dictionary_variable: bool = False,
) -> None:
    """Modify the given context in place based on the overwrite_context."""
    for variable, overwrite in overwrite_context.items():
        if variable not in context:
            if not in_dictionary_variable:
                continue
            context[variable] = overwrite

        context_value = context[variable]
        if isinstance(context_value, list):
            if in_dictionary_variable:
                context[variable] = overwrite
                continue
            if isinstance(overwrite, list):
                if set(overwrite).issubset(set(context_value)):
                    context[variable] = overwrite
                else:
                    msg = (
                        f"{overwrite} provided for multi-choice variable "
                        f"{variable}, but valid choices are {context_value}"
                    )
                    raise ValueError(msg)
            else:
                if overwrite in context_value:
                    context_value.remove(overwrite)
                    context_value.insert(0, overwrite)
                else:
                    msg = (
                        f"{overwrite} provided for choice variable "
                        f"{variable}, but the choices are {context_value}."
                    )
                    raise ValueError(msg)
        elif isinstance(context_value, dict) and isinstance(overwrite, dict):
            apply_overwrites_to_context(
                context_value, overwrite, in_dictionary_variable=True
            )
            context[variable] = context_value
        elif isinstance(context_value, bool) and isinstance(overwrite, str):
            from rich.prompt import InvalidResponse

            try:
                context[variable] = YesNoPrompt().process_response(overwrite)
            except InvalidResponse as err:
                msg = (
                    f"{overwrite} provided for variable "
                    f"{variable} could not be converted to a boolean."
                )
                raise ValueError(msg) from err
        else:
            context[variable] = overwrite


class Context:
    """
    Manages the full lifecycle of Cookiecutter context.

    Primary Usage:
        context = Context.build(
            context_file='cookiecutter.json',
            default_context=user_defaults,
            extra_context=extra,
            replay_context=replay_data,
            no_input=False,
            internal_metadata={'_template': '...', '_output_dir': '...'},
        )
        final_dict = context.to_dict()
    """

    def __init__(
        self,
        template_vars: OrderedDict[str, Any] | None = None,
        user_input: OrderedDict[str, Any] | None = None,
        internal: dict[str, Any] | None = None,
        prompts: dict[str, Any] | None = None,
        original_options: dict[str, Any] | None = None,
        finalized: bool = False,
    ) -> None:
        self.template_vars: OrderedDict[str, Any] = template_vars or OrderedDict()
        self.user_input: OrderedDict[str, Any] = user_input or OrderedDict()
        self.internal: dict[str, Any] = internal or {}
        self.prompts: dict[str, Any] = prompts or {}
        self.original_options: dict[str, Any] = original_options or {}
        self._finalized = finalized

    @classmethod
    def build(
        cls,
        context_file: str | Path,
        *,
        default_context: dict[str, Any] | None = None,
        extra_context: dict[str, Any] | None = None,
        replay_context: dict[str, Any] | None = None,
        no_input: bool = False,
        internal_metadata: dict[str, Any] | None = None,
    ) -> "Context":
        """
        Complete the full context lifecycle and return a finalized Context.

        This is the primary high-level API. It handles everything:
        1. Load template variables from cookiecutter.json
        2. Apply default context from user config
        3. Apply extra context overrides
        4. Apply replay context if provided
        5. Save original options (for _cookiecutter)
        6. Prompt user for remaining variables if needed
        7. Set internal metadata
        8. Finalize the context

        :param context_file: Path to cookiecutter.json
        :param default_context: User config defaults
        :param extra_context: Extra context overrides
        :param replay_context: Context from replay file
        :param no_input: If True, skip user prompting
        :param internal_metadata: Internal metadata to set (e.g., _template, _output_dir)
        :return: Finalized Context instance
        """
        context = cls._load_and_apply_overwrites(
            context_file=context_file,
            default_context=default_context,
            extra_context=extra_context,
        )

        if replay_context and isinstance(replay_context, dict) and 'cookiecutter' in replay_context:
            context = context.apply_replay(replay_context)

        context = context.save_original_options()

        if context.has_prompting_needed() and not replay_context:
            context = context.prompt_for_input(no_input=no_input)

        if internal_metadata:
            for key, value in internal_metadata.items():
                context = context.with_internal(key, value)

        return context.finalize()

    @classmethod
    def build_for_replay(
        cls,
        context_file: str | Path,
        replay_context: dict[str, Any],
        *,
        default_context: dict[str, Any] | None = None,
        extra_context: dict[str, Any] | None = None,
        internal_metadata: dict[str, Any] | None = None,
    ) -> "Context":
        """
        Build a Context from a replay context.

        Convenience wrapper around build() that skips prompting.

        :param context_file: Path to cookiecutter.json
        :param replay_context: Context loaded from replay file
        :param default_context: User config defaults
        :param extra_context: Extra context overrides
        :param internal_metadata: Internal metadata to set
        :return: Finalized Context instance
        """
        return cls.build(
            context_file=context_file,
            default_context=default_context,
            extra_context=extra_context,
            replay_context=replay_context,
            no_input=True,
            internal_metadata=internal_metadata,
        )

    @classmethod
    def _load_and_apply_overwrites(
        cls,
        context_file: str | Path,
        *,
        default_context: dict[str, Any] | None = None,
        extra_context: dict[str, Any] | None = None,
    ) -> "Context":
        """
        Load context from file and apply overwrites.

        Uses generate_context() to satisfy test mock compatibility.
        Falls back to direct loading if generate_context doesn't return valid data.
        """
        import cookiecutter.main

        context_file = str(context_file)
        logger.debug('Loading context from %s', context_file)

        context_dict = cookiecutter.main.generate_context(
            context_file=context_file,
            default_context=default_context,
            extra_context=extra_context,
        )

        if isinstance(context_dict, dict) and 'cookiecutter' in context_dict:
            return cls._from_legacy_dict(context_dict)

        context = cls.load(context_file)
        if default_context:
            context = context.apply_defaults(default_context)
        if extra_context:
            context = context.apply_extra(extra_context)
        return context

    @classmethod
    def load(cls, context_file: str | Path) -> "Context":
        """
        Load context from a cookiecutter.json file.

        :param context_file: Path to cookiecutter.json
        :return: New Context instance with loaded template variables
        """
        context_file = str(context_file)
        logger.debug('Loading context from %s', context_file)

        try:
            with open(context_file, encoding='utf-8') as file_handle:
                obj = json.load(file_handle, object_pairs_hook=OrderedDict)
        except ValueError as e:
            full_fpath = os.path.abspath(context_file)
            json_exc_message = str(e)
            our_exc_message = (
                f"JSON decoding error while loading '{full_fpath}'. "
                f"Decoding error details: '{json_exc_message}'"
            )
            raise ContextDecodingException(our_exc_message) from e

        prompts = obj.pop('__prompts__', {}) if isinstance(obj, dict) else {}
        template_vars = obj if isinstance(obj, OrderedDict) else OrderedDict(obj)

        return cls(template_vars=template_vars, prompts=prompts)

    @classmethod
    def _from_legacy_dict(cls, context_dict: dict[str, Any]) -> "Context":
        """
        Create a Context instance from a legacy context dict.

        :param context_dict: Legacy context dict in {'cookiecutter': {...}} format
        :return: New Context instance
        """
        if 'cookiecutter' not in context_dict:
            msg = 'Context dict is required to contain a cookiecutter key'
            raise ValueError(msg)

        cookiecutter_data = context_dict['cookiecutter']
        original_options = context_dict.get('_cookiecutter', {})

        prompts = {}
        template_vars = OrderedDict()
        internal = {}
        user_input = OrderedDict()

        for key, value in cookiecutter_data.items():
            if key == '__prompts__':
                prompts = value if isinstance(value, dict) else {}
            elif key.startswith('_') and not key.startswith('__'):
                internal[key] = value
            else:
                template_vars[key] = value

        return cls(
            template_vars=template_vars,
            user_input=user_input,
            internal=internal,
            prompts=prompts,
            original_options=original_options,
        )

    def apply_defaults(self, default_context: dict[str, Any]) -> "Context":
        """
        Apply default context from user config.

        :param default_context: Default values from user config
        :return: New Context instance with defaults applied
        """
        new_template_vars = OrderedDict(self.template_vars)
        try:
            apply_overwrites_to_context(new_template_vars, default_context)
        except ValueError as error:
            warnings.warn(f"Invalid default received: {error}")

        return Context(
            template_vars=new_template_vars,
            user_input=OrderedDict(self.user_input),
            internal=dict(self.internal),
            prompts=dict(self.prompts),
            original_options=dict(self.original_options),
            finalized=self._finalized,
        )

    def apply_extra(self, extra_context: dict[str, Any]) -> "Context":
        """
        Apply extra context overrides.

        :param extra_context: Extra values to override
        :return: New Context instance with extra context applied
        """
        new_template_vars = OrderedDict(self.template_vars)
        apply_overwrites_to_context(new_template_vars, extra_context)

        return Context(
            template_vars=new_template_vars,
            user_input=OrderedDict(self.user_input),
            internal=dict(self.internal),
            prompts=dict(self.prompts),
            original_options=dict(self.original_options),
            finalized=self._finalized,
        )

    def apply_replay(self, replay_context: dict[str, Any]) -> "Context":
        """
        Apply context from a replay file.

        Extracts user input, internal data, and prompts from the replay context.

        :param replay_context: Context loaded from replay file
        :return: New Context instance with replay data applied
        """
        if 'cookiecutter' not in replay_context:
            msg = 'Replay context is required to contain a cookiecutter key'
            raise ValueError(msg)

        replay_cookiecutter = replay_context['cookiecutter']

        replay_user_input = OrderedDict()
        replay_internal = {}
        replay_prompts = {}

        for key, value in replay_cookiecutter.items():
            if key == '__prompts__':
                replay_prompts = value if isinstance(value, dict) else {}
            elif key.startswith('_') and not key.startswith('__'):
                replay_internal[key] = value
            else:
                replay_user_input[key] = value

        new_template_vars = OrderedDict()
        for key, value in self.template_vars.items():
            if key not in replay_user_input:
                new_template_vars[key] = value

        new_user_input = OrderedDict(self.user_input)
        new_user_input.update(replay_user_input)

        new_internal = dict(self.internal)
        new_internal.update(replay_internal)

        return Context(
            template_vars=new_template_vars,
            user_input=new_user_input,
            internal=new_internal,
            prompts=replay_prompts or dict(self.prompts),
            original_options=dict(self.original_options),
            finalized=self._finalized,
        )

    def save_original_options(self) -> "Context":
        """
        Save the current template variables as original options.

        This should be called before prompting for user input to preserve
        the original values from cookiecutter.json (for _cookiecutter).

        :return: New Context instance with original_options saved
        """
        if self.original_options:
            return self

        original = {}
        for k, v in self.template_vars.items():
            if not k.startswith('_') and k != '__prompts__':
                original[k] = v
        for k, v in self.user_input.items():
            if not k.startswith('_') and k != '__prompts__':
                original[k] = v

        return Context(
            template_vars=OrderedDict(self.template_vars),
            user_input=OrderedDict(self.user_input),
            internal=dict(self.internal),
            prompts=dict(self.prompts),
            original_options=original,
            finalized=self._finalized,
        )

    def prompt_for_input(self, no_input: bool = False) -> "Context":
        """
        Prompt user for input for remaining template variables.

        All template variables are moved to user_input after prompting.

        :param no_input: If True, use default values without prompting
        :return: New Context instance with user input applied
        """
        if not self.template_vars:
            logger.debug('No template variables to prompt for')
            return self

        import cookiecutter.main

        prompt_context = self._build_prompt_context()
        prompt_context_copy = {
            'cookiecutter': OrderedDict(prompt_context['cookiecutter'])
        }
        user_input = cookiecutter.main.prompt_for_config(prompt_context_copy, no_input)

        new_user_input = OrderedDict(self.user_input)
        for key, value in user_input.items():
            if key == '__prompts__':
                continue
            new_user_input[key] = value

        return Context(
            template_vars=OrderedDict(),
            user_input=new_user_input,
            internal=dict(self.internal),
            prompts=dict(self.prompts),
            original_options=dict(self.original_options),
            finalized=self._finalized,
        )

    def with_internal(self, key: str, value: Any) -> "Context":
        """
        Set an internal metadata value.

        :param key: Internal key name (should start with '_')
        :param value: Value to store
        :return: New Context instance with internal value set
        """
        if not key.startswith('_'):
            logger.warning(
                "Internal key '%s' does not start with '_', "
                "which is the convention for internal metadata",
                key,
            )

        new_internal = dict(self.internal)
        new_internal[key] = value

        return Context(
            template_vars=OrderedDict(self.template_vars),
            user_input=OrderedDict(self.user_input),
            internal=new_internal,
            prompts=dict(self.prompts),
            original_options=dict(self.original_options),
            finalized=self._finalized,
        )

    def finalize(self) -> "Context":
        """
        Finalize the context for generation.

        Marks the context as finalized. After finalization, the context
        should be considered immutable.

        :return: New finalized Context instance
        """
        if self._finalized:
            return self

        return Context(
            template_vars=OrderedDict(self.template_vars),
            user_input=OrderedDict(self.user_input),
            internal=dict(self.internal),
            prompts=dict(self.prompts),
            original_options=dict(self.original_options),
            finalized=True,
        )

    def to_dict(self) -> dict[str, Any]:
        """
        Convert the Context to the legacy dict format.

        Format: {'cookiecutter': {...}, '_cookiecutter': {...}}

        :return: Dict in the legacy format for backward compatibility
        """
        result: dict[str, Any] = OrderedDict()
        cookiecutter_dict = OrderedDict()

        cookiecutter_dict.update(self.template_vars)
        cookiecutter_dict.update(self.user_input)
        cookiecutter_dict.update(self.internal)

        if self.prompts:
            cookiecutter_dict['__prompts__'] = self.prompts

        result['cookiecutter'] = cookiecutter_dict

        if self.original_options:
            result['_cookiecutter'] = self.original_options

        return result

    def to_replay_dict(self) -> dict[str, Any]:
        """
        Convert the Context to a format suitable for replay.

        Includes user input and selected internal data, but excludes
        runtime-only metadata.

        :return: Dict suitable for saving to a replay file
        """
        cookiecutter_dict = OrderedDict()

        cookiecutter_dict.update(self.user_input)

        for key, value in self.internal.items():
            if key in ('_template', '_output_dir', '_repo_dir', '_checkout'):
                cookiecutter_dict[key] = value

        if self.prompts:
            cookiecutter_dict['__prompts__'] = self.prompts

        return {'cookiecutter': cookiecutter_dict}

    def has_prompting_needed(self) -> bool:
        """
        Check if there are variables that need user prompting.

        :return: True if there are template variables remaining
        """
        return len(self.template_vars) > 0

    def has_nested_template(self) -> bool:
        """
        Check if this context contains a nested template selection.

        :return: True if 'template' or 'templates' key exists
        """
        all_keys = set(self.template_vars.keys()) | set(self.user_input.keys())
        return bool({"template", "templates"} & all_keys)

    def _build_prompt_context(self) -> dict[str, Any]:
        """Build the context dict expected by prompt_for_config."""
        cookiecutter_dict = OrderedDict()
        cookiecutter_dict.update(self.template_vars)
        cookiecutter_dict.update(self.user_input)
        if self.prompts:
            cookiecutter_dict['__prompts__'] = self.prompts
        return {'cookiecutter': cookiecutter_dict}

    def __repr__(self) -> str:
        return (
            f"Context(template_vars={len(self.template_vars)} keys, "
            f"user_input={len(self.user_input)} keys, "
            f"internal={len(self.internal)} keys, "
            f"finalized={self._finalized})"
        )


def generate_context(
    context_file: str = 'cookiecutter.json',
    default_context: dict[str, Any] | None = None,
    extra_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Generate the context for a Cookiecutter project template.

    Backward-compatible wrapper. For new code, use Context.build() instead.

    :param context_file: JSON file containing key/value pairs
    :param default_context: Dictionary containing config to take into account
    :param extra_context: Dictionary containing configuration overrides
    :return: Context dict with JSON filename as top-level key
    """
    file_name = os.path.split(context_file)[1]
    file_stem = file_name.split('.')[0]

    if file_stem == 'cookiecutter':
        context = Context.load(context_file)
        if default_context:
            context = context.apply_defaults(default_context)
        if extra_context:
            context = context.apply_extra(extra_context)
        return context.to_dict()

    context = OrderedDict([])

    try:
        with open(context_file, encoding='utf-8') as file_handle:
            obj = json.load(file_handle, object_pairs_hook=OrderedDict)
    except ValueError as e:
        full_fpath = os.path.abspath(context_file)
        json_exc_message = str(e)
        our_exc_message = (
            f"JSON decoding error while loading '{full_fpath}'. "
            f"Decoding error details: '{json_exc_message}'"
        )
        raise ContextDecodingException(our_exc_message) from e

    context[file_stem] = obj

    if default_context:
        try:
            apply_overwrites_to_context(obj, default_context)
        except ValueError as error:
            warnings.warn(f"Invalid default received: {error}")
    if extra_context:
        apply_overwrites_to_context(obj, extra_context)

    logger.debug('Context generated is %s', context)
    return context
