"""Cookiecutter cache management module."""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Any

from cookiecutter.config import get_user_config
from cookiecutter.exceptions import AmbiguousCacheIdentity, InvalidCacheIndex
from cookiecutter.repository import is_repo_url, is_zip_file
from cookiecutter.utils import make_sure_path_exists, rmtree


CACHE_INDEX_FILENAME = 'cache_index.json'
DEFAULT_CACHE_EXPIRY_DAYS = 30
CACHE_INDEX_VERSION = 4


@dataclass(frozen=True)
class CacheIdentity:
    """Complete and unique identity for a cached template.

    This is the ONLY way to identify a cache entry. All fields together
    form a unique identity - changing any field produces a different identity.

    Fields:
        template_type: 'git', 'zip', or 'local'
        source_url: Fully resolved source URL (after abbreviation expansion)
        original_ref: Original reference as provided by the user (before expansion)
        checkout: Branch, tag, or commit (None for default/zip/local)
        directory: Subdirectory within repo where cookiecutter.json lives (None if root)
    """

    template_type: str
    source_url: str
    original_ref: str
    checkout: str | None = None
    directory: str | None = None

    def compute_hash(self) -> str:
        """Compute the unique identity hash from all fields.

        :return: A 16-character hex identity hash.
        """
        def _normalize_url(url: str) -> str:
            url = url.rstrip('/')
            if url.endswith('.git'):
                url = url[:-4]
            return url.lower()

        identity_parts = [
            f'type:{self.template_type}',
            f'url:{_normalize_url(self.source_url)}',
            f'ref:{self.original_ref}',
        ]

        if self.checkout:
            identity_parts.append(f'checkout:{self.checkout}')
        if self.directory:
            identity_parts.append(f'directory:{self.directory}')

        identity_string = '|'.join(identity_parts)
        return hashlib.sha256(identity_string.encode('utf-8')).hexdigest()[:16]


@dataclass
class CacheEntry:
    """A single cache entry with complete identity information.

    This dataclass represents a cached template with all fields needed
    to uniquely identify it and prevent collisions between different templates
    that share the same repo but different branches/directories.
    """

    identity_hash: str
    template_name: str
    identity: CacheIdentity
    cached_path: str
    cached_at: int = 0
    last_used: int = 0
    size_bytes: int = 0

    @classmethod
    def create(
        cls,
        identity: CacheIdentity,
        cache_dir: str,
        template_name: str,
    ) -> 'CacheEntry':
        """Create a new CacheEntry with computed identity.

        :param identity: The complete CacheIdentity object.
        :param cache_dir: Path to cache directory.
        :param template_name: Name of the cached directory.
        :return: A new CacheEntry instance.
        """
        identity_hash = identity.compute_hash()
        cached_path = os.path.join(cache_dir, template_name)
        size = _get_dir_size(cached_path) if os.path.exists(cached_path) else 0
        now = int(time.time())

        return cls(
            identity_hash=identity_hash,
            template_name=template_name,
            identity=identity,
            cached_path=cached_path,
            cached_at=now,
            last_used=now,
            size_bytes=size,
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert entry to dictionary for serialization.
        :return: Dictionary representation.
        """
        data = asdict(self)
        data['identity'] = asdict(self.identity)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'CacheEntry':
        """Create entry from dictionary.

        :param data: Dictionary from index file.
        :return: CacheEntry instance.
        """
        identity_data = data.pop('identity')
        identity = CacheIdentity(**identity_data)
        return cls(identity=identity, **data)


def _get_cache_dir(config_file: str | None = None, default_config: bool = False) -> str:
    """Get the cache directory path from config.

    :param config_file: Path to user config file.
    :param default_config: Whether to use default config.
    :return: Path to cache directory.
    """
    config = get_user_config(config_file, default_config)
    return config['cookiecutters_dir']


def _get_index_path(cache_dir: str) -> str:
    """Get the path to the cache index file.

    :param cache_dir: Path to cache directory.
    :return: Path to cache index file.
    """
    return os.path.join(cache_dir, CACHE_INDEX_FILENAME)


def _load_index(cache_dir: str) -> dict[str, Any]:
    """Load the cache index from file.

    :param cache_dir: Path to cache directory.
    :return: Cache index dictionary.
    :raises InvalidCacheIndex: If index file is invalid.
    """
    index_path = _get_index_path(cache_dir)
    if not os.path.exists(index_path):
        return {'version': CACHE_INDEX_VERSION, 'templates': {}}

    try:
        with open(index_path, encoding='utf-8') as f:
            index = json.load(f)
        if 'version' not in index or 'templates' not in index:
            raise InvalidCacheIndex('Cache index is missing required fields')
        return index
    except (json.JSONDecodeError, OSError) as e:
        raise InvalidCacheIndex(f'Failed to load cache index: {e}') from e


def _save_index(cache_dir: str, index: dict[str, Any]) -> None:
    """Save the cache index to file.

    :param cache_dir: Path to cache directory.
    :param index: Cache index dictionary.
    """
    make_sure_path_exists(cache_dir)
    index_path = _get_index_path(cache_dir)
    with open(index_path, 'w', encoding='utf-8') as f:
        json.dump(index, f, indent=2, sort_keys=True)


def _get_dir_size(path: str) -> int:
    """Calculate the total size of a directory in bytes.

    :param path: Path to directory.
    :return: Total size in bytes.
    """
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for filename in filenames:
            filepath = os.path.join(dirpath, filename)
            if os.path.exists(filepath):
                total += os.path.getsize(filepath)
    return total


def _format_size(size_bytes: int) -> str:
    """Format size in bytes to human-readable string.

    :param size_bytes: Size in bytes.
    :return: Human-readable size string.
    """
    if size_bytes < 1024:
        return f'{size_bytes} B'
    if size_bytes < 1024 ** 2:
        return f'{size_bytes / 1024:.1f} KB'
    if size_bytes < 1024 ** 3:
        return f'{size_bytes / (1024 ** 2):.1f} MB'
    return f'{size_bytes / (1024 ** 3):.1f} GB'


def _normalize_url(url: str) -> str:
    """Normalize a URL for comparison purposes.

    :param url: URL to normalize.
    :return: Normalized URL.
    """
    url = url.rstrip('/')
    if url.endswith('.git'):
        url = url[:-4]
    return url.lower()


def _resolve_identity_hashes(
    refs: list[str],
    cache_dir: str,
) -> list[str]:
    """Resolve a list of identity references to full identity hashes.

    Supports both full identity hashes and short prefixes. Short prefixes
    must uniquely match exactly one entry.

    :param refs: List of identity references (full hash or short prefix).
    :param cache_dir: Path to cache directory.
    :return: List of resolved full identity hashes.
    :raises AmbiguousCacheIdentity: If a short prefix matches multiple entries.
    :raises ValueError: If a reference doesn't match any entry.
    """
    index = _load_index(cache_dir)
    all_hashes = list(index['templates'].keys())

    resolved: list[str] = []
    for ref in refs:
        if ref in all_hashes:
            resolved.append(ref)
            continue

        matches = [h for h in all_hashes if h.startswith(ref)]

        if len(matches) == 0:
            raise ValueError(f"No cache entry found matching '{ref}'")
        elif len(matches) > 1:
            matching_entries = [
                CacheEntry.from_dict(index['templates'][h]) for h in matches
            ]
            raise AmbiguousCacheIdentity(ref, matching_entries)
        else:
            resolved.append(matches[0])

    return resolved


def add_to_cache_index(
    identity: CacheIdentity,
    cache_dir: str,
    template_name: str,
) -> str:
    """Add or update a template in the cache index.

    This is the unified entry point for cache indexing, called from
    repository.py for all template types (git, zip, local).

    :param identity: The complete CacheIdentity object.
    :param cache_dir: Path to cache directory.
    :param template_name: Name of the cached template directory.
    :return: The identity hash of the cache entry.
    """
    index = _load_index(cache_dir)

    entry = CacheEntry.create(
        identity=identity,
        cache_dir=cache_dir,
        template_name=template_name,
    )

    index['templates'][entry.identity_hash] = entry.to_dict()

    _save_index(cache_dir, index)
    return entry.identity_hash


def find_entries_by_ref(
    ref: str,
    cache_dir: str,
    abbreviations: dict[str, str] | None = None,
    checkout: str | None = None,
    directory: str | None = None,
) -> list[CacheEntry]:
    """Find all cache entries matching a reference with optional identity filtering.

    This returns ALL matches - callers must decide how to handle multiple results.
    If checkout or directory are provided, only matching entries are returned.

    :param ref: The reference to look up (name, URL, abbreviation, or identity hash).
    :param cache_dir: Path to cache directory.
    :param abbreviations: Dictionary of abbreviations to expand.
    :param checkout: Optional checkout to filter by.
    :param directory: Optional directory to filter by.
    :return: List of matching CacheEntry objects (empty if none found).
    """
    from cookiecutter.repository import expand_abbreviations

    index = _load_index(cache_dir)

    matches: list[CacheEntry] = []
    for entry_hash, entry_data in index['templates'].items():
        entry = CacheEntry.from_dict(entry_data)

        if entry.identity_hash == ref:
            matches.append(entry)
            continue

        if checkout and entry.identity.checkout != checkout:
            continue
        if directory and entry.identity.directory != directory:
            continue

        if entry.template_name == ref:
            matches.append(entry)
        elif entry.identity.original_ref == ref:
            matches.append(entry)
        elif entry.identity.source_url:
            if _normalize_url(entry.identity.source_url) == _normalize_url(ref):
                matches.append(entry)
            elif abbreviations:
                expanded = expand_abbreviations(ref, abbreviations)
                if _normalize_url(entry.identity.source_url) == _normalize_url(expanded):
                    matches.append(entry)

    return matches


def find_entry_by_identity(
    identity: CacheIdentity,
    cache_dir: str,
) -> CacheEntry | None:
    """Find a cache entry by its exact CacheIdentity.

    This is the most precise lookup method - only exact identity matches.

    :param identity: The exact CacheIdentity to look up.
    :param cache_dir: Path to cache directory.
    :return: The CacheEntry if found, None otherwise.
    """
    identity_hash = identity.compute_hash()
    index = _load_index(cache_dir)

    if identity_hash in index['templates']:
        return CacheEntry.from_dict(index['templates'][identity_hash])
    return None


def find_entries_by_template_name(
    template_name: str,
    cache_dir: str,
) -> list[CacheEntry]:
    """Find all cache entries that share the same template directory name.

    This is useful for operations that need to find all variants
    (different branches, directories) of a cached repository.

    :param template_name: Name of the template directory.
    :param cache_dir: Path to cache directory.
    :return: List of CacheEntry objects.
    """
    index = _load_index(cache_dir)
    entries = []
    for entry_data in index['templates'].values():
        entry = CacheEntry.from_dict(entry_data)
        if entry.template_name == template_name:
            entries.append(entry)
    return entries


def update_last_used(cache_dir: str, identity_hash: str) -> None:
    """Update the last_used timestamp for a cached template.

    :param cache_dir: Path to cache directory.
    :param identity_hash: Identity hash of the cache entry.
    """
    index = _load_index(cache_dir)
    if identity_hash in index['templates']:
        index['templates'][identity_hash]['last_used'] = int(time.time())
        _save_index(cache_dir, index)


def update_last_used_by_identity(
    cache_dir: str,
    identity: CacheIdentity,
) -> None:
    """Update the last_used timestamp using CacheIdentity.

    This is the preferred method when the identity is available.

    :param cache_dir: Path to cache directory.
    :param identity: The CacheIdentity of the entry to update.
    """
    identity_hash = identity.compute_hash()
    update_last_used(cache_dir, identity_hash)


def update_last_used_by_path(
    cache_dir: str,
    repo_path: str,
    checkout: str | None = None,
    directory: str | None = None,
) -> None:
    """Update the last_used timestamp for a cached template by its path.

    This is used by main.py when the identity is not directly available.
    If multiple entries share the same path, checkout and directory are used
    to disambiguate.

    :param cache_dir: Path to cache directory.
    :param repo_path: Full path to the repository directory.
    :param checkout: Optional checkout for disambiguation.
    :param directory: Optional directory for disambiguation.
    """
    template_name = os.path.basename(os.path.normpath(repo_path))
    entries = find_entries_by_template_name(template_name, cache_dir)

    if not entries:
        return

    if len(entries) == 1:
        update_last_used(cache_dir, entries[0].identity_hash)
        return

    matched = None
    for entry in entries:
        if checkout and entry.identity.checkout == checkout:
            matched = entry
            break
        if directory and entry.identity.directory == directory:
            matched = entry
            break

    if matched:
        update_last_used(cache_dir, matched.identity_hash)
    else:
        most_recent = max(entries, key=lambda e: e.last_used)
        update_last_used(cache_dir, most_recent.identity_hash)


def list_templates(
    config_file: str | None = None,
    default_config: bool = False,
) -> list[dict[str, Any]]:
    """List all cached templates with their metadata.

    :param config_file: Path to user config file.
    :param default_config: Whether to use default config.
    :return: List of cached template metadata dictionaries.
    """
    cache_dir = _get_cache_dir(config_file, default_config)
    index = _load_index(cache_dir)

    templates = []
    indexed_names = set()

    for entry_hash, entry_data in index['templates'].items():
        entry = CacheEntry.from_dict(entry_data)
        exists = os.path.exists(entry.cached_path)

        if exists and entry.size_bytes == 0:
            entry.size_bytes = _get_dir_size(entry.cached_path)
            index['templates'][entry_hash]['size_bytes'] = entry.size_bytes
            _save_index(cache_dir, index)

        template_info = {
            'id': entry.identity_hash,
            'name': entry.template_name,
            'source_url': entry.identity.source_url,
            'original_ref': entry.identity.original_ref,
            'template_type': entry.identity.template_type,
            'checkout': entry.identity.checkout or 'N/A',
            'directory': entry.identity.directory or 'N/A',
            'cached_at': datetime.fromtimestamp(entry.cached_at),
            'last_used': datetime.fromtimestamp(entry.last_used),
            'size_bytes': entry.size_bytes,
            'size_human': _format_size(entry.size_bytes),
            'exists': exists,
            'path': entry.cached_path,
        }

        templates.append(template_info)
        indexed_names.add(entry.template_name)

    orphaned_dirs = []
    if os.path.exists(cache_dir):
        for entry in os.listdir(cache_dir):
            entry_path = os.path.join(cache_dir, entry)
            if (
                os.path.isdir(entry_path)
                and entry not in indexed_names
                and entry != '__pycache__'
                and not entry.startswith('.')
            ):
                orphaned_dirs.append(entry)

    if orphaned_dirs:
        for orphan in orphaned_dirs:
            orphan_path = os.path.join(cache_dir, orphan)
            size = _get_dir_size(orphan_path)
            mtime = os.path.getmtime(orphan_path)
            templates.append({
                'id': f'orphan-{orphan}',
                'name': orphan,
                'source_url': 'Unknown (not in index)',
                'original_ref': 'N/A',
                'template_type': 'unknown',
                'checkout': 'N/A',
                'directory': 'N/A',
                'cached_at': datetime.fromtimestamp(mtime),
                'last_used': datetime.fromtimestamp(mtime),
                'size_bytes': size,
                'size_human': _format_size(size),
                'exists': True,
                'path': orphan_path,
                'orphaned': True,
            })

    return sorted(templates, key=lambda x: (x['name'].lower(), x['checkout'], x['directory']))


def clean_templates(
    older_than_days: int | None = None,
    identity_hashes: list[str] | None = None,
    config_file: str | None = None,
    default_config: bool = False,
) -> dict[str, Any]:
    """Clean cached templates based on criteria.

    Only identity_hashes or older_than_days are accepted - template name
    matching is no longer supported to avoid accidental mass deletion.

    Supports both full identity hashes and short prefixes for identity_hashes.
    Short prefixes must uniquely match exactly one entry.

    :param older_than_days: Remove templates not used in this many days.
    :param identity_hashes: List of specific identity hashes to remove.
    :param config_file: Path to user config file.
    :param default_config: Whether to use default config.
    :return: Dictionary with cleanup results.
    :raises ValueError: If neither identity_hashes nor older_than_days is provided.
    :raises AmbiguousCacheIdentity: If a short prefix matches multiple entries.
    """
    if identity_hashes is None and older_than_days is None:
        raise ValueError(
            "Either identity_hashes or older_than_days must be specified. "
            "Use 'cookiecutter cache list' to find identity hashes."
        )

    cache_dir = _get_cache_dir(config_file, default_config)

    if identity_hashes:
        identity_hashes = _resolve_identity_hashes(identity_hashes, cache_dir)

    index = _load_index(cache_dir)

    removed = []
    errors = []
    total_freed = 0

    entries_to_remove: list[tuple[str, CacheEntry]] = []

    if identity_hashes:
        for identity_hash in identity_hashes:
            if identity_hash in index['templates']:
                entry = CacheEntry.from_dict(index['templates'][identity_hash])
                entries_to_remove.append((identity_hash, entry))
    elif older_than_days is not None:
        cutoff_time = time.time() - (older_than_days * 24 * 60 * 60)
        for identity_hash, entry_data in index['templates'].items():
            entry = CacheEntry.from_dict(entry_data)
            if entry.last_used < cutoff_time:
                entries_to_remove.append((identity_hash, entry))

    removed_paths = set()
    for identity_hash, entry in entries_to_remove:
        try:
            if entry.cached_path not in removed_paths:
                if os.path.exists(entry.cached_path):
                    size = _get_dir_size(entry.cached_path)
                    rmtree(entry.cached_path)
                    total_freed += size
                    removed_paths.add(entry.cached_path)

            if identity_hash in index['templates']:
                del index['templates'][identity_hash]

            removed.append({
                'name': entry.template_name,
                'path': entry.cached_path,
                'id': identity_hash,
                'checkout': entry.identity.checkout,
                'directory': entry.identity.directory,
            })
        except Exception as e:
            errors.append({'name': entry.template_name, 'error': str(e)})

    _save_index(cache_dir, index)

    return {
        'removed': removed,
        'errors': errors,
        'total_freed_bytes': total_freed,
        'total_freed_human': _format_size(total_freed),
    }


def refresh_template(
    template_ref: str,
    config_file: str | None = None,
    default_config: bool = False,
    checkout: str | None = None,
    directory: str | None = None,
) -> dict[str, Any]:
    """Refresh a cached template by re-downloading it.

    This reuses the full template resolution pipeline via determine_repo_dir,
    ensuring consistent handling across all template types.

    Supports both full identity hashes and short prefixes for template_ref.
    Short prefixes must uniquely match exactly one entry.

    When an entry is found by identity hash, the refresh uses the original
    CacheIdentity parameters (original_ref, checkout, directory) to rebuild
    the cache exactly as it was, rather than re-deriving from the user input.

    :param template_ref: Template reference (name, URL, abbreviation, or identity hash).
    :param config_file: Path to user config file.
    :param default_config: Whether to use default config.
    :param checkout: Branch, tag, or commit to checkout (overrides cached value).
    :param directory: Directory within repo where cookiecutter.json lives.
    :return: Dictionary with refresh results.
    """
    from cookiecutter.repository import determine_repo_dir, expand_abbreviations

    config = get_user_config(config_file, default_config)
    cache_dir = config['cookiecutters_dir']
    abbreviations = config['abbreviations']

    original_identity: CacheIdentity | None = None
    try:
        resolved = _resolve_identity_hashes([template_ref], cache_dir)
        index = _load_index(cache_dir)
        entry = CacheEntry.from_dict(index['templates'][resolved[0]])
        original_identity = entry.identity
    except (ValueError, AmbiguousCacheIdentity) as e:
        if isinstance(e, AmbiguousCacheIdentity):
            return {
                'success': False,
                'name': template_ref,
                'error': str(e),
            }

    if original_identity is None:
        matches = find_entries_by_ref(template_ref, cache_dir, abbreviations, checkout, directory)

        if len(matches) > 1:
            return {
                'success': False,
                'name': template_ref,
                'error': (
                    f"Multiple templates match '{template_ref}'. "
                    "Use 'cookiecutter cache list' to see identities, "
                    "then refresh by identity hash.\nMatches:\n" +
                    '\n'.join(
                        f"  {e.identity_hash}  {e.template_name}  "
                        f"(checkout={e.identity.checkout or 'default'}, "
                        f"directory={e.identity.directory or 'root'})"
                        for e in matches
                    )
                ),
            }

        if matches:
            original_identity = matches[0].identity
        else:
            pass

    if original_identity:
        clean_templates(
            identity_hashes=[original_identity.compute_hash()],
            config_file=config_file,
            default_config=default_config,
        )

        refresh_original_ref = original_identity.original_ref
        refresh_checkout = checkout if checkout is not None else original_identity.checkout
        refresh_directory = directory if directory is not None else original_identity.directory
    else:
        refresh_original_ref = template_ref
        refresh_checkout = checkout
        refresh_directory = directory

    try:
        repo_dir, _cleanup = determine_repo_dir(
            template=refresh_original_ref,
            abbreviations=abbreviations,
            clone_to_dir=cache_dir,
            checkout=refresh_checkout,
            no_input=True,
            directory=refresh_directory,
        )

        index = _load_index(cache_dir)
        new_entry = None
        template_basename = os.path.basename(os.path.normpath(repo_dir))
        for entry_hash, entry_data in index['templates'].items():
            entry_candidate = CacheEntry.from_dict(entry_data)
            if entry_candidate.template_name == template_basename:
                if (refresh_checkout is None or entry_candidate.identity.checkout == refresh_checkout) and (
                    refresh_directory is None or entry_candidate.identity.directory == refresh_directory
                ):
                    new_entry = entry_candidate
                    break

        return {
            'success': True,
            'name': new_entry.template_name if new_entry else template_basename,
            'path': repo_dir,
            'source_url': new_entry.identity.source_url if new_entry else 'N/A',
            'template_type': new_entry.identity.template_type if new_entry else 'unknown',
            'id': new_entry.identity_hash if new_entry else 'N/A',
            'checkout': new_entry.identity.checkout if new_entry else None,
            'directory': new_entry.identity.directory if new_entry else None,
        }
    except Exception as e:
        return {
            'success': False,
            'name': template_ref,
            'error': str(e),
        }


def get_cache_info(
    config_file: str | None = None,
    default_config: bool = False,
) -> dict[str, Any]:
    """Get overall cache information.

    :param config_file: Path to user config file.
    :param default_config: Whether to use default config.
    :return: Dictionary with cache statistics.
    """
    cache_dir = _get_cache_dir(config_file, default_config)
    templates = list_templates(config_file, default_config)

    total_size = sum(t['size_bytes'] for t in templates)
    orphaned_count = sum(1 for t in templates if t.get('orphaned', False))
    indexed_count = sum(1 for t in templates if not t.get('orphaned', False))

    type_counts: dict[str, int] = {}
    for t in templates:
        ttype = t.get('template_type', 'unknown')
        type_counts[ttype] = type_counts.get(ttype, 0) + 1

    return {
        'cache_dir': cache_dir,
        'total_templates': len(templates),
        'indexed_templates': indexed_count,
        'orphaned_templates': orphaned_count,
        'total_size_bytes': total_size,
        'total_size_human': _format_size(total_size),
        'type_counts': type_counts,
        'templates': templates,
    }
