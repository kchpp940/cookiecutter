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


from cookiecutter.cache import (
    clean_templates,
    get_cache_info,
    list_templates,
    refresh_template,
)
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


@click.group()
def cache() -> None:
    """Manage Cookiecutter template cache."""


@cache.command('list')
@click.option('-v', '--verbose', is_flag=True, help='Show detailed information')
@click.option('--config-file', type=click.Path(), default=None, help='User configuration file')
@click.option('--default-config', is_flag=True, help='Use default config values')
def cache_list(verbose: bool, config_file: str | None, default_config: bool) -> None:
    """List all cached templates with metadata."""
    templates = list_templates(config_file, default_config, verbose)
    cache_info = get_cache_info(config_file, default_config)

    if not templates:
        click.echo(f"No cached templates found in {cache_info['cache_dir']}")
        return

    click.echo(f"Cache directory: {cache_info['cache_dir']}")
    click.echo(f"Total templates: {cache_info['total_templates']}")
    click.echo(f"Total size: {cache_info['total_size_human']}")
    if cache_info['orphaned_templates'] > 0:
        click.echo(f"Orphaned templates: {cache_info['orphaned_templates']} (not in index)")
    if 'type_counts' in cache_info and cache_info['type_counts']:
        type_summary = ', '.join(
            f"{count} {ttype}" for ttype, count in cache_info['type_counts'].items()
        )
        click.echo(f"Types: {type_summary}")
    click.echo()

    click.echo(f"{'ID':<10} {'Name':<30} {'Type':<8} {'Size':>10} {'Cached At':<20} {'Last Used':<20} {'Source'}")
    click.echo('-' * 138)

    for t in templates:
        status = ""
        if t.get('orphaned'):
            status = " [ORPHANED]"
        elif not t['exists']:
            status = " [MISSING]"

        cached_at = t['cached_at'].strftime('%Y-%m-%d %H:%M:%S')
        last_used = t['last_used'].strftime('%Y-%m-%d %H:%M:%S')
        source = t['source_url']
        if len(source) > 45:
            source = source[:42] + '...'

        ttype = t.get('template_type', 'unknown')
        tid = t.get('id', 'N/A')[:8]
        click.echo(f"{tid:<10} {t['name']:<30} {ttype:<8} {t['size_human']:>10} {cached_at:<20} {last_used:<20} {source}{status}")

    if verbose:
        click.echo()
        click.echo("Detailed information:")
        for t in templates:
            click.echo()
            click.echo(f"  {t['name']}:")
            click.echo(f"    ID: {t.get('id', 'N/A')}")
            click.echo(f"    Type: {t.get('template_type', 'unknown')}")
            click.echo(f"    Path: {t['path']}")
            click.echo(f"    Source URL: {t['source_url']}")
            click.echo(f"    Original ref: {t.get('original_ref', 'N/A')}")
            click.echo(f"    Checkout: {t.get('checkout', 'N/A')}")
            click.echo(f"    Directory: {t.get('directory', 'N/A')}")
            click.echo(f"    Cached at: {t['cached_at'].strftime('%Y-%m-%d %H:%M:%S')}")
            click.echo(f"    Last used: {t['last_used'].strftime('%Y-%m-%d %H:%M:%S')}")
            click.echo(f"    Size: {t['size_human']} ({t['size_bytes']} bytes)")
            if t.get('orphaned'):
                click.echo(f"    Status: Orphaned (not in cache index)")
            elif not t['exists']:
                click.echo(f"    Status: Missing (in index but not on disk)")


@cache.command('clean')
@click.option('--older-than', type=int, default=None, help='Remove templates not used in N days')
@click.option('--id', 'identity_hashes', multiple=True, help='Specific identity hash(es) to remove (use "cache list" to find IDs)')
@click.option('-y', '--yes', is_flag=True, help='Skip confirmation prompt')
@click.option('--config-file', type=click.Path(), default=None, help='User configuration file')
@click.option('--default-config', is_flag=True, help='Use default config values')
def cache_clean(
    older_than: int | None,
    identity_hashes: tuple[str, ...],
    yes: bool,
    config_file: str | None,
    default_config: bool,
) -> None:
    """Clean cached templates.

    Use --older-than to remove old templates, or --id to remove specific templates by identity hash.
    """
    cache_info = get_cache_info(config_file, default_config)

    if older_than is None and not identity_hashes:
        if not yes:
            click.echo(f"This will remove ALL {cache_info['total_templates']} cached templates.")
            click.echo(f"Cache directory: {cache_info['cache_dir']}")
            click.echo(f"Total space to free: {cache_info['total_size_human']}")
            click.echo()
            click.echo("Tip: Use 'cookiecutter cache list' to see templates and their IDs.")
            click.echo("     Use 'cookiecutter cache clean --id <hash>' to remove specific templates.")
            click.confirm("Are you sure you want to continue?", abort=True)
        older_than = 0
    elif older_than is not None:
        click.echo(f"Removing templates not used in {older_than} days...")
    elif identity_hashes:
        click.echo(f"Removing specific template(s) by identity: {', '.join(identity_hashes)}")

    result = clean_templates(
        older_than_days=older_than,
        identity_hashes=list(identity_hashes) if identity_hashes else None,
        config_file=config_file,
        default_config=default_config,
    )

    if result['removed']:
        click.echo()
        click.echo(f"Successfully removed {len(result['removed'])} template(s):")
        for item in result['removed']:
            info = f"  - {item['name']}"
            if item.get('checkout'):
                info += f" (checkout: {item['checkout']})"
            if item.get('directory'):
                info += f" (directory: {item['directory']})"
            click.echo(info)
        click.echo(f"Total space freed: {result['total_freed_human']}")

    if result['errors']:
        click.echo()
        click.echo(f"Failed to remove {len(result['errors'])} template(s):")
        for item in result['errors']:
            click.echo(f"  - {item['name']}: {item['error']}")

    if not result['removed'] and not result['errors']:
        click.echo("No templates were removed.")


@cache.command('refresh')
@click.argument('template')
@click.option('-c', '--checkout', help='Branch, tag, or commit to checkout')
@click.option('-d', '--directory', help='Directory within repo where cookiecutter.json lives')
@click.option('--config-file', type=click.Path(), default=None, help='User configuration file')
@click.option('--default-config', is_flag=True, help='Use default config values')
def cache_refresh(
    template: str,
    checkout: str | None,
    directory: str | None,
    config_file: str | None,
    default_config: bool,
) -> None:
    """Refresh a cached template by re-downloading it.

    TEMPLATE can be a template name, source URL, or abbreviation.
    """
    click.echo(f"Refreshing template: {template}")

    result = refresh_template(
        template_ref=template,
        config_file=config_file,
        default_config=default_config,
        checkout=checkout,
        directory=directory,
    )

    if result['success']:
        click.echo()
        click.echo(f"Successfully refreshed template: {result['name']}")
        click.echo(f"Source: {result['source_url']}")
        click.echo(f"Type: {result['template_type']}")
        if result.get('checkout'):
            click.echo(f"Checkout: {result['checkout']}")
        if result.get('directory'):
            click.echo(f"Directory: {result['directory']}")
        click.echo(f"Path: {result['path']}")
    else:
        click.echo()
        click.echo(f"Failed to refresh template: {result['name']}", err=True)
        click.echo(f"Error: {result['error']}", err=True)
        sys.exit(1)


@click.command(context_settings={"help_option_names": ['-h', '--help']})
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
def main(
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
    # Commands that should work without arguments
    if list_installed:
        list_installed_templates(default_config, config_file)
        sys.exit(0)

    # Raising usage, after all commands that should work without args.
    if not template or template.lower() == 'help':
        click.echo(click.get_current_context().get_help())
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


if __name__ == "__main__":
    main()
