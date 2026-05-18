"""
cookiecutter.replay.
-------------------
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import TYPE_CHECKING, Any, NamedTuple

from cookiecutter.utils import make_sure_path_exists

if TYPE_CHECKING:
    from pathlib import Path


class ReplayIdentity(NamedTuple):
    """Identity information for a replay file.

    Encapsulates all information needed to uniquely identify a template
    instance and generate a collision-resistant replay filename.

    This is the only entry point for the replay module. All replay operations
    (dump/load) accept this identity object and handle all filename resolution
    (including legacy fallback) internally.
    """

    template: str
    repo_dir: str
    checkout: str | None = None
    directory: str | None = None

    @property
    def hash_input(self) -> str:
        """String used for generating the full identity hash.

        Covers ALL identity fields: template, repo_dir, checkout, directory.
        """
        return (
            f"template={self.template}|"
            f"repo_dir={self.repo_dir}|"
            f"checkout={self.checkout or ''}|"
            f"directory={self.directory or ''}"
        )

    @property
    def slug(self) -> str:
        """Human-readable slug for the template source.

        Priority:
        1. Git URL: extract 'owner-repo' from 'https://github.com/owner/repo'
        2. Local path: use basename
        3. Fallback: 'template'
        """
        template = self.template.rstrip('/\\')

        git_match = re.match(
            r'^https?://[^/]+/([^/]+)/([^/]+?)(?:\.git)?$', template
        )
        if git_match:
            owner, repo = git_match.groups()
            return f"{owner}-{repo}"

        ssh_match = re.match(r'^[^@]+@[^:]+:([^/]+)/([^/]+?)(?:\.git)?$', template)
        if ssh_match:
            owner, repo = ssh_match.groups()
            return f"{owner}-{repo}"

        basename = os.path.basename(template)
        if basename:
            return basename

        return 'template'


def _sanitize_slug(slug: str) -> str:
    """Sanitize a slug to be safe for use as a filename prefix."""
    slug = re.sub(r'[<>:"/\\|?*]', '-', slug)
    slug = re.sub(r'[-\s]+', '-', slug)
    slug = slug.strip('-.')
    if len(slug) > 40:
        slug = slug[:37] + '...'
    return slug or 'template'


def _generate_hash(identity: ReplayIdentity) -> str:
    """Generate a fixed-length (16 chars) hash covering ALL identity fields."""
    return hashlib.sha256(identity.hash_input.encode('utf-8')).hexdigest()[:16]


def _get_new_file_name(replay_dir: Path | str, identity: ReplayIdentity) -> str:
    """Get the new-style replay filename.

    Format: {sanitized_slug}-{16char_hash}.json

    The slug provides human-readability for debugging, while the 16-char hash
    ensures collision resistance across all identity dimensions (template,
    repo_dir, checkout, directory).
    """
    slug = _sanitize_slug(identity.slug)
    hash_str = _generate_hash(identity)
    file_name = f'{slug}-{hash_str}.json'
    return os.path.join(replay_dir, file_name)


def _get_legacy_file_name(replay_dir: Path | str, identity: ReplayIdentity) -> str:
    """Get the old-style replay filename (without hash).

    This is the legacy format that only uses the basename of the repo directory.
    Used for backwards compatibility when loading existing replay files.

    NOTE: Legacy files are NEVER written to, only read from for migration.
    """
    template_name = os.path.basename(os.path.abspath(identity.repo_dir))
    suffix = '.json' if not template_name.endswith('.json') else ''
    file_name = f'{template_name}{suffix}'
    return os.path.join(replay_dir, file_name)


def _resolve_replay_file_for_read(
    replay_dir: Path | str, identity: ReplayIdentity
) -> str:
    """Resolve which replay file to read from.

    Priority:
    1. New-style file (slug + hash) if it exists
    2. Legacy file (basename only) if it exists
    3. New-style file path (for error reporting when file doesn't exist)

    NOTE: This is ONLY for reading. Writing always goes to new-style file.
    """
    new_file = _get_new_file_name(replay_dir, identity)
    if os.path.exists(new_file):
        return new_file

    legacy_file = _get_legacy_file_name(replay_dir, identity)
    if os.path.exists(legacy_file):
        return legacy_file

    return new_file


def dump(
    replay_dir: Path | str,
    identity: ReplayIdentity,
    context: dict[str, Any],
) -> None:
    """Write json data to file.

    ALWAYS writes to the new-style filename (slug + 16-char hash).
    Legacy replay files are NEVER overwritten or modified.

    Migration path:
    - load() may read from legacy file
    - dump() always writes to new-style file
    - This creates the new file without touching the old one
    """
    make_sure_path_exists(replay_dir)

    if 'cookiecutter' not in context:
        msg = 'Context is required to contain a cookiecutter key'
        raise ValueError(msg)

    replay_file = _get_new_file_name(replay_dir, identity)

    with open(replay_file, 'w', encoding="utf-8") as outfile:
        json.dump(context, outfile, indent=2)


def load(
    replay_dir: Path | str,
    identity: ReplayIdentity,
) -> dict[str, Any]:
    """Read json data from file.

    Tries the new-style filename first, then falls back to the legacy
    filename if the new one doesn't exist.

    NOTE: This is read-only. Legacy files are never modified. Use dump()
    after load() to create a new-style copy if migration is desired.
    """
    replay_file = _resolve_replay_file_for_read(replay_dir, identity)

    with open(replay_file, encoding="utf-8") as infile:
        context: dict[str, Any] = json.load(infile)

    if 'cookiecutter' not in context:
        msg = 'Context is required to contain a cookiecutter key'
        raise ValueError(msg)

    return context
