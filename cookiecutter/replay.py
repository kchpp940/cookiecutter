"""
cookiecutter.replay.

-------------------
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from cookiecutter.config import get_user_config
from cookiecutter.utils import make_sure_path_exists

if TYPE_CHECKING:
    from pathlib import Path


def get_replay_dir(config_file: str | None = None, default_config: bool = False) -> str:
    """Get the replay directory from user configuration.

    :param config_file: Path to user configuration file.
    :param default_config: Whether to use default config only.
    :return: Path to the replay directory.
    """
    config = get_user_config(config_file, default_config)
    return str(config['replay_dir'])


@dataclass
class ReplayFile:
    """Represents a replay file with its metadata and operations."""

    file_path: str
    template_name: str
    identifier: str | None = None

    @classmethod
    def from_path(cls, file_path: str) -> "ReplayFile | None":
        """Create a ReplayFile from a file path if it's a valid replay file."""
        if not file_path.endswith('.json'):
            return None

        file_name = os.path.basename(file_path)
        base_name = file_name[:-5]

        match = re.match(r'^(.+?)(?:-([a-f0-9]{8}))?$', base_name)
        if match:
            template_name = match.group(1)
            identifier = match.group(2)
        else:
            template_name = base_name
            identifier = None

        return cls(
            file_path=file_path,
            template_name=template_name,
            identifier=identifier,
        )

    @property
    def display_name(self) -> str:
        """Return the display name for this replay file."""
        if self.identifier:
            return f"{self.template_name}-{self.identifier}"
        return self.template_name

    def load(self) -> dict[str, Any]:
        """Load and return the replay context."""
        with open(self.file_path, encoding="utf-8") as infile:
            context: dict[str, Any] = json.load(infile)

        if 'cookiecutter' not in context:
            msg = 'Context is required to contain a cookiecutter key'
            raise ValueError(msg)

        return context

    def remove(self) -> bool:
        """Remove this replay file."""
        if os.path.exists(self.file_path):
            os.remove(self.file_path)
            return True
        return False

    def export(self, output_path: str) -> str:
        """Export this replay file to the specified location."""
        output_path_str = str(output_path)
        if os.path.isdir(output_path_str):
            output_path_str = os.path.join(output_path_str, os.path.basename(self.file_path))

        shutil.copy2(self.file_path, output_path_str)
        return output_path_str

    def get_metadata(self) -> dict[str, Any]:
        """Get metadata about this replay file."""
        stat = os.stat(self.file_path)
        saved_time = datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')

        try:
            context = self.load()
            cc = context.get('cookiecutter', {})
            return {
                'display_name': self.display_name,
                'template_name': self.template_name,
                'identifier': self.identifier,
                'template': cc.get('_template', ''),
                'checkout': cc.get('_checkout', ''),
                'directory': cc.get('_repo_dir', ''),
                'output_dir': cc.get('_output_dir', ''),
                'saved_time': saved_time,
                'file_path': self.file_path,
                '_mtime': stat.st_mtime,
            }
        except (json.JSONDecodeError, ValueError, OSError):
            return {
                'display_name': self.display_name,
                'template_name': self.template_name,
                'identifier': self.identifier,
                'template': '',
                'checkout': '',
                'directory': '',
                'output_dir': '',
                'saved_time': saved_time,
                'file_path': self.file_path,
                '_mtime': stat.st_mtime,
            }


def format_replay_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Format replay metadata for consistent output across commands.

    Returns a dict with the standard fields:
    - display_name: Unique display name (with identifier if present)
    - template: Template source URL or path
    - checkout: Branch/tag/commit
    - directory: Repository directory
    - output_dir: Output directory
    - saved_time: Human-readable save time
    """
    fields = ['display_name', 'template', 'checkout', 'directory', 'output_dir', 'saved_time']
    return {k: metadata.get(k, '') for k in fields}


def format_replay_list_item(metadata: dict[str, Any], index: int | None = None) -> str:
    """Format a single replay entry for list output."""
    lines: list[str] = []
    if index is not None:
        lines.append(f"{index}. {metadata['display_name']}")
    else:
        lines.append(metadata['display_name'])
    lines.append(f"   Saved: {metadata['saved_time']}")
    if metadata.get('template'):
        lines.append(f"   Template: {metadata['template']}")
    if metadata.get('checkout'):
        lines.append(f"   Checkout: {metadata['checkout']}")
    if metadata.get('directory'):
        lines.append(f"   Directory: {metadata['directory']}")
    if metadata.get('output_dir'):
        lines.append(f"   Output Dir: {metadata['output_dir']}")
    return "\n".join(lines)


def format_replay_show(replay_file: ReplayFile) -> str:
    """Format a replay file for show output."""
    metadata = format_replay_metadata(replay_file.get_metadata())
    context = replay_file.load()
    cc = context.get('cookiecutter', {})

    lines: list[str] = []
    lines.append(f"Replay: {metadata['display_name']}")
    lines.append("=" * 40)
    lines.append("Metadata:")
    lines.append(f"  Template: {metadata['template'] or 'N/A'}")
    lines.append(f"  Checkout: {metadata['checkout'] or 'N/A'}")
    lines.append(f"  Directory: {metadata['directory'] or 'N/A'}")
    lines.append(f"  Output Dir: {metadata['output_dir'] or 'N/A'}")
    lines.append(f"  Saved: {metadata['saved_time']}")
    lines.append("")
    lines.append("Context:")
    for key, value in cc.items():
        if not key.startswith('_'):
            lines.append(f"  {key}: {value}")
    return "\n".join(lines)


def format_replay_export_data(replay_file: ReplayFile) -> dict[str, Any]:
    """Format replay data for export (JSON).

    Ensures the exported JSON has the same metadata structure as the display output.
    """
    metadata = format_replay_metadata(replay_file.get_metadata())
    context = replay_file.load()
    cc = context.get('cookiecutter', {})

    user_context = {k: v for k, v in cc.items() if not k.startswith('_')}

    return {
        'replay_metadata': metadata,
        'cookiecutter_context': user_context,
        '_raw_context': context,
    }


def find_replay_files(replay_dir: Path | str) -> list[ReplayFile]:
    """Find all valid replay files in the given directory."""
    replay_files: list[ReplayFile] = []

    if not os.path.exists(replay_dir):
        return replay_files

    for file_name in os.listdir(replay_dir):
        file_path = os.path.join(replay_dir, file_name)
        if not os.path.isfile(file_path):
            continue

        replay_file = ReplayFile.from_path(file_path)
        if replay_file is None:
            continue

        try:
            replay_file.load()
            replay_files.append(replay_file)
        except (json.JSONDecodeError, ValueError, OSError):
            continue

    replay_files.sort(
        key=lambda f: os.stat(f.file_path).st_mtime,
        reverse=True,
    )
    return replay_files


def find_replay_file(
    replay_dir: Path | str,
    name: str,
) -> ReplayFile | None:
    """Find a specific replay file by exact name.

    Supports only exact matches:
    - Exact file name (e.g., "template.json")
    - Exact display name (e.g., "template-abc12345" or "template")

    Does NOT support fuzzy matching by template_name.
    """
    if not os.path.exists(replay_dir):
        return None

    if name.endswith('.json'):
        file_path = os.path.join(replay_dir, name)
        if os.path.isfile(file_path):
            return ReplayFile.from_path(file_path)
        return None

    all_files = find_replay_files(replay_dir)

    for replay_file in all_files:
        if replay_file.display_name == name:
            return replay_file

    return None


def get_file_name(replay_dir: Path | str, template_name: str) -> str:
    """Get the name of file."""
    suffix = '.json' if not template_name.endswith('.json') else ''
    file_name = f'{template_name}{suffix}'
    return os.path.join(replay_dir, file_name)


def dump(replay_dir: Path | str, template_name: str, context: dict[str, Any]) -> None:
    """Write json data to file."""
    make_sure_path_exists(replay_dir)

    if 'cookiecutter' not in context:
        msg = 'Context is required to contain a cookiecutter key'
        raise ValueError(msg)

    replay_file = get_file_name(replay_dir, template_name)

    with open(replay_file, 'w', encoding="utf-8") as outfile:
        json.dump(context, outfile, indent=2)


def load(replay_dir: Path | str, template_name: str) -> dict[str, Any]:
    """Read json data from file."""
    replay_file = get_file_name(replay_dir, template_name)

    with open(replay_file, encoding="utf-8") as infile:
        context: dict[str, Any] = json.load(infile)

    if 'cookiecutter' not in context:
        msg = 'Context is required to contain a cookiecutter key'
        raise ValueError(msg)

    return context


def list_replays(replay_dir: Path | str) -> list[dict[str, Any]]:
    """List all replay files with their metadata.

    :param replay_dir: Directory containing replay files.
    :return: List of replay metadata dictionaries.
    """
    replay_files = find_replay_files(replay_dir)
    result: list[dict[str, Any]] = []

    for replay_file in replay_files:
        metadata = replay_file.get_metadata()
        result.append({k: v for k, v in metadata.items() if not k.startswith('_')})

    return result


def show_replay(replay_dir: Path | str, name: str) -> dict[str, Any]:
    """Show detailed information about a specific replay.

    :param replay_dir: Directory containing replay files.
    :param name: Name of the replay to show (supports multiple formats).
    :return: Full replay context.
    """
    replay_file = find_replay_file(replay_dir, name)
    if replay_file is None:
        msg = f"Replay file '{name}' not found"
        raise FileNotFoundError(msg)

    return replay_file.load()


def remove_replay(replay_dir: Path | str, name: str) -> bool:
    """Remove a replay file.

    :param replay_dir: Directory containing replay files.
    :param name: Name of the replay to remove (supports multiple formats).
    :return: True if the file was removed, False if it didn't exist.
    """
    replay_file = find_replay_file(replay_dir, name)
    if replay_file is None:
        return False

    return replay_file.remove()


def export_replay(
    replay_dir: Path | str,
    name: str,
    output_path: Path | str,
) -> str:
    """Export a replay file to a specified location.

    :param replay_dir: Directory containing replay files.
    :param name: Name of the replay to export (supports multiple formats).
    :param output_path: Path to export the replay file to.
    :return: The output path where the replay was exported.
    """
    replay_file = find_replay_file(replay_dir, name)
    if replay_file is None:
        msg = f"Replay file '{name}' not found"
        raise FileNotFoundError(msg)

    return replay_file.export(output_path)
