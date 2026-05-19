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
from cookiecutter.replay import (
    AmbiguousReplayError,
    CommandRouter,
    ReplayFile,
    ReplayNotFoundError,
    ReplayStore,
)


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

    return OrderedDict(s.split('=', 1) for s in value) or None


def list_installed_templates(
    default_config: bool | dict[str, Any], passed_config_file: str | None
) -> None:
    """List installed (locally cloned) templates. Use cookiecutter --list-installed."""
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


def _get_replay_store(
    default_config: bool | dict[str, Any],
    config_file: str | None,
) -> ReplayStore:
    """Get a ReplayStore instance from user config."""
    config = get_user_config(config_file, default_config)
    return ReplayStore(config['replay_dir'])


def _run_cookiecutter(
    ctx: Context,
    template: str,
    extra_context: dict[str, Any],
    no_input: bool,
    checkout: str,
    directory: str,
    replay: bool | str,
    replay_file: str | None,
    overwrite_if_exists: bool,
    skip_if_file_exists: bool,
    output_dir: str,
    config_file: str | None,
    default_config: bool,
    debug_file: str | None,
    accept_hooks: Literal['yes', 'ask', 'no'],
    keep_project_on_failure: bool,
    verbose: bool,
) -> None:
    """Execute the cookiecutter generation with given parameters."""
    if template.lower() == 'help':
        click.echo(ctx.get_help())
        return

    configure_logger(stream_level='DEBUG' if verbose else 'INFO', debug_file=debug_file)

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


CREATE_OPTIONS = [
    click.option(
        '--no-input',
        is_flag=True,
        help='Do not prompt for parameters and only use cookiecutter.json file content.',
    ),
    click.option(
        '-c',
        '--checkout',
        help='branch, tag or commit to checkout after git clone',
    ),
    click.option(
        '--directory',
        help='Directory within repo that holds cookiecutter.json file',
    ),
    click.option(
        '--replay',
        is_flag=True,
        help='Do not prompt for parameters and only use information entered previously.',
    ),
    click.option(
        '--replay-file',
        type=click.Path(),
        default=None,
        help='Use this file for replay instead of the default.',
    ),
    click.option(
        '-f',
        '--overwrite-if-exists',
        is_flag=True,
        help='Overwrite the contents of the output directory if it already exists',
    ),
    click.option(
        '-s',
        '--skip-if-file-exists',
        is_flag=True,
        help='Skip the files in the corresponding directories if they already exist',
        default=False,
    ),
    click.option(
        '-o',
        '--output-dir',
        default='.',
        type=click.Path(),
        help='Where to output the generated project dir into',
    ),
    click.option(
        '--debug-file',
        type=click.Path(),
        default=None,
        help='File to be used as a stream for DEBUG logging',
    ),
    click.option(
        '--accept-hooks',
        type=click.Choice(['yes', 'ask', 'no']),
        default='yes',
        help='Accept pre/post hooks',
    ),
    click.option(
        '--keep-project-on-failure',
        is_flag=True,
        help='Do not delete project folder on failure',
    ),
    click.argument('template', required=False),
    click.argument('extra_context', nargs=-1, callback=validate_extra_context),
]


def with_create_options(func):
    """Decorator to add create command options."""
    for option in reversed(CREATE_OPTIONS):
        func = option(func)
    return func


_router = CommandRouter()


class CookieCutterCli(click.Group):
    """Custom Group class that routes legacy <template> invocations to create."""

    def invoke(self, ctx: Context) -> Any:
        """Invoke the appropriate command based on arguments.

        Uses CommandRouter to determine which subcommand to invoke.
        """
        if ctx.invoked_subcommand is not None:
            return super().invoke(ctx)

        args = list(ctx.args)
        subcmd, remaining = _router.route(args)

        if subcmd == "create":
            ctx.args = remaining
            return self.commands["create"].invoke(ctx)

        return super().invoke(ctx)

    def get_help(self, ctx: Context) -> str:
        """Get help text, ensuring subcommands are listed."""
        return super().get_help(ctx)


@click.group(
    context_settings={"help_option_names": ['-h', '--help']},
    invoke_without_command=True,
    cls=CookieCutterCli,
)
@click.version_option(__version__, '-V', '--version', message=version_msg())
@click.option(
    '-v', '--verbose', is_flag=True, help='Print debug information', default=False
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
    '-l', '--list-installed', is_flag=True, help='List currently installed templates.'
)
@click.pass_context
def cli(
    ctx: Context,
    verbose: bool,
    config_file: str | None,
    default_config: bool,
    list_installed: bool,
) -> None:
    """Cookiecutter - Create projects from templates.

    Use `cookiecutter create` or simply `cookiecutter <template>` to create a
    project from a template. Use `cookiecutter replay` subcommands to manage
    replay files.
    """
    ctx.ensure_object(dict)
    ctx.obj['verbose'] = verbose
    ctx.obj['config_file'] = config_file
    ctx.obj['default_config'] = default_config

    if list_installed:
        list_installed_templates(default_config, config_file)
        ctx.exit()

    if ctx.invoked_subcommand is not None:
        return

    if not ctx.args:
        click.echo(ctx.get_help())
        ctx.exit()


@cli.command('create')
@with_create_options
@click.pass_context
def create(
    ctx: Context,
    template: str,
    extra_context: dict[str, Any],
    no_input: bool,
    checkout: str,
    directory: str,
    replay: bool | str,
    replay_file: str | None,
    overwrite_if_exists: bool,
    skip_if_file_exists: bool,
    output_dir: str,
    debug_file: str | None,
    accept_hooks: Literal['yes', 'ask', 'no'],
    keep_project_on_failure: bool,
) -> None:
    """Create a project from a Cookiecutter project template (TEMPLATE)."""
    if not template:
        click.echo(ctx.get_help())
        ctx.exit()

    _run_cookiecutter(
        ctx=ctx,
        template=template,
        extra_context=extra_context,
        no_input=no_input,
        checkout=checkout,
        directory=directory,
        replay=replay,
        replay_file=replay_file,
        overwrite_if_exists=overwrite_if_exists,
        skip_if_file_exists=skip_if_file_exists,
        output_dir=output_dir,
        config_file=ctx.obj['config_file'],
        default_config=ctx.obj['default_config'],
        debug_file=debug_file,
        accept_hooks=accept_hooks,
        keep_project_on_failure=keep_project_on_failure,
        verbose=ctx.obj['verbose'],
    )


@cli.group()
@click.pass_context
def replay(ctx: Context) -> None:
    """Manage replay files."""
    pass


@replay.command('list')
@click.option(
    '--template',
    help='Filter by template name',
)
@click.option(
    '--checkout',
    help='Filter by checkout (branch/tag/commit)',
)
@click.option(
    '--directory',
    help='Filter by subdirectory',
)
@click.option(
    '--source',
    help='Filter by template source URL/path',
)
@click.pass_context
def replay_list(
    ctx: Context,
    template: str | None,
    checkout: str | None,
    directory: str | None,
    source: str | None,
) -> None:
    """List replay files."""
    verbose = ctx.obj['verbose']
    config_file = ctx.obj['config_file']
    default_config = ctx.obj['default_config']

    store = _get_replay_store(default_config, config_file)

    if template or checkout or directory or source:
        replays = store.filter(
            template_name=template,
            checkout=checkout,
            directory=directory,
            template_source=source,
        )
    else:
        replays = store.list_all()

    click.echo(ReplayFile.format_list(replays, verbose))


@replay.command('show')
@click.argument('identifier')
@click.option(
    '--context',
    is_flag=True,
    help='Show the full context JSON instead of metadata',
)
@click.pass_context
def replay_show(
    ctx: Context,
    identifier: str,
    context: bool,
) -> None:
    """Show details of a replay file.

    IDENTIFIER must be a unique short ID or full display name.
    Use `cookiecutter replay list` to see available replays.
    """
    config_file = ctx.obj['config_file']
    default_config = ctx.obj['default_config']

    store = _get_replay_store(default_config, config_file)

    try:
        replay_obj = store.resolve(identifier)
    except ReplayNotFoundError:
        click.echo(ReplayFile.format_not_found(identifier), err=True)
        sys.exit(1)
    except AmbiguousReplayError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)

    if context:
        click.echo(replay_obj.format_context())
    else:
        click.echo(replay_obj.format_info(verbose=True))


@replay.command('remove')
@click.argument('identifier')
@click.option(
    '-f',
    '--force',
    is_flag=True,
    help='Do not prompt for confirmation',
)
@click.pass_context
def replay_remove(
    ctx: Context,
    identifier: str,
    force: bool,
) -> None:
    """Remove a replay file.

    IDENTIFIER must be a unique short ID or full display name.
    Use `cookiecutter replay list` to see available replays.
    """
    config_file = ctx.obj['config_file']
    default_config = ctx.obj['default_config']

    store = _get_replay_store(default_config, config_file)

    try:
        replay_obj = store.resolve(identifier)
    except ReplayNotFoundError:
        click.echo(ReplayFile.format_not_found(identifier), err=True)
        sys.exit(1)
    except AmbiguousReplayError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)

    if not force:
        click.echo(replay_obj.format_remove_confirmation())
        click.echo(f"Created: {replay_obj.created_at}")
        if not click.confirm("Are you sure you want to remove this replay?"):
            click.echo("Aborted.")
            return

    try:
        store.remove(replay_obj.short_id())
        click.echo(replay_obj.format_removed())
    except ReplayNotFoundError:
        click.echo(ReplayFile.format_not_found(identifier, show_hint=False), err=True)
        sys.exit(1)


@replay.command('export')
@click.argument('identifier')
@click.option(
    '-o',
    '--output',
    type=click.Path(),
    required=True,
    help='Output file path',
)
@click.pass_context
def replay_export(
    ctx: Context,
    identifier: str,
    output: str,
) -> None:
    """Export a replay's context to a JSON file.

    IDENTIFIER must be a unique short ID or full display name.
    Use `cookiecutter replay list` to see available replays.
    """
    config_file = ctx.obj['config_file']
    default_config = ctx.obj['default_config']

    store = _get_replay_store(default_config, config_file)

    try:
        replay_obj = store.resolve(identifier)
    except ReplayNotFoundError:
        click.echo(ReplayFile.format_not_found(identifier), err=True)
        sys.exit(1)
    except AmbiguousReplayError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)

    output_path = store.export(replay_obj.short_id(), output)
    click.echo(replay_obj.format_exported(output_path))


@replay.command('purge')
@click.option(
    '-f',
    '--force',
    is_flag=True,
    help='Do not prompt for confirmation',
)
@click.pass_context
def replay_purge(
    ctx: Context,
    force: bool,
) -> None:
    """Remove ALL replay files. Use with caution."""
    config_file = ctx.obj['config_file']
    default_config = ctx.obj['default_config']

    store = _get_replay_store(default_config, config_file)
    count = len(store)

    if count == 0:
        click.echo("No replay files to remove.")
        return

    if not force:
        click.echo(f"This will remove ALL {count} replay file(s).")
        if not click.confirm("Are you sure you want to continue?"):
            click.echo("Aborted.")
            return

    removed = store.purge()
    click.echo(f"Removed {removed} replay file(s).")


def main(*args: Any, **kwargs: Any) -> None:
    """Main entry point for the CLI."""
    cli(*args, standalone_mode=False, **kwargs)


if __name__ == "__main__":
    main()
