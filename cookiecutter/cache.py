"""Unified cache management for Cookiecutter templates.

This module provides a clean separation between:
- CacheSource: Immutable identity of a template source (type, URL, checkout, etc.)
- CacheEntry: Mutable state of a cached resource (path, timestamps, metadata)
- CacheManager: Single entry point for all cache operations

All modules (repository, vcs, zipfile, cli) must go through CacheManager
for any cache-related operations. CLI should only pass cache_key and display
results returned by CacheManager.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from cookiecutter.utils import make_sure_path_exists, rmtree

if TYPE_CHECKING:
    from typing import Any

logger = logging.getLogger(__name__)

CacheType = Literal["git", "hg", "zip", "local"]

REPO_REGEX = re.compile(
    r"""
# something like git:// ssh:// file:// etc.
((((git|hg)\+)?(git|ssh|file|https?):(//)?)
 |                                      # or
 (\w+@[\w\.]+)                          # something like user@...
)
""",
    re.VERBOSE,
)

INDEX_FILENAME = ".cookiecutter_cache_index.json"


@dataclass(frozen=True)
class CacheSource:
    """Immutable identity of a template source.

    This is a value object that uniquely identifies where a template
    comes from. It contains no mutable state.

    Attributes:
        cache_type: Type of the source ("git", "hg", "zip", "local").
        original_template: The original template string as provided by the user.
        resolved_template: The template string after abbreviation expansion.
        checkout: Branch, tag, or commit for VCS templates.
        directory: Subdirectory within the repo where cookiecutter.json lives.
    """

    cache_type: CacheType
    original_template: str
    resolved_template: str
    checkout: str | None = None
    directory: str | None = None

    def cache_key(self) -> str:
        """Generate a stable, filesystem-safe cache key."""
        parts = [
            self.cache_type,
            self.resolved_template,
            self.checkout or "",
            self.directory or "",
        ]
        base = "|".join(parts)
        return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        """Convert to a dictionary suitable for JSON serialization."""
        return {
            "cache_type": self.cache_type,
            "original_template": self.original_template,
            "resolved_template": self.resolved_template,
            "checkout": self.checkout,
            "directory": self.directory,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CacheSource":
        """Create a CacheSource from a dictionary."""
        return cls(
            cache_type=data["cache_type"],
            original_template=data["original_template"],
            resolved_template=data["resolved_template"],
            checkout=data.get("checkout"),
            directory=data.get("directory"),
        )


@dataclass
class CacheEntry:
    """Mutable state of a cached template resource.

    This represents the actual cached data on disk and its metadata.
    Only CacheManager should create or modify CacheEntry instances.

    Attributes:
        source: The immutable source identity.
        cache_dir: Absolute path to the cached resource directory/file.
        source_url: Original URL for remote resources.
        last_used: Unix timestamp when the cache was last used.
        created_at: Unix timestamp when the cache was created.
        size_bytes: Size of the cached resource in bytes (optional).
        metadata: Additional metadata for future extensibility.
    """

    source: CacheSource
    cache_dir: str
    source_url: str | None = None
    last_used: float = field(default_factory=time.time)
    created_at: float = field(default_factory=time.time)
    size_bytes: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def touch(self) -> None:
        """Update the last_used timestamp to now.

        Should only be called by CacheManager.
        """
        self.last_used = time.time()

    def to_dict(self) -> dict[str, Any]:
        """Convert to a dictionary suitable for JSON serialization."""
        return {
            "source": self.source.to_dict(),
            "cache_dir": self.cache_dir,
            "source_url": self.source_url,
            "last_used": self.last_used,
            "created_at": self.created_at,
            "size_bytes": self.size_bytes,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CacheEntry":
        """Create a CacheEntry from a dictionary."""
        return cls(
            source=CacheSource.from_dict(data["source"]),
            cache_dir=data["cache_dir"],
            source_url=data.get("source_url"),
            last_used=data.get("last_used", time.time()),
            created_at=data.get("created_at", time.time()),
            size_bytes=data.get("size_bytes"),
            metadata=data.get("metadata", {}),
        )


class CacheManager:
    """Single entry point for all cache operations.

    All modules must go through CacheManager for any cache-related work.
    This ensures consistent cache rules, index updates, and cleanup.
    """

    def __init__(self, cache_root: str | Path):
        """Initialize the CacheManager.

        :param cache_root: Root directory for the cache (e.g., ~/.cookiecutters).
        """
        self.cache_root = Path(cache_root).expanduser()
        make_sure_path_exists(self.cache_root)
        self.index_path = self.cache_root / INDEX_FILENAME
        self._index: dict[str, dict[str, Any]] = self._load_index()

    # ------------------------------------------------------------------
    # Internal index management
    # ------------------------------------------------------------------

    def _load_index(self) -> dict[str, dict[str, Any]]:
        """Load the cache index from disk."""
        if not self.index_path.exists():
            return {}
        try:
            with open(self.index_path, encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Failed to load cache index: %s", e)
            return {}

    def _save_index(self) -> None:
        """Save the cache index to disk."""
        try:
            with open(self.index_path, "w", encoding="utf-8") as f:
                json.dump(self._index, f, indent=2)
        except OSError as e:
            logger.warning("Failed to save cache index: %s", e)

    def _derive_repo_name(self, repo_url: str, repo_type: str) -> str:
        """Derive a human-readable repository name from a URL."""
        repo_url = repo_url.rstrip("/")
        repo_name = os.path.split(repo_url)[1]
        if repo_type == "git":
            repo_name = repo_name.split(":")[-1].rsplit(".git")[0]
        return repo_name

    # ------------------------------------------------------------------
    # Source identification helpers
    # ------------------------------------------------------------------

    @staticmethod
    def is_repo_url(value: str) -> bool:
        """Return True if value is a repository URL."""
        return bool(REPO_REGEX.match(value))

    @staticmethod
    def is_zip_file(value: str) -> bool:
        """Return True if value is a zip file."""
        return value.lower().endswith(".zip")

    @staticmethod
    def identify_repo(repo_url: str) -> tuple[Literal["git", "hg"], str]:
        """Determine if `repo_url` should be treated as a git or hg repo.

        :param repo_url: Repo URL of unknown type.
        :returns: ('git', repo_url), ('hg', repo_url).
        :raises UnknownRepoType: If repo type cannot be determined.
        """
        from cookiecutter.exceptions import UnknownRepoType

        repo_url_values = repo_url.split("+")
        if len(repo_url_values) == 2:
            repo_type = repo_url_values[0]
            if repo_type in ["git", "hg"]:
                return repo_type, repo_url_values[1]  # type: ignore[return-value]
            raise UnknownRepoType
        if "git" in repo_url:
            return "git", repo_url
        if "bitbucket" in repo_url:
            return "hg", repo_url
        raise UnknownRepoType

    def _expand_abbreviations(
        self, template: str, abbreviations: dict[str, str]
    ) -> str:
        """Expand abbreviations in a template name."""
        if template in abbreviations:
            return abbreviations[template]

        prefix, _sep, rest = template.partition(":")
        if prefix in abbreviations:
            return abbreviations[prefix].format(rest)

        return template

    # ------------------------------------------------------------------
    # Source resolution - the only way to get a CacheSource
    # ------------------------------------------------------------------

    def resolve_source(
        self,
        template: str,
        abbreviations: dict[str, str] | None = None,
        checkout: str | None = None,
        directory: str | None = None,
    ) -> CacheSource:
        """Resolve a template reference to an immutable CacheSource.

        This is the only authorized way to create a CacheSource.
        Handles abbreviation expansion and determines the source type.

        :param template: Template reference (URL, path, or abbreviation).
        :param abbreviations: Dictionary of abbreviation definitions.
        :param checkout: Branch, tag, or commit for VCS.
        :param directory: Subdirectory within the repo.
        :return: An immutable CacheSource identifying the template.
        """
        abbreviations = abbreviations or {}
        resolved_template = self._expand_abbreviations(template, abbreviations)

        if self.is_zip_file(resolved_template):
            cache_type: CacheType = "zip"
        elif self.is_repo_url(resolved_template):
            repo_type, _ = self.identify_repo(resolved_template)
            cache_type = repo_type  # type: ignore[assignment]
        else:
            cache_type = "local"

        return CacheSource(
            cache_type=cache_type,
            original_template=template,
            resolved_template=resolved_template,
            checkout=checkout,
            directory=directory,
        )

    # ------------------------------------------------------------------
    # Cache path resolution - only CacheManager determines paths
    # ------------------------------------------------------------------

    def resolve_cache_dir(self, source: CacheSource) -> str:
        """Determine the cache directory path for a given source.

        Only CacheManager should decide where things are cached.

        :param source: The source identity.
        :return: Absolute path to the cache directory/file.
        """
        if source.cache_type == "local":
            return os.path.abspath(source.resolved_template)

        if source.cache_type == "zip":
            if self.is_repo_url(source.resolved_template):
                identifier = source.resolved_template.rsplit("/", 1)[1]
            else:
                identifier = os.path.basename(source.resolved_template)
            return str(self.cache_root / identifier)

        # git or hg
        repo_type, cleaned_url = self.identify_repo(source.resolved_template)
        repo_name = self._derive_repo_name(cleaned_url, repo_type)
        return str(self.cache_root / repo_name)

    # ------------------------------------------------------------------
    # Entry management - only CacheManager creates/modifies entries
    # ------------------------------------------------------------------

    def create_entry(
        self,
        source: CacheSource,
        cache_dir: str | None = None,
        source_url: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CacheEntry:
        """Create a new CacheEntry and register it in the index.

        This is the only authorized way to create a CacheEntry.

        :param source: The immutable source identity.
        :param cache_dir: Optional cache directory (auto-resolved if not provided).
        :param source_url: Original URL for remote resources.
        :param metadata: Additional metadata.
        :return: The newly created CacheEntry.
        """
        if cache_dir is None:
            cache_dir = self.resolve_cache_dir(source)

        entry = CacheEntry(
            source=source,
            cache_dir=cache_dir,
            source_url=source_url,
            metadata=metadata or {},
        )

        self._index[source.cache_key()] = entry.to_dict()
        self._save_index()
        return entry

    def get_entry(self, source: CacheSource) -> CacheEntry | None:
        """Retrieve a CacheEntry from the index.

        :param source: The source identity.
        :return: The CacheEntry if found, None otherwise.
        """
        key = source.cache_key()
        data = self._index.get(key)
        if data:
            return CacheEntry.from_dict(data)
        return None

    def get_or_create_entry(
        self,
        source: CacheSource,
        cache_dir: str | None = None,
        source_url: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CacheEntry:
        """Get an existing entry or create a new one if it doesn't exist.

        :param source: The source identity.
        :param cache_dir: Optional cache directory for new entries.
        :param source_url: Original URL for remote resources.
        :param metadata: Additional metadata for new entries.
        :return: The existing or newly created CacheEntry.
        """
        entry = self.get_entry(source)
        if entry is not None:
            return entry
        return self.create_entry(source, cache_dir, source_url, metadata)

    def touch_entry(self, source: CacheSource) -> None:
        """Update the last_used timestamp of an entry.

        :param source: The source identity.
        """
        key = source.cache_key()
        data = self._index.get(key)
        if data:
            data["last_used"] = time.time()
            self._save_index()

    def update_entry_metadata(
        self, source: CacheSource, metadata: dict[str, Any]
    ) -> None:
        """Update the metadata of an entry.

        :param source: The source identity.
        :param metadata: Metadata to merge into the entry's metadata.
        """
        key = source.cache_key()
        data = self._index.get(key)
        if data:
            data["metadata"].update(metadata)
            self._save_index()

    def update_entry_size(self, source: CacheSource, size_bytes: int) -> None:
        """Update the size of an entry.

        :param source: The source identity.
        :param size_bytes: Size in bytes.
        """
        key = source.cache_key()
        data = self._index.get(key)
        if data:
            data["size_bytes"] = size_bytes
            self._save_index()

    def exists(self, source: CacheSource) -> bool:
        """Check if the cached resource exists on disk.

        :param source: The source identity.
        :return: True if the cache directory/file exists.
        """
        entry = self.get_entry(source)
        if entry is None:
            return False
        return os.path.exists(entry.cache_dir)

    def delete(self, source: CacheSource) -> bool:
        """Delete a cached resource from disk and index.

        :param source: The source identity.
        :return: True if something was deleted, False otherwise.
        """
        entry = self.get_entry(source)
        if entry is None:
            return False

        if os.path.exists(entry.cache_dir):
            if os.path.isdir(entry.cache_dir):
                rmtree(entry.cache_dir)
            else:
                os.remove(entry.cache_dir)

        key = source.cache_key()
        self._index.pop(key, None)
        self._save_index()
        logger.debug("Deleted cache: %s", entry.cache_dir)
        return True

    # ------------------------------------------------------------------
    # Listing and cleanup operations
    # ------------------------------------------------------------------

    def list_entries(self) -> list[CacheEntry]:
        """List all entries in the cache index.

        :return: List of all CacheEntry objects.
        """
        return [CacheEntry.from_dict(data) for data in self._index.values()]

    def list_installed_templates(self) -> list[str]:
        """List all valid installed templates (with cookiecutter.json).

        Scans the cache directory directly (not just the index) to ensure
        consistency with the legacy behavior in cli.py.

        :return: Sorted list of template folder names.
        """
        if not self.cache_root.exists():
            return []

        template_names = [
            folder
            for folder in os.listdir(self.cache_root)
            if not folder.startswith(".")
            and os.path.exists(
                os.path.join(self.cache_root, folder, "cookiecutter.json")
            )
        ]
        return sorted(template_names)

    def cleanup_expired(self, max_age_days: int = 30) -> int:
        """Clean up cache entries older than max_age_days.

        :param max_age_days: Maximum age in days for cache entries.
        :return: Number of entries deleted.
        """
        max_age_seconds = max_age_days * 24 * 60 * 60
        now = time.time()
        deleted = 0

        for entry in list(self.list_entries()):
            if now - entry.last_used > max_age_seconds:
                if self.delete(entry.source):
                    deleted += 1

        return deleted

    def prune_invalid(self) -> int:
        """Remove index entries that don't exist on disk.

        :return: Number of invalid entries removed.
        """
        removed = 0
        for entry in list(self.list_entries()):
            if not os.path.exists(entry.cache_dir):
                key = entry.source.cache_key()
                self._index.pop(key, None)
                removed += 1
        if removed > 0:
            self._save_index()
        return removed

    # ------------------------------------------------------------------
    # Low-level lookup helpers
    # ------------------------------------------------------------------

    def find_entries_by_name(self, template_ref: str) -> list[CacheEntry]:
        """Find cache entries matching a template reference.

        Matches against:
        - Exact cache_key
        - Exact resolved_template URL
        - Template name (basename of the cache_dir)

        :param template_ref: Template reference (URL, name, or cache key).
        :return: List of matching CacheEntry objects.
        """
        matches: list[CacheEntry] = []
        for entry in self.list_entries():
            if template_ref == entry.source.cache_key():
                matches.append(entry)
                continue
            if template_ref == entry.source.resolved_template:
                matches.append(entry)
                continue
            template_name = os.path.basename(entry.cache_dir.rstrip("/"))
            if template_ref == template_name:
                matches.append(entry)
                continue
            if template_ref in template_name:
                matches.append(entry)
                continue

        return matches

    def get_entry_by_cache_key(self, cache_key: str) -> CacheEntry | None:
        """Get an entry by its exact cache key."""
        data = self._index.get(cache_key)
        if data:
            return CacheEntry.from_dict(data)
        return None

    def delete_by_cache_key(self, cache_key: str) -> bool:
        """Delete an entry by its exact cache key."""
        data = self._index.get(cache_key)
        if not data:
            return False

        entry = CacheEntry.from_dict(data)
        return self.delete(entry.source)

    # ------------------------------------------------------------------
    # High-level cache operations (CLI entry points)
    # ------------------------------------------------------------------

    def list_formatted(
        self, verbose: bool = False, filter_ref: str | None = None
    ) -> dict[str, Any]:
        """List cached templates formatted for display.

        This is the single authoritative source for cache listing.
        CLI should only call this and display the returned structure.

        :param verbose: Include detailed information.
        :param filter_ref: Optional filter by name, URL, or cache_key.
        :return: Dict with 'count' and 'entries' (list of formatted dicts).
        :raises CacheEntryNotFound: If filter matches nothing.
        """
        if filter_ref:
            entries = self.find_entries_by_name(filter_ref)
            if not entries:
                from cookiecutter.exceptions import CacheEntryNotFound

                all_entries = [
                    self.format_entry_for_display(e) for e in self.list_entries()
                ]
                raise CacheEntryNotFound(filter_ref, suggestions=all_entries)
        else:
            entries = self.list_entries()

        return {
            "count": len(entries),
            "cache_root": str(self.cache_root),
            "entries": [self.format_entry_for_display(e) for e in entries],
        }

    def clean_by_ref(
        self, reference: str, dry_run: bool = False
    ) -> dict[str, Any]:
        """Clean a cache entry by reference.

        Resolves the reference to an exact entry using cache_key first,
        then fuzzy matching. If ambiguous, raises an exception with
        formatted candidates.

        :param reference: Cache key, URL, or template name.
        :param dry_run: If True, return what would be deleted without deleting.
        :return: Dict with operation result.
        :raises CacheEntryNotFound: If no match found.
        :raises AmbiguousCacheReference: If multiple matches found.
        """
        from cookiecutter.exceptions import (
            AmbiguousCacheReference,
            CacheEntryNotFound,
        )

        entry = self.get_entry_by_cache_key(reference)
        if not entry:
            matches = self.find_entries_by_name(reference)
            if not matches:
                all_entries = [
                    self.format_entry_for_display(e) for e in self.list_entries()
                ]
                raise CacheEntryNotFound(reference, suggestions=all_entries)
            if len(matches) > 1:
                candidates = [self.format_entry_for_display(e) for e in matches]
                raise AmbiguousCacheReference(reference, candidates)
            entry = matches[0]

        info = self.format_entry_for_display(entry)

        if dry_run:
            return {"deleted": False, "entry": info, "dry_run": True}

        deleted = self.delete(entry.source)
        return {"deleted": deleted, "entry": info, "dry_run": False}

    def refresh_entry(
        self, entry: CacheEntry
    ) -> dict[str, Any]:
        """Refresh a cached template using its CacheEntry.source identity.

        This is the authoritative refresh method - it always uses the
        existing entry's source identity, never re-infers from a reference.

        :param entry: The CacheEntry to refresh.
        :return: Dict with operation result.
        :raises CacheRefreshFailed: If refresh fails.
        """
        from cookiecutter.exceptions import CacheRefreshFailed

        source = entry.source

        if source.cache_type == "local":
            raise CacheRefreshFailed(
                source.cache_key(), "Local templates cannot be refreshed"
            )

        cache_dir = entry.cache_dir
        source_url = entry.source_url or source.resolved_template
        cache_type = source.cache_type
        checkout = source.checkout

        if cache_type in ("git", "hg"):
            if not shutil.which(cache_type):
                raise CacheRefreshFailed(
                    source.cache_key(), f"{cache_type} is not installed"
                )

            if os.path.isdir(cache_dir):
                try:
                    subprocess.check_output(
                        [cache_type, "fetch", "--all"],
                        cwd=cache_dir,
                        stderr=subprocess.STDOUT,
                    )
                    if checkout:
                        subprocess.check_output(
                            [cache_type, "checkout", checkout],
                            cwd=cache_dir,
                            stderr=subprocess.STDOUT,
                        )
                    subprocess.check_output(
                        [cache_type, "pull"],
                        cwd=cache_dir,
                        stderr=subprocess.STDOUT,
                    )
                    self.touch_entry(source)
                    return {
                        "refreshed": True,
                        "entry": self.format_entry_for_display(entry),
                    }
                except subprocess.CalledProcessError as e:
                    raise CacheRefreshFailed(
                        source.cache_key(),
                        f"{cache_type} operation failed: {e.output.decode()}",
                    ) from e
            else:
                raise CacheRefreshFailed(
                    source.cache_key(), f"Cache directory not found: {cache_dir}"
                )

        elif cache_type == "zip":
            if not source_url or not self.is_repo_url(source_url):
                raise CacheRefreshFailed(
                    source.cache_key(), "Cannot refresh local zip file"
                )

            try:
                import requests

                if os.path.exists(cache_dir):
                    os.remove(cache_dir)

                r = requests.get(source_url, stream=True, timeout=100)
                with open(cache_dir, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1024):
                        if chunk:
                            f.write(chunk)

                self.touch_entry(source)
                self.update_entry_size(source, os.path.getsize(cache_dir))
                return {
                    "refreshed": True,
                    "entry": self.format_entry_for_display(entry),
                }
            except Exception as e:
                raise CacheRefreshFailed(
                    source.cache_key(), f"Download failed: {e}"
                ) from e

        raise CacheRefreshFailed(
            source.cache_key(), f"Unsupported cache type: {cache_type}"
        )

    # ------------------------------------------------------------------
    # Formatting utilities
    # ------------------------------------------------------------------

    def format_entry_for_display(self, entry: CacheEntry) -> dict[str, Any]:
        """Format a CacheEntry for CLI display."""
        import datetime

        def fmt_time(ts: float) -> str:
            return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")

        def fmt_size(size: int | None) -> str:
            if size is None:
                return "unknown"
            if size < 1024:
                return f"{size} B"
            if size < 1024 * 1024:
                return f"{size / 1024:.1f} KB"
            return f"{size / (1024 * 1024):.1f} MB"

        return {
            "cache_key": entry.source.cache_key(),
            "type": entry.source.cache_type,
            "template_name": os.path.basename(entry.cache_dir.rstrip("/")),
            "original_template": entry.source.original_template,
            "resolved_template": entry.source.resolved_template,
            "checkout": entry.source.checkout or "default",
            "directory": entry.source.directory or "root",
            "cache_dir": entry.cache_dir,
            "source_url": entry.source_url or "n/a",
            "last_used": fmt_time(entry.last_used),
            "created_at": fmt_time(entry.created_at),
            "size": fmt_size(entry.size_bytes),
        }

    # ------------------------------------------------------------------
    # Utility operations
    # ------------------------------------------------------------------

    def prepare_temp_dir(self, prefix: str = "cookiecutter-") -> str:
        """Create a temporary directory for cache operations.

        :param prefix: Prefix for the temp directory name.
        :return: Path to the temporary directory.
        """
        return tempfile.mkdtemp(prefix=prefix)


def _expand_abbreviations(
    template: str, abbreviations: dict[str, str]
) -> str:
    """Legacy wrapper for abbreviation expansion.

    This is kept for backward compatibility with existing code.
    New code should use CacheManager.resolve_source() instead.
    """
    if template in abbreviations:
        return abbreviations[template]

    prefix, _sep, rest = template.partition(":")
    if prefix in abbreviations:
        return abbreviations[prefix].format(rest)

    return template
