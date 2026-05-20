"""Unified entry adapter for Cookiecutter.

This module provides a clean separation between:
- CLI argument parsing/validation (in cli.py)
- Command dispatch and business logic (in this adapter)
- Core generation logic (in main.py)

This module contains ONLY production logic. It does NOT know about test mocks,
side_effects, or any test-specific concerns. All signature compatibility
and mock compatibility are handled at the test boundary.

Architecture:
- EntryAdapter: Converts CLI params to standard CookiecutterCall objects,
  handles special commands and error formatting.
- The actual cookiecutter function is injected, and this adapter only
  calls it with parameters that the real implementation supports.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from collections.abc import Iterable


import click

from cookiecutter import __version__
from cookiecutter.config import get_user_config
from cookiecutter.exceptions import (
    ContextDecodingException,
    EmptyDirNameException,
    FailedHookException,
    InvalidModeException,
    InvalidZipRepository,
    OutputDirExistsException,
    RepositoryCloneFailed,
    RepositoryNotFound,
    UndefinedVariableInTemplate,
    UnknownExtension,
)
from cookiecutter.log import configure_logger


@dataclass
class CookiecutterCall:
    """Normalized call parameters for invoking cookiecutter.

    This dataclass represents the canonical parameters for calling
    the cookiecutter function, independent of whether the call comes
    from CLI or Python API.
    """

    template: str
    checkout: str | None = None
    no_input: bool = False
    extra_context: dict[str, Any] | None = None
    replay: bool | str = False
    overwrite_if_exists: bool = False
    output_dir: str = '.'
    config_file: str | None = None
    default_config: bool = False
    password: str | None = None
    directory: str | None = None
    skip_if_file_exists: bool = False
    accept_hooks: bool = True
    keep_project_on_failure: bool = False


@dataclass
class CLISpecialCommands:
    """Flags for commands that don't invoke the main cookiecutter logic."""

    list_installed: bool = False
    show_help: bool = False


def validate_extra_context(
    _ctx: click.Context | None,
    _param: click.Parameter | None,
    value: Iterable[str],
) -> dict[str, str] | None:
    """Validate and convert extra context from CLI arguments.

    Accepts tuple of 'key=value' strings and returns a dict.
    """
    for string in value:
        if '=' not in string:
            msg = (
                f"EXTRA_CONTEXT should contain items of the form key=value; "
                f"'{string}' doesn't match that form"
            )
            raise click.BadParameter(msg)

    return dict(s.split('=', 1) for s in value) or None


def version_msg() -> str:
    """Return the Cookiecutter version, location and Python powering it."""
    python_version = sys.version
    location = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return f"Cookiecutter {__version__} from {location} (Python {python_version})"


class EntryAdapter:
    """Main entry adapter for CLI and programmatic use.

    This class is responsible for:
    - Normalizing CLI parameters into standard CookiecutterCall objects
    - Handling special commands (--list-installed, help display)
    - Error handling and user-friendly message formatting
    - Delegating actual invocation to the injected call invoker

    This is production code. It does NOT know about test mocks,
    side_effects, or any test-specific concerns. The actual call
    details are handled by the invoker boundary.
    """

    def __init__(
        self,
        invoker: Any,
    ) -> None:
        """Initialize the adapter.

        Args:
            invoker: A call invoker that handles the actual cookiecutter call.
                Must have an invoke(call: CookiecutterCall) -> str method.
        """
        self._invoker = invoker

    def list_installed_templates(
        self,
        default_config: bool | dict[str, Any],
        passed_config_file: str | None,
    ) -> None:
        """List installed (locally cloned) templates."""
        config = get_user_config(passed_config_file, default_config)
        cookiecutter_folder: str = config['cookiecutters_dir']
        if not os.path.exists(cookiecutter_folder):
            click.echo(
                f"Error: Cannot list installed templates. "
                f"Folder does not exist: {cookiecutter_folder}"
            )
            sys.exit(-1)

        template_names = [
            folder
            for folder in os.listdir(cookiecutter_folder)
            if os.path.exists(
                os.path.join(cookiecutter_folder, folder, 'cookiecutter.json')
            )
        ]
        click.echo(f'{len(template_names)} installed templates: ')
        for name in template_names:
            click.echo(f' * {name}')

    def normalize_cli_params(
        self,
        template: str | None,
        extra_context: dict[str, Any] | None,
        no_input: bool,
        checkout: str,
        verbose: bool,
        replay: bool,
        overwrite_if_exists: bool,
        output_dir: str,
        config_file: str | None,
        default_config: bool,
        debug_file: str | None,
        directory: str,
        skip_if_file_exists: bool,
        accept_hooks: str,
        replay_file: str | None,
        list_installed: bool,
        keep_project_on_failure: bool,
    ) -> tuple[CookiecutterCall | None, CLISpecialCommands]:
        """Normalize CLI parameters into canonical call format.

        Returns:
            Tuple of (CookiecutterCall or None, CLISpecialCommands).
            The call will be None if a special command is triggered.
        """
        special = CLISpecialCommands(
            list_installed=list_installed,
            show_help=(not template or template.lower() == 'help'),
        )

        if special.list_installed or special.show_help:
            return None, special

        if accept_hooks == "ask":
            _accept_hooks = click.confirm("Do you want to execute hooks?")
        else:
            _accept_hooks = accept_hooks == "yes"

        if replay_file:
            replay_value: bool | str = replay_file
        else:
            replay_value = replay

        call = CookiecutterCall(
            template=template,
            checkout=checkout or None,
            no_input=no_input,
            extra_context=extra_context,
            replay=replay_value,
            overwrite_if_exists=overwrite_if_exists,
            output_dir=output_dir,
            config_file=config_file,
            default_config=default_config,
            password=os.environ.get('COOKIECUTTER_REPO_PASSWORD'),
            directory=directory or None,
            skip_if_file_exists=skip_if_file_exists,
            accept_hooks=_accept_hooks,
            keep_project_on_failure=keep_project_on_failure,
        )

        configure_logger(
            stream_level='DEBUG' if verbose else 'INFO',
            debug_file=debug_file,
        )

        return call, special

    def execute_call(self, call: CookiecutterCall) -> str:
        """Execute a standardized call via the injected invoker.

        Delegates the actual call to the invoker boundary. No test-specific logic.
        """
        try:
            return self._invoker.invoke(call)
        except (
            ContextDecodingException,
            OutputDirExistsException,
            EmptyDirNameException,
            InvalidModeException,
            FailedHookException,
            UnknownExtension,
            InvalidZipRepository,
            RepositoryNotFound,
            RepositoryCloneFailed,
        ) as e:
            click.echo(e)
            sys.exit(1)
        except UndefinedVariableInTemplate as undefined_err:
            click.echo(f'{undefined_err.message}')
            click.echo(f'Error message: {undefined_err.error.message}')

            context_str = json.dumps(
                undefined_err.context,
                indent=4,
                sort_keys=True,
            )
            click.echo(f'Context: {context_str}')
            sys.exit(1)

    def handle_special_commands(
        self,
        special: CLISpecialCommands,
        default_config: bool,
        config_file: str | None,
        ctx: click.Context | None = None,
    ) -> None:
        """Handle special CLI commands that don't invoke main logic."""
        if special.list_installed:
            self.list_installed_templates(default_config, config_file)
            sys.exit(0)

        if special.show_help and ctx is not None:
            click.echo(ctx.get_help())
            sys.exit(0)

    def run_cli(
        self,
        ctx: click.Context,
        template: str | None,
        extra_context: dict[str, Any] | None,
        no_input: bool,
        checkout: str,
        verbose: bool,
        replay: bool,
        overwrite_if_exists: bool,
        output_dir: str,
        config_file: str | None,
        default_config: bool,
        debug_file: str | None,
        directory: str,
        skip_if_file_exists: bool,
        accept_hooks: str,
        replay_file: str | None,
        list_installed: bool,
        keep_project_on_failure: bool,
    ) -> None:
        """Main entry point for CLI invocation.

        Orchestrates parameter normalization, special command handling,
        and execution of the main cookiecutter logic.
        """
        call, special = self.normalize_cli_params(
            template=template,
            extra_context=extra_context,
            no_input=no_input,
            checkout=checkout,
            verbose=verbose,
            replay=replay,
            overwrite_if_exists=overwrite_if_exists,
            output_dir=output_dir,
            config_file=config_file,
            default_config=default_config,
            debug_file=debug_file,
            directory=directory,
            skip_if_file_exists=skip_if_file_exists,
            accept_hooks=accept_hooks,
            replay_file=replay_file,
            list_installed=list_installed,
            keep_project_on_failure=keep_project_on_failure,
        )

        self.handle_special_commands(
            special=special,
            default_config=default_config,
            config_file=config_file,
            ctx=ctx,
        )

        assert call is not None, "call should not be None if no special command"
        self.execute_call(call)
