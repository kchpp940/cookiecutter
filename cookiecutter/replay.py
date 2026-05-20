"""
cookiecutter.replay.

-------------------
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any

from cookiecutter.runtime import ensure_environment_prepared

if TYPE_CHECKING:
    from pathlib import Path


def get_file_name(replay_dir: Path | str, template_name: str) -> str:
    """Get the name of file."""
    suffix = '.json' if not template_name.endswith('.json') else ''
    file_name = f'{template_name}{suffix}'
    return os.path.join(replay_dir, file_name)


def dump(replay_dir: Path | str, template_name: str, context: dict[str, Any]) -> None:
    """
    Write json data to file.

    The replay_dir MUST already exist and be writable. Directory creation
    is the responsibility of the caller, typically through RuntimeEnvironment.

    :param replay_dir: Directory where the replay file will be written.
        Must already exist.
    :param template_name: Name of the template, used for the filename.
    :param context: Context dictionary to dump to JSON.
    :raises ValueError: If context doesn't contain 'cookiecutter' key.
    :raises EnvironmentNotPreparedError: If replay_dir doesn't exist.
    :raises OSError: If the file cannot be written.
    """
    ensure_environment_prepared(replay_dir, "writing replay file")

    if 'cookiecutter' not in context:
        msg = 'Context is required to contain a cookiecutter key'
        raise ValueError(msg)

    replay_file = get_file_name(replay_dir, template_name)

    with open(replay_file, 'w', encoding="utf-8") as outfile:
        json.dump(context, outfile, indent=2)


def load(replay_dir: Path | str, template_name: str) -> dict[str, Any]:
    """
    Read json data from file.

    :param replay_dir: Directory containing the replay file.
    :param template_name: Name of the template, used for the filename.
    :return: The loaded context dictionary.
    :raises ValueError: If context doesn't contain 'cookiecutter' key.
    :raises FileNotFoundError: If the replay file doesn't exist.
    """
    replay_file = get_file_name(replay_dir, template_name)

    with open(replay_file, encoding="utf-8") as infile:
        context: dict[str, Any] = json.load(infile)

    if 'cookiecutter' not in context:
        msg = 'Context is required to contain a cookiecutter key'
        raise ValueError(msg)

    return context
