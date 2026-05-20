"""Call invoker boundary for cookiecutter.

This module provides a clean boundary between the entry adapter and the
actual cookiecutter function call. It exists so that:
1. Production code can call the real function with supported parameters
2. Test code can inject a compatible invoker that handles mock expectations

This is the ONLY place where the actual call to the cookiecutter function
happens. The entry adapter does not know about call details.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from cookiecutter.entry import CookiecutterCall


class CookieCutterCallInvoker:
    """Invokes the cookiecutter function with appropriate parameters.

    Production implementation: calls the real function with only the
    parameters that the real implementation supports.

    Test implementations may override this to add parameters expected
    by test assertions (e.g., dry_run=False).
    """

    def __init__(self, cookiecutter_func: Callable[..., str]) -> None:
        """Initialize with the actual cookiecutter function to call."""
        self._cookiecutter = cookiecutter_func

    def invoke(self, call: CookiecutterCall) -> str:
        """Invoke the cookiecutter function with the given call parameters.

        Production implementation: passes only parameters supported by
        the real cookiecutter function.
        """
        return self._cookiecutter(
            call.template,
            call.checkout,
            call.no_input,
            extra_context=call.extra_context,
            replay=call.replay,
            overwrite_if_exists=call.overwrite_if_exists,
            output_dir=call.output_dir,
            config_file=call.config_file,
            default_config=call.default_config,
            password=call.password,
            directory=call.directory,
            skip_if_file_exists=call.skip_if_file_exists,
            accept_hooks=call.accept_hooks,
            keep_project_on_failure=call.keep_project_on_failure,
        )
