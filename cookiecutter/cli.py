"""Main `cookiecutter` CLI."""

from __future__ import annotations

import json
import os
import sys
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable
    from typing import Literal

    from click import Context, Parameter


import click

from cookiecutter import __version__
from cookiecutter.config import get_user_config
from cookiecutter.exceptions import (
    AmbiguousCacheReference,
    CacheEntryNotFound,
    CacheRefreshFailed,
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
from cookiecutter.main import cookiecutter


def version_msg() -> str:
    """Return the Cookiecutter version, location and Python powering it."""
    python_version = sys.version
    location = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return f"Cookiecutter {__version__} from {location} (Python {python_version})"


def validate_extra_context(
    _ctx: Context, _param: Parameter, value: Iterable[str]
) -> OrderedDict[str, str] | None:
    """Validate extra context."""
    for string in value:
        if '=' not in string:
            msg = (
                f"EXTRA_CONTEXT should contain items of the form key=value; "
                f"'{string}' doesn't match that form"
            )
            raise click.BadParameter(msg)

    # Convert tuple -- e.g.: ('program_name=foobar', 'startsecs=66')
    # to dict -- e.g.: {'program_name': 'foobar', 'startsecs': '66'}
    return OrderedDict(s.split('=', 1) for s in value) or None


# ---------------------------------------------------------------------------
# Cache helpers (thin wrappers around CacheManager)
# ---------------------------------------------------------------------------


def _get_cache_manager(
    default_config: bool | dict[str, Any],
    passed_config_file: str | None,
):
    """Get a CacheManager instance from config."""
    from cookiecutter.cache import CacheManager

    config = get_user_config(passed_config_file, default_config)
    cookiecutter_folder: str = config['cookiecutters_dir']
    return CacheManager(cookiecutter_folder)


def _display_cache_list(result: dict[str, Any], verbose: bool) -> None:
    """Display a cache list result from CacheManager.list_formatted()."""
    click.echo(f"{result['count']} installed templates in {result['cache_root']}:")
    click.echo()

    for i, info in enumerate(result['entries'], 1):
        if verbose:
            click.echo(f"[{i}] {info['template_name']}")
            click.echo(f"    cache_key: {info['cache_key']}")
            click.echo(f"    type:      {info['type']}")
            click.echo(f"    checkout:  {info['checkout']}")
            click.echo(f"    directory: {info['directory']}")
            click.echo(f"    source:    {info['resolved_template']}")
            click.echo(f"    cache_dir: {info['cache_dir']}")
            click.echo(f"    last_used: {info['last_used']}")
            click.echo(f"    size:      {info['size']}")
        else:
            click.echo(
                f"  [{i}] {info['template_name']} "
                f"({info['type']}, checkout={info['checkout']}, dir={info['directory']})"
            )
            click.echo(f"      cache_key: {info['cache_key']}")
        click.echo()


def _display_ambiguous_error(exc: AmbiguousCacheReference) -> None:
    """Display an ambiguous reference error with candidates from CacheManager."""
    click.echo(
        f"Error: {len(exc.candidates)} templates match '{exc.reference}'. "
        f"Refusing ambiguous operation."
    )
    click.echo()
    click.echo("Candidates:")
    for i, info in enumerate(exc.candidates, 1):
        click.echo(f"  [{i}] {info['template_name']}")
        click.echo(f"      cache_key: {info['cache_key']}")
        click.echo(f"      type:      {info['type']}")
        click.echo(f"      checkout:  {info['checkout']}")
        click.echo(f"      directory: {info['directory']}")
        click.echo(f"      source:    {info['resolved_template']}")
        click.echo()
    click.echo("Please specify the exact cache_key.")


def _resolve_single_entry(
    cache_manager, reference: str, operation: str
) -> dict[str, Any] | None:
    """Resolve a reference to exactly one cache entry.

    Displays appropriate error messages and exits on ambiguity or not found.

    :return: The formatted entry dict, or None if operation should abort.
    """
    try:
        result = cache_manager.list_formatted(filter_ref=reference)
    except CacheEntryNotFound as e:
        click.echo(f"No cached templates found matching: {e.reference}")
        if e.suggestions:
            click.echo()
            click.echo("Available templates:")
            for info in e.suggestions:
                click.echo(f"  * {info['template_name']} ({info['cache_key']})")
        sys.exit(1)

    if result["count"] > 1:
        exc = AmbiguousCacheReference(reference, result["entries"])
        _display_ambiguous_error(exc)
        sys.exit(1)

    return result["entries"][0]


# ---------------------------------------------------------------------------
# Main command group
# ---------------------------------------------------------------------------


class CookieCutterCli(click.Group):
    """Custom group that dispatches to create command when no subcommand matches."""

    def resolve_command(self, ctx: Context, args: list[str]):
        """Resolve command, defaulting to create for template arguments."""
        if not args:
            return super().resolve_command(ctx, args)

        first_arg = args[0]

        known_subcommands = set(self.commands.keys())
        known_subcommands.add('help')

        if first_arg in known_subcommands or first_arg.startswith('-'):
            return super().resolve_command(ctx, args)

        if first_arg == '--help' or first_arg == '-h':
            return super().resolve_command(ctx, args)

        return self.commands['create'].resolve_command(ctx, args)

    def get_command(self, ctx: Context, cmd_name: str):
        """Get command, handling legacy cache flags."""
        legacy_cache_flags = {
            '--list-installed', '--list-verbose', '--filter', '--clean', '--refresh'
        }
        has_legacy = any(
            arg in legacy_cache_flags for arg in ctx.protected_args + ctx.args
        )
        if has_legacy and cmd_name == '__main__':
            return self.commands['create-legacy']
        return super().get_command(ctx, cmd_name)


@click.group(
    context_settings={"help_option_names": ['-h', '--help']},
    invoke_without_command=True,
    cls=CookieCutterCli,
)
@click.version_option(__version__, '-V', '--version', message=version_msg())
@click.pass_context
def cli(ctx: Context) -> None:
    """Create a project from a Cookiecutter project template.

    Cookiecutter is free and open source software, developed and managed by
    volunteers. If you would like to help out or fund the project, please get
    in touch at https://github.com/cookiecutter/cookiecutter.
    """
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())
        sys.exit(0)


# ---------------------------------------------------------------------------
# `create` command (default behavior)
# ---------------------------------------------------------------------------


@cli.command('create')
@click.argument('template', required=False)
@click.argument('extra_context', nargs=-1, callback=validate_extra_context)
@click.option(
    '--no-input',
    is_flag=True,
    help='Do not prompt for parameters and only use cookiecutter.json file content. '
    'Defaults to deleting any cached resources and redownloading them. '
    'Cannot be combined with the --replay flag.',
)
@click.option(
    '-c',
    '--checkout',
    help='branch, tag or commit to checkout after git clone',
)
@click.option(
    '--directory',
    help='Directory within repo that holds cookiecutter.json file '
    'for advanced repositories with multi templates in it',
)
@click.option(
    '-v', '--verbose', is_flag=True, help='Print debug information', default=False
)
@click.option(
    '--replay',
    is_flag=True,
    help='Do not prompt for parameters and only use information entered previously. '
    'Cannot be combined with the --no-input flag or with extra configuration passed.',
)
@click.option(
    '--replay-file',
    type=click.Path(),
    default=None,
    help='Use this file for replay instead of the default.',
)
@click.option(
    '-f',
    '--overwrite-if-exists',
    is_flag=True,
    help='Overwrite the contents of the output directory if it already exists',
)
@click.option(
    '-s',
    '--skip-if-file-exists',
    is_flag=True,
    help='Skip the files in the corresponding directories if they already exist',
    default=False,
)
@click.option(
    '-o',
    '--output-dir',
    default='.',
    type=click.Path(),
    help='Where to output the generated project dir into',
)
@click.option(
    '--config-file', type=click.Path(), default=None, help='User configuration file'
)
@click.option(
    '--default-config',
    is_flag=True,
    help='Do not load a config file. Use the defaults instead',
)
@click.option(
    '--debug-file',
    type=click.Path(),
    default=None,
    help='File to be used as a stream for DEBUG logging',
)
@click.option(
    '--accept-hooks',
    type=click.Choice(['yes', 'ask', 'no']),
    default='yes',
    help='Accept pre/post hooks',
)
@click.option(
    '--keep-project-on-failure',
    is_flag=True,
    help='Do not delete project folder on failure',
)
@click.pass_context
def create_command(
    ctx: Context,
    template: str,
    extra_context: dict[str, Any],
    no_input: bool,
    checkout: str,
    verbose: bool,
    replay: bool | str,
    overwrite_if_exists: bool,
    output_dir: str,
    config_file: str | None,
    default_config: bool,
    debug_file: str | None,
    directory: str,
    skip_if_file_exists: bool,
    accept_hooks: Literal['yes', 'ask', 'no'],
    replay_file: str | None,
    keep_project_on_failure: bool,
) -> None:
    """Create a project from a Cookiecutter project template (TEMPLATE)."""
    if not template or template.lower() == 'help':
        click.echo(ctx.get_help())
        sys.exit(0)

    configure_logger(stream_level='DEBUG' if verbose else 'INFO', debug_file=debug_file)

    # If needed, prompt the user to ask whether or not they want to execute
    # the pre/post hooks.
    if accept_hooks == "ask":
        _accept_hooks = click.confirm("Do you want to execute hooks?")
    else:
        _accept_hooks = accept_hooks == "yes"

    if replay_file:
        replay = replay_file

    try:
        cookiecutter(
            template,
            checkout,
            no_input,
            extra_context=extra_context,
            replay=replay,
            overwrite_if_exists=overwrite_if_exists,
            output_dir=output_dir,
            config_file=config_file,
            default_config=default_config,
            password=os.environ.get('COOKIECUTTER_REPO_PASSWORD'),
            directory=directory,
            skip_if_file_exists=skip_if_file_exists,
            accept_hooks=_accept_hooks,
            keep_project_on_failure=keep_project_on_failure,
        )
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

        context_str = json.dumps(undefined_err.context, indent=4, sort_keys=True)
        click.echo(f'Context: {context_str}')
        sys.exit(1)


# ---------------------------------------------------------------------------
# Cache command group
# ---------------------------------------------------------------------------


@cli.group('cache')
def cache_group() -> None:
    """Manage cached Cookiecutter templates."""
    pass


@cache_group.command('list')
@click.option(
    '-v', '--verbose', is_flag=True, help='Show detailed information about each template.'
)
@click.option(
    '--filter',
    'filter_templates',
    type=str,
    default=None,
    help='Filter templates by name, URL, or cache_key.',
)
@click.option(
    '--config-file', type=click.Path(), default=None, help='User configuration file'
)
@click.option(
    '--default-config',
    is_flag=True,
    help='Do not load a config file. Use the defaults instead',
)
def cache_list(
    verbose: bool,
    filter_templates: str | None,
    config_file: str | None,
    default_config: bool,
) -> None:
    """List cached templates."""
    cache_manager = _get_cache_manager(default_config, config_file)

    try:
        result = cache_manager.list_formatted(
            verbose=verbose, filter_ref=filter_templates
        )
    except CacheEntryNotFound as e:
        click.echo(f"No templates found matching: {e.reference}")
        if e.suggestions:
            click.echo()
            click.echo("Available templates:")
            for info in e.suggestions:
                click.echo(f"  * {info['template_name']} ({info['cache_key']})")
        sys.exit(1)

    _display_cache_list(result, verbose)


@cache_group.command('clean')
@click.argument('reference')
@click.option(
    '-y', '--yes', is_flag=True, help='Assume yes to all prompts.'
)
@click.option(
    '--dry-run', is_flag=True, help='Show what would be deleted without deleting.'
)
@click.option(
    '--config-file', type=click.Path(), default=None, help='User configuration file'
)
@click.option(
    '--default-config',
    is_flag=True,
    help='Do not load a config file. Use the defaults instead',
)
def cache_clean(
    reference: str,
    yes: bool,
    dry_run: bool,
    config_file: str | None,
    default_config: bool,
) -> None:
    """Clean a cached template by reference.

    REFERENCE can be a template name, URL, or exact cache_key.
    If multiple templates match, you must specify the exact cache_key.
    """
    cache_manager = _get_cache_manager(default_config, config_file)

    info = _resolve_single_entry(cache_manager, reference, "clean")
    if not info:
        return

    click.echo("Found matching cache entry:")
    click.echo(f"  cache_key: {info['cache_key']}")
    click.echo(f"  template:  {info['template_name']}")
    click.echo(f"  type:      {info['type']}")
    click.echo(f"  checkout:  {info['checkout']}")
    click.echo(f"  directory: {info['directory']}")
    click.echo(f"  source:    {info['resolved_template']}")
    click.echo(f"  cache_dir: {info['cache_dir']}")

    if dry_run:
        click.echo()
        click.echo("Dry run: would delete the above cached template.")
        return

    if yes or click.confirm("\nDelete this cached template?", default=False):
        result = cache_manager.clean_by_ref(info["cache_key"])
        if result["deleted"]:
            click.echo(f"Successfully deleted cached template: {result['entry']['cache_key']}")
        else:
            click.echo(f"Failed to delete cached template: {reference}")
    else:
        click.echo("Aborted.")


@cache_group.command('refresh')
@click.argument('reference')
@click.option(
    '-y', '--yes', is_flag=True, help='Assume yes to all prompts.'
)
@click.option(
    '--config-file', type=click.Path(), default=None, help='User configuration file'
)
@click.option(
    '--default-config',
    is_flag=True,
    help='Do not load a config file. Use the defaults instead',
)
def cache_refresh(
    reference: str,
    yes: bool,
    config_file: str | None,
    default_config: bool,
) -> None:
    """Refresh a cached template by reference.

    REFERENCE can be a template name, URL, or exact cache_key.
    If multiple templates match, you must specify the exact cache_key.
    """
    cache_manager = _get_cache_manager(default_config, config_file)

    info = _resolve_single_entry(cache_manager, reference, "refresh")
    if not info:
        return

    click.echo("Found matching cache entry:")
    click.echo(f"  cache_key: {info['cache_key']}")
    click.echo(f"  template:  {info['template_name']}")
    click.echo(f"  type:      {info['type']}")
    click.echo(f"  checkout:  {info['checkout']}")
    click.echo(f"  directory: {info['directory']}")
    click.echo(f"  source:    {info['resolved_template']}")

    if info["type"] == "local":
        click.echo()
        click.echo("Error: Local templates cannot be refreshed.")
        sys.exit(1)

    if yes or click.confirm("\nRefresh this cached template?", default=False):
        entry = cache_manager.get_entry_by_cache_key(info["cache_key"])
        if not entry:
            click.echo(f"Error: Cache entry not found: {info['cache_key']}")
            sys.exit(1)
        try:
            result = cache_manager.refresh_entry(entry)
            if result["refreshed"]:
                click.echo(f"Successfully refreshed: {result['entry']['cache_key']}")
                click.echo(f"  last_used: {result['entry']['last_used']}")
                click.echo(f"  size:      {result['entry']['size']}")
        except CacheRefreshFailed as e:
            click.echo(f"Failed to refresh {e.cache_key}: {e.reason}")
            sys.exit(1)
    else:
        click.echo("Aborted.")


# ---------------------------------------------------------------------------
# Legacy flag compatibility (for backward compatibility)
# ---------------------------------------------------------------------------


@cli.command('create-legacy', hidden=True)
@click.argument('template', required=False)
@click.argument('extra_context', nargs=-1, callback=validate_extra_context)
@click.option(
    '--no-input', is_flag=True,
)
@click.option('-c', '--checkout')
@click.option('--directory')
@click.option('-v', '--verbose', is_flag=True, default=False)
@click.option('--replay', is_flag=True)
@click.option('--replay-file', type=click.Path(), default=None)
@click.option('-f', '--overwrite-if-exists', is_flag=True)
@click.option('-s', '--skip-if-file-exists', is_flag=True, default=False)
@click.option('-o', '--output-dir', default='.', type=click.Path())
@click.option('--config-file', type=click.Path(), default=None)
@click.option('--default-config', is_flag=True)
@click.option('--debug-file', type=click.Path(), default=None)
@click.option('--accept-hooks', type=click.Choice(['yes', 'ask', 'no']), default='yes')
@click.option('-l', '--list-installed', is_flag=True)
@click.option('--list-verbose', is_flag=True)
@click.option('--filter', 'filter_templates', type=str, default=None)
@click.option('--clean', 'clean_template', type=str, default=None)
@click.option('--refresh', 'refresh_template', type=str, default=None)
@click.option('-y', '--yes', is_flag=True)
@click.option('--keep-project-on-failure', is_flag=True)
@click.pass_context
def legacy_command(
    ctx: Context,
    template: str,
    extra_context: dict[str, Any],
    no_input: bool,
    checkout: str,
    verbose: bool,
    replay: bool | str,
    overwrite_if_exists: bool,
    output_dir: str,
    config_file: str | None,
    default_config: bool,
    debug_file: str | None,
    directory: str,
    skip_if_file_exists: bool,
    accept_hooks: Literal['yes', 'ask', 'no'],
    replay_file: str | None,
    list_installed: bool,
    list_verbose: bool,
    filter_templates: str | None,
    clean_template: str | None,
    refresh_template: str | None,
    yes: bool,
    keep_project_on_failure: bool,
) -> None:
    """Legacy entry point for backward compatibility with old-style flags."""
    # Legacy cache operations
    if list_installed or list_verbose or filter_templates:
        click.echo(
            "Warning: --list-installed/--list-verbose/--filter are deprecated. "
            "Use 'cookiecutter cache list' instead.",
            err=True,
        )
        ctx.invoke(
            cache_list,
            verbose=list_verbose,
            filter_templates=filter_templates,
            config_file=config_file,
            default_config=default_config,
        )
        return

    if clean_template:
        click.echo(
            "Warning: --clean is deprecated. Use 'cookiecutter cache clean' instead.",
            err=True,
        )
        ctx.invoke(
            cache_clean,
            reference=clean_template,
            yes=yes,
            dry_run=False,
            config_file=config_file,
            default_config=default_config,
        )
        return

    if refresh_template:
        click.echo(
            "Warning: --refresh is deprecated. Use 'cookiecutter cache refresh' instead.",
            err=True,
        )
        ctx.invoke(
            cache_refresh,
            reference=refresh_template,
            yes=yes,
            config_file=config_file,
            default_config=default_config,
        )
        return

    # Forward to create command
    ctx.invoke(
        create_command,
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
        keep_project_on_failure=keep_project_on_failure,
    )


# ---------------------------------------------------------------------------
# Entry point dispatcher
# ---------------------------------------------------------------------------


def main(*args: Any, **kwargs: Any) -> Any:
    """Main entry point that handles legacy flag detection."""
    import sys

    # Detect legacy cache flags in sys.argv
    legacy_cache_flags = {
        '--list-installed', '--list-verbose', '--filter', '--clean', '--refresh'
    }
    has_legacy = any(flag in sys.argv for flag in legacy_cache_flags)

    if has_legacy:
        # Insert 'create-legacy' as subcommand for backward compatibility
        sys.argv.insert(1, 'create-legacy')

    return cli(*args, **kwargs)


if __name__ == "__main__":
    main()
