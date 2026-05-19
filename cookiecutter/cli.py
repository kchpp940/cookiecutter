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
    find_replay_file,
    find_replay_files,
    format_replay_export_data,
    format_replay_list_item,
    format_replay_metadata,
    format_replay_show,
    get_replay_dir,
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


@click.command(
    context_settings={"help_option_names": ['-h', '--help']},
)
@click.version_option(__version__, '-V', '--version', message=version_msg())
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
    '-l', '--list-installed', is_flag=True, help='List currently installed templates.'
)
@click.option(
    '--keep-project-on-failure',
    is_flag=True,
    help='Do not delete project folder on failure',
)
@click.pass_context
def main(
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
    keep_project_on_failure: bool,
) -> None:
    """Create a project from a Cookiecutter project template (TEMPLATE).

    Cookiecutter is free and open source software, developed and managed by
    volunteers. If you would like to help out or fund the project, please get
    in touch at https://github.com/cookiecutter/cookiecutter.
    """
    if list_installed:
        list_installed_templates(default_config, config_file)
        return

    if not template or template.lower() == 'help':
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


@click.group()
def replay_group() -> None:
    """Manage replay files."""
    pass


@replay_group.command('list')
@click.option(
    '--config-file', type=click.Path(), default=None, help='User configuration file'
)
@click.option(
    '--default-config',
    is_flag=True,
    help='Do not load a config file. Use the defaults instead',
)
@click.option(
    '--json',
    'as_json',
    is_flag=True,
    help='Output as JSON',
)
def replay_list(
    config_file: str | None,
    default_config: bool,
    as_json: bool,
) -> None:
    """List all saved replay files."""
    replay_dir = get_replay_dir(config_file, default_config)
    replay_files = find_replay_files(replay_dir)

    if not replay_files:
        if as_json:
            click.echo(json.dumps([]))
        else:
            click.echo(f"No replay files found in {replay_dir}")
        return

    replay_metadatas = [
        format_replay_metadata(rf.get_metadata())
        for rf in replay_files
    ]

    if as_json:
        click.echo(json.dumps(replay_metadatas, indent=2))
        return

    click.echo(f"Found {len(replay_files)} replay files:")
    click.echo("-" * 80)
    for i, metadata in enumerate(replay_metadatas, 1):
        click.echo(format_replay_list_item(metadata, i))
        click.echo()


def _resolve_replay_name(
    replay_dir: str,
    name: str,
    operation: str,
) -> Any:
    """Resolve a replay name, requiring unambiguous identifier.

    Only accepts exact display_name or full file name.
    If there are multiple replays sharing the same template_name as the input,
    lists all matching replays and refuses to proceed - even if the input
    happens to match one display_name exactly.

    :param replay_dir: Directory containing replay files.
    :param name: Name to resolve.
    :param operation: Name of the operation (for error messages).
    :return: The resolved ReplayFile.
    :raises click.ClickException: If name is not found or ambiguous.
    """
    from cookiecutter.replay import find_replay_files
    all_files = find_replay_files(replay_dir)

    exact_match = find_replay_file(replay_dir, name)

    template_matches = [f for f in all_files if f.template_name == name]

    if len(template_matches) > 1:
        raise click.ClickException(
            f"Ambiguous: '{name}' matches {len(template_matches)} replays. "
            f"Please specify the full display name:\n"
            + "\n".join(f"  - {f.display_name}" for f in template_matches)
        )

    if exact_match is not None:
        return exact_match

    if template_matches:
        raise click.ClickException(
            f"'{name}' matches template name but is not a replay identifier. "
            f"Use the display name: {template_matches[0].display_name}"
        )

    raise click.ClickException(f"Replay file '{name}' not found")


@replay_group.command('show')
@click.argument('name')
@click.option(
    '--config-file', type=click.Path(), default=None, help='User configuration file'
)
@click.option(
    '--default-config',
    is_flag=True,
    help='Do not load a config file. Use the defaults instead',
)
@click.option(
    '--json',
    'as_json',
    is_flag=True,
    help='Output as JSON',
)
def replay_show(
    name: str,
    config_file: str | None,
    default_config: bool,
    as_json: bool,
) -> None:
    """Show detailed information about a specific replay.

    NAME can be:
    - Display name with identifier (e.g., 'my-template-abc12345')
    - File name (e.g., 'my-template.json')
    - Template name (e.g., 'my-template') - only if unique
    """
    replay_dir = get_replay_dir(config_file, default_config)
    replay_file = _resolve_replay_name(replay_dir, name, "show")

    if as_json:
        export_data = format_replay_export_data(replay_file)
        click.echo(json.dumps(export_data, indent=2))
        return

    click.echo(format_replay_show(replay_file))


@replay_group.command('remove')
@click.argument('name')
@click.option(
    '--config-file', type=click.Path(), default=None, help='User configuration file'
)
@click.option(
    '--default-config',
    is_flag=True,
    help='Do not load a config file. Use the defaults instead',
)
@click.option('-y', '--yes', is_flag=True, help='Skip confirmation prompt')
def replay_remove(
    name: str,
    config_file: str | None,
    default_config: bool,
    yes: bool,
) -> None:
    """Remove a replay file.

    NAME can be:
    - Display name with identifier (e.g., 'my-template-abc12345')
    - File name (e.g., 'my-template.json')
    - Template name (e.g., 'my-template') - only if unique
    """
    replay_dir = get_replay_dir(config_file, default_config)
    replay_file = _resolve_replay_name(replay_dir, name, "remove")

    if not yes:
        click.confirm(
            f"Are you sure you want to remove replay '{replay_file.display_name}'?",
            abort=True,
        )

    if replay_file.remove():
        click.echo(f"Removed replay: {replay_file.display_name}")
    else:
        click.echo(f"Error: Failed to remove replay '{replay_file.display_name}'")
        sys.exit(1)


@replay_group.command('export')
@click.argument('name')
@click.argument('output_path', type=click.Path())
@click.option(
    '--config-file', type=click.Path(), default=None, help='User configuration file'
)
@click.option(
    '--default-config',
    is_flag=True,
    help='Do not load a config file. Use the defaults instead',
)
@click.option(
    '--structured',
    is_flag=True,
    help='Export as structured JSON with metadata and context separated',
)
def replay_export(
    name: str,
    output_path: str,
    config_file: str | None,
    default_config: bool,
    structured: bool,
) -> None:
    """Export a replay file to a specified location.

    NAME can be:
    - Display name with identifier (e.g., 'my-template-abc12345')
    - File name (e.g., 'my-template.json')
    - Template name (e.g., 'my-template') - only if unique
    """
    replay_dir = get_replay_dir(config_file, default_config)
    replay_file = _resolve_replay_name(replay_dir, name, "export")

    output_path_str = str(output_path)

    if structured:
        export_data = format_replay_export_data(replay_file)
        if os.path.isdir(output_path_str):
            output_path_str = os.path.join(
                output_path_str,
                f"{replay_file.display_name}-export.json"
            )
        with open(output_path_str, 'w', encoding='utf-8') as f:
            json.dump(export_data, f, indent=2)
        click.echo(f"Exported structured replay '{replay_file.display_name}' to: {output_path_str}")
    else:
        result_path = replay_file.export(output_path_str)
        click.echo(f"Exported replay '{replay_file.display_name}' to: {result_path}")


def _is_replay_command(args: list[str]) -> bool:
    """Check if the command line arguments indicate a replay subcommand."""
    for arg in args:
        if arg == 'replay':
            return True
        if not arg.startswith('-'):
            return False
    return False


def cli(
    args: list[str] | None = None,
    prog_name: str | None = None,
    standalone_mode: bool = True,
    **extra: Any,
) -> int | None:
    """Entry point for the cookiecutter CLI.

    Dispatches to either the cookiecutter generate command or the replay group.
    """
    import sys
    if args is None:
        args = sys.argv[1:]

    if _is_replay_command(args):
        replay_args = []
        for i, arg in enumerate(args):
            if arg == 'replay':
                replay_args = args[i + 1:]
                break
        return replay_group.main(
            replay_args,
            prog_name=prog_name or "cookiecutter replay",
            standalone_mode=standalone_mode,
            **extra,
        )

    return main.main(
        args,
        prog_name=prog_name or "cookiecutter",
        standalone_mode=standalone_mode,
        **extra,
    )


if __name__ == "__main__":
    cli()
