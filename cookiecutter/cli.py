"""Main `cookiecutter` CLI.

This module contains ONLY the CLI parameter declarations using Click.
All business logic is delegated to the EntryAdapter.

Architecture:
- cli.py: Click command and option declarations (preserves import chain for test mocking)
- entry.py: Parameter normalization, command dispatch, error handling
- main.py: Core generation logic
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

    from click import Context, Parameter


import click

from cookiecutter import __version__
from cookiecutter.entry import EntryAdapter, validate_extra_context, version_msg
from cookiecutter.invoker import CookieCutterCallInvoker
from cookiecutter.main import cookiecutter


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
@click.pass_context
def main(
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
    """Create a project from a Cookiecutter project template (TEMPLATE).

    Cookiecutter is free and open source software, developed and managed by
    volunteers. If you would like to help out or fund the project, please get
    in touch at https://github.com/cookiecutter/cookiecutter.
    """
    invoker = CookieCutterCallInvoker(cookiecutter)
    adapter = EntryAdapter(invoker)
    adapter.run_cli(
        ctx=ctx,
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


if __name__ == "__main__":
    main()
