"""
Runtime environment preparation for Cookiecutter.

This module provides a unified interface for preparing the Cookiecutter
runtime environment. All configuration loading, path expansion, directory
creation, and permission handling MUST go through RuntimeEnvironment.prepare().

Other modules (replay, vcs, zipfile) MUST NOT create directories directly.
They should assume directories are already prepared by the runtime.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cookiecutter.exceptions import (
    DirectoryCreationError,
    EnvironmentNotPreparedError,
    PathExpansionError,
    PermissionDeniedError,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = logging.getLogger(__name__)


def ensure_environment_prepared(path: Path | str, operation: str) -> None:
    """
    Ensure that a directory exists for a given operation.

    This is a helper function for modules that need to verify the runtime
    environment has been properly prepared. It checks if the given path
    exists and raises EnvironmentNotPreparedError if not.

    :param path: The directory path to check.
    :param operation: A description of the operation being performed.
    :raises EnvironmentNotPreparedError: If the directory doesn't exist.
    """
    path_obj = Path(path)
    if not path_obj.exists():
        msg = (
            f"Directory '{path}' does not exist. "
            f"RuntimeEnvironment.prepare() must be called before {operation}."
        )
        raise EnvironmentNotPreparedError(msg)
    if not path_obj.is_dir():
        msg = f"Path '{path}' exists but is not a directory. Cannot {operation}."
        raise EnvironmentNotPreparedError(msg)


def expand_path(path: str) -> str:
    """
    Expand both environment variables and user home in the given path.

    :param path: The path to expand. May contain ~ for user home and
        $ENV_VAR for environment variables.
    :return: The expanded absolute path.
    :raises PathExpansionError: If the path cannot be expanded.
    """
    try:
        return os.path.expanduser(os.path.expandvars(path))
    except Exception as e:
        raise PathExpansionError(path, e) from e


def ensure_directory(path: Path | str, mode: int = 0o755) -> Path:
    """
    Ensure that a directory exists, creating it if necessary.

    :param path: The directory path to ensure exists.
    :param mode: The permissions mode to use when creating directories.
    :return: The Path object of the ensured directory.
    :raises DirectoryCreationError: If the directory cannot be created.
    :raises PermissionDeniedError: If permission is denied.
    """
    path_obj = Path(path)

    if path_obj.exists():
        if not path_obj.is_dir():
            raise DirectoryCreationError(
                str(path),
                FileExistsError(f"Path exists but is not a directory: {path}"),
            )
        return path_obj

    try:
        path_obj.mkdir(parents=True, exist_ok=True, mode=mode)
    except PermissionError as e:
        raise PermissionDeniedError(str(path), "create directory") from e
    except OSError as e:
        raise DirectoryCreationError(str(path), e) from e
    else:
        logger.debug("Created directory: %s", path_obj)
        return path_obj


@dataclass
class RuntimeEnvironment:
    """
    Encapsulates the Cookiecutter runtime environment.

    This is the ONLY entry point for environment preparation. All configuration
    loading, path expansion, directory creation, and permission handling MUST
    go through the prepare() method.

    Usage::

        env = RuntimeEnvironment.prepare(
            config_file="~/.cookiecutterrc",
            default_config=False,
        )
        cookiecutters_dir = env.cookiecutters_dir
        replay_dir = env.replay_dir
    """

    config: dict[str, Any] = field(default_factory=dict)
    cookiecutters_dir: str = ""
    replay_dir: str = ""
    abbreviations: dict[str, str] = field(default_factory=dict)
    default_context: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def prepare(
        cls,
        config_file: str | None = None,
        default_config: bool | dict[str, Any] = False,
    ) -> RuntimeEnvironment:
        """
        Prepare the runtime environment.

        This is the ONLY entry point for environment preparation. It handles:
        - Loading and merging configuration
        - Expanding all paths in configuration
        - Creating required directories (cookiecutters_dir, replay_dir)
        - Handling permission errors and other exceptions

        :param config_file: Path to a user configuration file.
        :param default_config: If True, use default config only.
            If a dict, merge with defaults.
        :return: A fully prepared RuntimeEnvironment instance.
        :raises ConfigDoesNotExistException: If the config file doesn't exist.
        :raises InvalidConfiguration: If the config file is invalid.
        :raises DirectoryCreationError: If directories cannot be created.
        :raises PermissionDeniedError: If permission is denied.
        """
        from cookiecutter.config import get_user_config

        config = get_user_config(
            config_file=config_file,
            default_config=default_config,
        )

        return cls._prepare_from_config(config)

    @classmethod
    def _prepare_from_config(cls, config: Mapping[str, Any]) -> RuntimeEnvironment:
        """
        Create a RuntimeEnvironment from a config dict and ensure directories exist.

        Internal method - use prepare() instead.

        :param config: Configuration dictionary as returned by get_user_config.
        :return: A fully prepared RuntimeEnvironment instance.
        """
        config_dict = dict(config)

        if "replay_dir" in config_dict:
            config_dict["replay_dir"] = expand_path(config_dict["replay_dir"])

        if "cookiecutters_dir" in config_dict:
            config_dict["cookiecutters_dir"] = expand_path(
                config_dict["cookiecutters_dir"]
            )

        if config_dict.get("cookiecutters_dir"):
            ensure_directory(config_dict["cookiecutters_dir"])
        if config_dict.get("replay_dir"):
            ensure_directory(config_dict["replay_dir"])

        logger.debug("Runtime environment prepared successfully")

        return cls(
            config=config_dict,
            cookiecutters_dir=config_dict.get("cookiecutters_dir", ""),
            replay_dir=config_dict.get("replay_dir", ""),
            abbreviations=config_dict.get("abbreviations", {}),
            default_context=config_dict.get("default_context", {}),
        )

    def ensure_clone_dir(self, clone_to_dir: Path | str) -> Path:
        """
        Ensure a clone target directory exists.

        This is the ONLY allowed exception to the "no directory creation
        outside prepare()" rule, as clone directories are user-specified
        at runtime and may vary per invocation.

        :param clone_to_dir: The directory to use for cloning repositories.
        :return: The Path object of the ensured directory.
        """
        expanded = expand_path(str(clone_to_dir))
        return ensure_directory(expanded)

    def get(self, key: str, default: Any = None) -> Any:
        """Get a configuration value by key."""
        return self.config.get(key, default)

    def __getitem__(self, key: str) -> Any:
        """Get a configuration value using dict-style access."""
        return self.config[key]

    def __contains__(self, key: str) -> bool:
        """Check if a configuration key exists."""
        return key in self.config
