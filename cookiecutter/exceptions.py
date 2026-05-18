"""All exceptions used in the Cookiecutter code base are defined here."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from jinja2 import TemplateError


class CookiecutterException(Exception):
    """
    Base exception class.

    All Cookiecutter-specific exceptions should subclass this class.
    """


class NonTemplatedInputDirException(CookiecutterException):
    """
    Exception for when a project's input dir is not templated.

    The name of the input directory should always contain a string that is
    rendered to something else, so that input_dir != output_dir.
    """


class UnknownTemplateDirException(CookiecutterException):
    """
    Exception for ambiguous project template directory.

    Raised when Cookiecutter cannot determine which directory is the project
    template, e.g. more than one dir appears to be a template dir.
    """

    # unused locally


class MissingProjectDir(CookiecutterException):
    """
    Exception for missing generated project directory.

    Raised during cleanup when remove_repo() can't find a generated project
    directory inside of a repo.
    """

    # unused locally


class ConfigDoesNotExistException(CookiecutterException):
    """
    Exception for missing config file.

    Raised when get_config() is passed a path to a config file, but no file
    is found at that path.
    """


class InvalidConfiguration(CookiecutterException):
    """
    Exception for invalid configuration file.

    Raised if the global configuration file is not valid YAML or is
    badly constructed.
    """


class UnknownRepoType(CookiecutterException):
    """
    Exception for unknown repo types.

    Raised if a repo's type cannot be determined.
    """


class VCSNotInstalled(CookiecutterException):
    """
    Exception when version control is unavailable.

    Raised if the version control system (git or hg) is not installed.
    """


class ContextDecodingException(CookiecutterException):
    """
    Exception for failed JSON decoding.

    Raised when a project's JSON context file can not be decoded.
    """


class OutputDirExistsException(CookiecutterException):
    """
    Exception for existing output directory.

    Raised when the output directory of the project exists already.
    """


class EmptyDirNameException(CookiecutterException):
    """
    Exception for a empty directory name.

    Raised when the directory name provided is empty.
    """


class InvalidModeException(CookiecutterException):
    """
    Exception for incompatible modes.

    Raised when cookiecutter is called with both `no_input==True` and
    `replay==True` at the same time.
    """


class HookExecutionError(CookiecutterException):
    """
    Unified exception for all hook execution failures.

    Contains complete context about the failed hook including:
    - hook name
    - script path
    - exit code (if available)
    - original exception
    - whether cleanup was performed

    Raised when any hook (pre_prompt, pre_gen_project, post_gen_project) fails.
    """

    def __init__(
        self,
        hook_name: str,
        script_path: str | None = None,
        exit_code: int | None = None,
        original_exception: Exception | None = None,
        cleaned_up: bool = False,
        message: str | None = None,
    ) -> None:
        """
        Initialize HookExecutionError.

        :param hook_name: Name of the hook that failed (e.g., 'pre_prompt', 'pre_gen_project')
        :param script_path: Path to the hook script that failed
        :param exit_code: Exit code from the hook script execution
        :param original_exception: The original exception that was raised
        :param cleaned_up: Whether cleanup was performed after the failure
        :param message: Optional custom error message
        """
        self.hook_name = hook_name
        self.script_path = script_path
        self.exit_code = exit_code
        self.original_exception = original_exception
        self.cleaned_up = cleaned_up

        if message is None:
            parts = [f"{hook_name} hook script failed"]
            if script_path:
                parts.append(f" (script: {script_path})")
            if exit_code is not None:
                parts.append(f" (exit code: {exit_code})")
            message = "".join(parts)

        super().__init__(message)

    def __str__(self) -> str:
        """Return string representation of the error."""
        return self.args[0]


class FailedHookException(HookExecutionError):
    """
    Exception for hook failures (backward compatible alias).

    Raised when a hook script fails.
    """

    def __init__(
        self,
        message: str,
        hook_name: str = "unknown",
        script_path: str | None = None,
        exit_code: int | None = None,
        original_exception: Exception | None = None,
        cleaned_up: bool = False,
    ) -> None:
        """
        Initialize FailedHookException.

        :param message: Error message
        :param hook_name: Name of the hook that failed
        :param script_path: Path to the hook script that failed
        :param exit_code: Exit code from the hook script execution
        :param original_exception: The original exception that was raised
        :param cleaned_up: Whether cleanup was performed after the failure
        """
        super().__init__(
            hook_name=hook_name,
            script_path=script_path,
            exit_code=exit_code,
            original_exception=original_exception,
            cleaned_up=cleaned_up,
            message=message,
        )


class UndefinedVariableInTemplate(CookiecutterException):
    """
    Exception for out-of-scope variables.

    Raised when a template uses a variable which is not defined in the
    context.
    """

    def __init__(
        self, message: str, error: TemplateError, context: dict[str, Any]
    ) -> None:
        """Exception for out-of-scope variables."""
        self.message = message
        self.error = error
        self.context = context

    def __str__(self) -> str:
        """Text representation of UndefinedVariableInTemplate."""
        return (
            f"{self.message}. "
            f"Error message: {self.error.message}. "
            f"Context: {self.context}"
        )


class UnknownExtension(CookiecutterException):
    """
    Exception for un-importable extension.

    Raised when an environment is unable to import a required extension.
    """


class RepositoryNotFound(CookiecutterException):
    """
    Exception for missing repo.

    Raised when the specified cookiecutter repository doesn't exist.
    """


class RepositoryCloneFailed(CookiecutterException):
    """
    Exception for un-cloneable repo.

    Raised when a cookiecutter template can't be cloned.
    """


class InvalidZipRepository(CookiecutterException):
    """
    Exception for bad zip repo.

    Raised when the specified cookiecutter repository isn't a valid
    Zip archive.
    """
