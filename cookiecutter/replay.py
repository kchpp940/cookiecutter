"""
cookiecutter.replay.

-------------------
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any

from cookiecutter.utils import make_sure_path_exists

if TYPE_CHECKING:
    from pathlib import Path

    from cookiecutter.context import Context


def get_file_name(replay_dir: Path | str, template_name: str) -> str:
    """Get the name of file."""
    suffix = '.json' if not template_name.endswith('.json') else ''
    file_name = f'{template_name}{suffix}'
    return os.path.join(replay_dir, file_name)


def dump(
    replay_dir: Path | str,
    template_name: str,
    context: dict[str, Any] | Context,
) -> None:
    """Write json data to file.

    :param replay_dir: Directory to save the replay file.
    :param template_name: Name of the template.
    :param context: Either a legacy context dict or a Context instance.
    """
    from cookiecutter.context import Context

    make_sure_path_exists(replay_dir)

    if isinstance(context, Context):
        context_dict = context.to_replay_dict()
    else:
        if 'cookiecutter' not in context:
            msg = 'Context is required to contain a cookiecutter key'
            raise ValueError(msg)
        context_dict = context

    replay_file = get_file_name(replay_dir, template_name)

    with open(replay_file, 'w', encoding="utf-8") as outfile:
        json.dump(context_dict, outfile, indent=2)


def load(replay_dir: Path | str, template_name: str) -> dict[str, Any]:
    """Read json data from file."""
    replay_file = get_file_name(replay_dir, template_name)

    with open(replay_file, encoding="utf-8") as infile:
        context: dict[str, Any] = json.load(infile)

    if 'cookiecutter' not in context:
        msg = 'Context is required to contain a cookiecutter key'
        raise ValueError(msg)

    return context
