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


class FailedHookException(CookiecutterException):
    """
    Exception for hook failures.

    Raised when a hook script fails.
    """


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


class DirectoryCreationError(CookiecutterException):
    """
    Exception for directory creation failures.

    Raised when Cookiecutter is unable to create required directories,
    such as cache directories or replay directories.
    """

    def __init__(self, path: str, original_error: Exception | None = None) -> None:
        """Initialize directory creation error."""
        self.path = path
        self.original_error = original_error
        msg = f"Unable to create directory at {path}"
        if original_error:
            msg += f": {original_error}"
        super().__init__(msg)


class PathExpansionError(CookiecutterException):
    """
    Exception for path expansion failures.

    Raised when a path containing user home (~) or environment variables
    cannot be expanded properly.
    """

    def __init__(self, path: str, original_error: Exception | None = None) -> None:
        """Initialize path expansion error."""
        self.path = path
        self.original_error = original_error
        msg = f"Unable to expand path: {path}"
        if original_error:
            msg += f": {original_error}"
        super().__init__(msg)


class PermissionDeniedError(CookiecutterException):
    """
    Exception for permission denied errors.

    Raised when Cookiecutter lacks the necessary permissions to access
    or modify a file or directory.
    """

    def __init__(self, path: str, operation: str = "access") -> None:
        """Initialize permission denied error."""
        self.path = path
        self.operation = operation
        msg = f"Permission denied when trying to {operation} {path}"
        super().__init__(msg)


class EnvironmentNotPreparedError(CookiecutterException):
    """
    Exception raised when the runtime environment is not properly prepared.

    Raised when attempting to use functionality that requires the runtime
    environment to be prepared via RuntimeEnvironment.prepare(), but the
    environment has not been prepared or required directories are missing.
    """

    def __init__(self, message: str | None = None) -> None:
        """Initialize environment not prepared error."""
        if message is None:
            message = (
                "Runtime environment not prepared. "
                "Call RuntimeEnvironment.prepare() before using this function."
            )
        super().__init__(message)
