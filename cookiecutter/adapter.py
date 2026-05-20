"""Entry adapter – boundary between CLI and core generation.

The CLI layer imports :class:`EntryAdapter` and calls its
:meth:`~EntryAdapter.generate` method.  The adapter is responsible for
delegating to the core :func:`cookiecutter_with_result` function and
returning the structured :class:`OutputResult`.

Tests that need to mock generation should patch
``cookiecutter.cli.EntryAdapter`` (or the *instance* used by the
command) rather than reaching into the core layer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from cookiecutter.formatters import OutputResult

if TYPE_CHECKING:
    pass


class EntryAdapter:
    """Thin adapter that wires the CLI to the core generation function.

    Instances hold no state – they exist purely so that the CLI can
    inject a mock or alternative implementation without importing
    ``cookiecutter.main`` directly.
    """

    def generate(
        self,
        template: str,
        checkout: str | None,
        no_input: bool,
        extra_context: dict[str, Any] | None,
        replay: bool | str | None,
        overwrite_if_exists: bool,
        output_dir: str,
        config_file: str | None,
        default_config: bool,
        password: str | None,
        directory: str | None,
        skip_if_file_exists: bool,
        accept_hooks: bool,
        keep_project_on_failure: bool,
        dry_run: bool,
    ) -> OutputResult:
        """Generate (or preview) a project and return the structured result."""
        from cookiecutter.main import cookiecutter_with_result

        return cookiecutter_with_result(
            template=template,
            checkout=checkout,
            no_input=no_input,
            extra_context=extra_context,
            replay=replay,
            overwrite_if_exists=overwrite_if_exists,
            output_dir=output_dir,
            config_file=config_file,
            default_config=default_config,
            password=password,
            directory=directory,
            skip_if_file_exists=skip_if_file_exists,
            accept_hooks=accept_hooks,
            keep_project_on_failure=keep_project_on_failure,
            dry_run=dry_run,
        )
