"""
cookiecutter.replay.

-------------------
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cookiecutter.utils import make_sure_path_exists

if TYPE_CHECKING:
    from collections.abc import Iterator


REPLAY_FILE_VERSION = "1.0"
OLD_FORMAT_SUFFIX = ".json"


class ReplayNotFoundError(Exception):
    """Raised when a replay file cannot be found."""


class AmbiguousReplayError(Exception):
    """Raised when multiple replays match a non-unique identifier."""


class InvalidReplayError(Exception):
    """Raised when a replay file is invalid or corrupted."""


@dataclass(frozen=True)
class ReplayIdentity:
    """Uniquely identifies a template replay with metadata.

    Immutable value object that encapsulates all information needed to
    uniquely identify a replay, including template name, source, branch,
    and subdirectory.
    """

    template_name: str
    template_source: str | None = None
    checkout: str | None = None
    directory: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReplayIdentity":
        """Create identity from dictionary."""
        return cls(
            template_name=data.get("template_name", ""),
            template_source=data.get("template_source"),
            checkout=data.get("checkout"),
            directory=data.get("directory"),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary."""
        return {
            "template_name": self.template_name,
            "template_source": self.template_source,
            "checkout": self.checkout,
            "directory": self.directory,
        }

    def unique_id(self) -> str:
        """Generate a unique hash-based identifier."""
        parts = [
            self.template_name,
            self.template_source or "",
            self.checkout or "",
            self.directory or "",
        ]
        raw = "|".join(parts)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]

    def display_name(self) -> str:
        """Generate a human-readable display name.

        Format: <template_name>[@<checkout>][:<directory>][#<source_hash>]
        """
        parts = [self.template_name]
        if self.checkout:
            parts.append(f"@{self.checkout}")
        if self.directory:
            parts.append(f":{self.directory}")
        if self.template_source:
            source_hash = hashlib.md5(
                self.template_source.encode("utf-8")
            ).hexdigest()[:6]
            parts.append(f"#{source_hash}")
        return "".join(parts)

    def matches(self, other: "ReplayIdentity") -> bool:
        """Exact equality check - no guessing."""
        return (
            self.template_name == other.template_name
            and self.template_source == other.template_source
            and self.checkout == other.checkout
            and self.directory == other.directory
        )

    def is_superset_of(self, other: "ReplayIdentity") -> bool:
        """Check if this identity contains all non-None fields of another.

        Used for filtering - returns True if all fields set in `other`
        match the corresponding fields in this identity.
        """
        if other.template_name and self.template_name != other.template_name:
            return False
        if other.template_source and self.template_source != other.template_source:
            return False
        if other.checkout and self.checkout != other.checkout:
            return False
        if other.directory and self.directory != other.directory:
            return False
        return True


@dataclass
class ReplayFile:
    """Represents a single replay file with its metadata and content.

    Domain object that encapsulates a replay file's identity, content,
    and lifecycle operations.
    """

    identity: ReplayIdentity
    context: dict[str, Any]
    version: str = REPLAY_FILE_VERSION
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @classmethod
    def from_path(cls, file_path: Path | str) -> "ReplayFile":
        """Load a replay file from disk, handling old formats.

        Raises:
            InvalidReplayError: If the file cannot be parsed or is invalid.
        """
        file_path = Path(file_path)
        try:
            with open(file_path, encoding="utf-8") as f:
                raw_data: dict[str, Any] = json.load(f)
        except json.JSONDecodeError as e:
            raise InvalidReplayError(
                f"Failed to parse replay file {file_path}: {e}"
            ) from e
        except OSError as e:
            raise InvalidReplayError(
                f"Failed to read replay file {file_path}: {e}"
            ) from e

        if cls._is_new_format(raw_data):
            return cls._from_new_format(raw_data, file_path)
        return cls._from_old_format(raw_data, file_path)

    @staticmethod
    def _is_new_format(data: dict[str, Any]) -> bool:
        """Check if the data is in the new format with metadata."""
        return all(k in data for k in ["version", "identity", "context"])

    @classmethod
    def _from_new_format(
        cls, data: dict[str, Any], file_path: Path
    ) -> "ReplayFile":
        """Parse a new format replay file."""
        try:
            identity = ReplayIdentity.from_dict(data.get("identity", {}))
            return cls(
                identity=identity,
                context=data["context"],
                version=data.get("version", REPLAY_FILE_VERSION),
                created_at=data.get(
                    "created_at",
                    datetime.fromtimestamp(
                        file_path.stat().st_mtime, tz=timezone.utc
                    ).isoformat(),
                ),
            )
        except KeyError as e:
            raise InvalidReplayError(
                f"Invalid new-format replay file {file_path}: missing {e}"
            ) from e

    @classmethod
    def _from_old_format(
        cls, data: dict[str, Any], file_path: Path
    ) -> "ReplayFile":
        """Parse an old format replay file (backward compatibility)."""
        if "cookiecutter" not in data:
            raise InvalidReplayError(
                f"Invalid old-format replay file {file_path}: missing 'cookiecutter' key"
            )
        return cls(
            identity=ReplayIdentity(template_name=file_path.stem),
            context=data,
            version="0.0",
            created_at=datetime.fromtimestamp(
                file_path.stat().st_mtime, tz=timezone.utc
            ).isoformat(),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary for storage."""
        return {
            "version": self.version,
            "created_at": self.created_at,
            "identity": self.identity.to_dict(),
            "context": self.context,
        }

    def file_name(self) -> str:
        """Generate the unique file name for this replay.

        Format: <safe_display_name>-<unique_id>.json
        """
        safe_display = re.sub(r"[^\w\-@:]", "_", self.identity.display_name())
        return f"{safe_display}-{self.identity.unique_id()}{OLD_FORMAT_SUFFIX}"

    def display_name(self) -> str:
        """Human-readable name for CLI display."""
        return self.identity.display_name()

    def short_id(self) -> str:
        """Short unique identifier for CLI disambiguation."""
        return self.identity.unique_id()[:8]

    def save(self, replay_dir: Path | str) -> Path:
        """Save this replay to the given directory.

        Returns:
            Path to the saved file.
        """
        replay_dir = Path(replay_dir)
        make_sure_path_exists(str(replay_dir))
        file_path = replay_dir / self.file_name()
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)
        return file_path

    def delete(self, replay_dir: Path | str) -> None:
        """Delete this replay file from the given directory."""
        file_path = Path(replay_dir) / self.file_name()
        if file_path.exists():
            file_path.unlink()

    def format_info(self, verbose: bool = False) -> str:
        """Format replay information for CLI display.

        Args:
            verbose: If True, include detailed information.
        """
        lines = [
            f"Display name: {self.display_name()}",
            f"Short ID: {self.short_id()}",
        ]
        if verbose:
            lines.extend([
                f"Template: {self.identity.template_name}",
                f"Created: {self.created_at}",
                f"Format version: {self.version}",
            ])
            if self.identity.template_source:
                lines.append(f"Source: {self.identity.template_source}")
            if self.identity.checkout:
                lines.append(f"Checkout: {self.identity.checkout}")
            if self.identity.directory:
                lines.append(f"Directory: {self.identity.directory}")
            ctx_keys = list(self.context.get("cookiecutter", {}).keys())
            if ctx_keys:
                preview = ", ".join(ctx_keys[:5])
                if len(ctx_keys) > 5:
                    preview += f" (+{len(ctx_keys) - 5} more)"
                lines.append(f"Context keys: {preview}")
        return "\n".join(lines)

    def format_context(self) -> str:
        """Format the context for export/display.

        Returns:
            Pretty-printed JSON string of the context.
        """
        return json.dumps(self.context, indent=2)

    def format_remove_confirmation(self) -> str:
        """Format the remove confirmation message.

        Returns:
            Formatted string with replay details for confirmation.
        """
        return (
            f"Replay to remove: {self.display_name()} ({self.short_id()})"
        )

    def format_removed(self) -> str:
        """Format the success message after removal.

        Returns:
            Formatted string confirming removal.
        """
        return f"Removed replay: {self.display_name()} ({self.short_id()})"

    def format_exported(self, output_path: str | Path) -> str:
        """Format the export success message.

        Args:
            output_path: Path where the replay was exported.

        Returns:
            Formatted string confirming export.
        """
        return f"Exported replay context to: {output_path}"

    @staticmethod
    def format_not_found(identifier: str, show_hint: bool = True) -> str:
        """Format the error message when a replay is not found.

        Args:
            identifier: The identifier that was used to look up the replay.
            show_hint: If True, include a hint to list replays.

        Returns:
            Formatted error message.
        """
        msg = f"Error: No replay found matching '{identifier}'"
        if show_hint:
            msg += "\nUse `cookiecutter replay list` to see available replays."
        return msg

    @staticmethod
    def format_ambiguous(identifier: str, candidates: list["ReplayFile"]) -> str:
        """Format the error message when multiple replays match.

        Args:
            identifier: The identifier that matched multiple replays.
            candidates: List of matching replay files.

        Returns:
            Formatted error message with all candidates.
        """
        if all(r.short_id().startswith(identifier) for r in candidates):
            short_ids = ", ".join(r.short_id() for r in candidates)
            return (
                f"Error: Multiple replays match ID '{identifier}': {short_ids}. "
                "Use a more specific ID."
            )

        options = "\n".join(
            f"  - {r.display_name()} ({r.short_id()})"
            for r in candidates
        )
        return (
            f"Error: Multiple replays match '{identifier}':\n{options}\n"
            "Use the full display name or short ID."
        )

    @staticmethod
    def format_list(replays: list["ReplayFile"], verbose: bool = False) -> str:
        """Format a list of replays for display.

        Args:
            replays: List of replay files to format.
            verbose: If True, include detailed information for each replay.

        Returns:
            Formatted string listing all replays.
        """
        if not replays:
            return "No replay files found."

        lines = [f"{len(replays)} replay file(s):"]
        for i, replay in enumerate(replays, 1):
            if verbose:
                lines.append(f"\n--- Replay #{i} ---")
                lines.append(replay.format_info(verbose=True))
                lines.append(f"File: {replay.file_name()}")
            else:
                line = f"  {i:2d}. [{replay.short_id()}] {replay.display_name()}"
                line += f"  ({replay.created_at[:19]})"
                if replay.version == "0.0":
                    line += "  [legacy]"
                lines.append(line)
        return "\n".join(lines)


class ReplayStore:
    """Manages a directory of replay files.

    Aggregate root for all replay operations. All replay operations
    (list/get/remove/export) must go through this interface.
    """

    def __init__(self, replay_dir: Path | str) -> None:
        """Initialize the store with a directory path.

        Note: Does NOT create the directory until an operation needs it.
        """
        self._replay_dir_str = str(replay_dir)
        self.replay_dir = Path(replay_dir)

    def _ensure_dir(self) -> None:
        """Ensure the replay directory exists."""
        make_sure_path_exists(self._replay_dir_str)

    def list_all(self) -> list[ReplayFile]:
        """List all replay files in the store.

        Returns:
            List of ReplayFile objects, sorted by creation time (newest first).
            Invalid or corrupted files are skipped.
        """
        replays: list[ReplayFile] = []
        if not self.replay_dir.exists():
            return replays
        for file_path in self.replay_dir.glob(f"*{OLD_FORMAT_SUFFIX}"):
            if file_path.is_file():
                try:
                    replay = ReplayFile.from_path(file_path)
                    replays.append(replay)
                except InvalidReplayError:
                    continue
        return sorted(replays, key=lambda r: r.created_at, reverse=True)

    def filter(
        self,
        template_name: str | None = None,
        checkout: str | None = None,
        directory: str | None = None,
        template_source: str | None = None,
    ) -> list[ReplayFile]:
        """Filter replays by exact field matching.

        All provided fields must match exactly. None fields are ignored.
        No guessing or fuzzy matching.

        Args:
            template_name: Exact template name to match.
            checkout: Exact checkout (branch/tag/commit) to match.
            directory: Exact subdirectory to match.
            template_source: Exact template source URL/path to match.

        Returns:
            List of matching ReplayFile objects.
        """
        filter_identity = ReplayIdentity(
            template_name=template_name or "",
            template_source=template_source,
            checkout=checkout,
            directory=directory,
        )
        return [
            r for r in self.list_all()
            if r.identity.is_superset_of(filter_identity)
        ]

    def get(self, short_id: str) -> ReplayFile:
        """Get a replay by its short unique ID.

        Args:
            short_id: Short ID (first 8 chars of unique_id) or full unique_id.

        Returns:
            The matching ReplayFile.

        Raises:
            ReplayNotFoundError: If no replay matches the ID.
            AmbiguousReplayError: If multiple replays match the ID prefix.
        """
        matches = [
            r for r in self.list_all()
            if r.identity.unique_id().startswith(short_id)
        ]
        if not matches:
            raise ReplayNotFoundError(f"No replay found with ID '{short_id}'")
        if len(matches) > 1:
            ids = [r.short_id() for r in matches]
            raise AmbiguousReplayError(
                f"Multiple replays match ID '{short_id}': {', '.join(ids)}. "
                "Use a more specific ID."
            )
        return matches[0]

    def get_by_identity(self, identity: ReplayIdentity) -> ReplayFile:
        """Get a replay by exact identity match.

        Args:
            identity: Exact identity to match.

        Returns:
            The matching ReplayFile.

        Raises:
            ReplayNotFoundError: If no replay matches the identity.
        """
        for replay in self.list_all():
            if replay.identity.matches(identity):
                return replay
        raise ReplayNotFoundError(
            f"No replay found for identity {identity.display_name()}"
        )

    def resolve(self, identifier: str) -> ReplayFile:
        """Resolve a user-provided identifier to a replay.

        Tries interpretation in this order:
        1. Short/unique ID
        2. Exact display name match
        3. Template name (if unambiguous)

        Args:
            identifier: User-provided identifier (ID, display name, or template name).

        Returns:
            The resolved ReplayFile.

        Raises:
            ReplayNotFoundError: If no replay matches.
            AmbiguousReplayError: If multiple replays match and cannot be disambiguated.
        """
        all_replays = self.list_all()

        try:
            return self.get(identifier)
        except ReplayNotFoundError:
            pass

        name_matches = [
            r for r in all_replays
            if r.display_name() == identifier
        ]
        if len(name_matches) == 1:
            return name_matches[0]
        if len(name_matches) > 1:
            ids = [r.short_id() for r in name_matches]
            raise AmbiguousReplayError(
                f"Multiple replays have name '{identifier}': {', '.join(ids)}. "
                "Use the short ID to disambiguate."
            )

        template_matches = [
            r for r in all_replays
            if r.identity.template_name == identifier
        ]
        if len(template_matches) == 1:
            return template_matches[0]
        if len(template_matches) > 1:
            options = [f"{r.display_name()} ({r.short_id()})" for r in template_matches]
            raise AmbiguousReplayError(
                f"Multiple replays for template '{identifier}':\n"
                + "\n".join(f"  - {o}" for o in options)
                + "\nUse the full display name or short ID."
            )

        raise ReplayNotFoundError(f"No replay found matching '{identifier}'")

    def save(
        self,
        template_name: str,
        context: dict[str, Any],
        template_source: str | None = None,
        checkout: str | None = None,
        directory: str | None = None,
        include_metadata: bool = False,
    ) -> Path:
        """Save a replay context.

        Args:
            template_name: Name of the template.
            context: The context dictionary to save.
            template_source: Original source URL/path of the template.
            checkout: Branch/tag/commit used.
            directory: Subdirectory within the template repo.
            include_metadata: If True, save in new format with metadata.
                If False, save in old format for backward compatibility.

        Returns:
            Path to the saved file.

        Raises:
            ValueError: If context doesn't contain 'cookiecutter' key.
        """
        if "cookiecutter" not in context:
            raise ValueError("Context is required to contain a 'cookiecutter' key")

        self._ensure_dir()

        identity = ReplayIdentity(
            template_name=template_name,
            template_source=template_source,
            checkout=checkout,
            directory=directory,
        )

        if include_metadata:
            replay = ReplayFile(identity=identity, context=context)
            file_path = self.replay_dir / replay.file_name()
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(replay.to_dict(), f, indent=2)
        else:
            file_path = self.replay_dir / f"{template_name}{OLD_FORMAT_SUFFIX}"
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(context, f, indent=2)

        return file_path

    def load(
        self,
        template_name: str,
        checkout: str | None = None,
        directory: str | None = None,
    ) -> dict[str, Any]:
        """Load a replay context by template name (backward compatible).

        Tries exact identity match first, falls back to old-style file name.

        Args:
            template_name: Template name to look up.
            checkout: Optional checkout for exact match.
            directory: Optional directory for exact match.

        Returns:
            The loaded context dictionary.

        Raises:
            FileNotFoundError: If no replay file is found.
        """
        if checkout or directory:
            identity = ReplayIdentity(
                template_name=template_name,
                checkout=checkout,
                directory=directory,
            )
            try:
                replay = self.get_by_identity(identity)
                return replay.context
            except ReplayNotFoundError:
                pass

        file_path = self.replay_dir / f"{template_name}{OLD_FORMAT_SUFFIX}"
        if not file_path.exists():
            raise FileNotFoundError(f"Replay file not found: {file_path}")

        replay = ReplayFile.from_path(file_path)
        return replay.context

    def remove(self, short_id: str) -> ReplayFile:
        """Remove a replay by short ID.

        Args:
            short_id: Short unique identifier of the replay to remove.

        Returns:
            The removed ReplayFile.

        Raises:
            ReplayNotFoundError: If no replay matches the ID.
            AmbiguousReplayError: If multiple replays match the ID.
        """
        replay = self.get(short_id)
        replay.delete(self.replay_dir)
        return replay

    def export(self, short_id: str, output_path: Path | str) -> Path:
        """Export a replay to a JSON file at the given path.

        Args:
            short_id: Short unique identifier of the replay to export.
            output_path: Path to write the exported JSON file.

        Returns:
            Path to the exported file.

        Raises:
            ReplayNotFoundError: If no replay matches the ID.
            AmbiguousReplayError: If multiple replays match the ID.
        """
        replay = self.get(short_id)
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(replay.context, f, indent=2)
        return output_path

    def export_all(self, output_dir: Path | str) -> list[Path]:
        """Export all replays to a directory.

        Args:
            output_dir: Directory to write exported files.

        Returns:
            List of paths to the exported files.
        """
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        exported: list[Path] = []
        for replay in self.list_all():
            file_name = f"{replay.display_name()}-{replay.short_id()}.json"
            safe_name = re.sub(r"[^\w\-\.@:]", "_", file_name)
            file_path = output_dir / safe_name
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(replay.context, f, indent=2)
            exported.append(file_path)
        return exported

    def purge(self) -> int:
        """Remove all replay files.

        Returns:
            Number of files removed.
        """
        count = 0
        for replay in self.list_all():
            replay.delete(self.replay_dir)
            count += 1
        return count

    def __iter__(self) -> Iterator[ReplayFile]:
        """Iterate over all replays."""
        return iter(self.list_all())

    def __len__(self) -> int:
        """Return number of replays."""
        return len(self.list_all())


def get_file_name(replay_dir: Path | str, template_name: str) -> str:
    """Get the name of file (backward compatible)."""
    suffix = '.json' if not template_name.endswith('.json') else ''
    file_name = f'{template_name}{suffix}'
    return os.path.join(str(replay_dir), file_name)


def dump(
    replay_dir: Path | str,
    template_name: str,
    context: dict[str, Any],
    template_source: str | None = None,
    checkout: str | None = None,
    directory: str | None = None,
    include_metadata: bool = False,
) -> None:
    """Write json data to file (backward compatible)."""
    if "cookiecutter" not in context:
        raise ValueError("Context is required to contain a 'cookiecutter' key")

    replay_file = get_file_name(str(replay_dir), template_name)
    make_sure_path_exists(str(replay_dir))

    if include_metadata:
        identity = ReplayIdentity(
            template_name=template_name,
            template_source=template_source,
            checkout=checkout,
            directory=directory,
        )
        replay_obj = ReplayFile(identity=identity, context=context)
        data_to_dump = replay_obj.to_dict()
    else:
        data_to_dump = context

    with open(replay_file, 'w', encoding='utf-8') as f:
        json.dump(data_to_dump, f, indent=2)


def load(
    replay_dir: Path | str,
    template_name: str,
    checkout: str | None = None,
    directory: str | None = None,
) -> dict[str, Any]:
    """Read json data from file (backward compatible)."""
    if checkout or directory:
        store = ReplayStore(replay_dir)
        try:
            return store.load(
                template_name=template_name,
                checkout=checkout,
                directory=directory,
            )
        except ReplayNotFoundError:
            pass

    replay_file = get_file_name(str(replay_dir), template_name)
    with open(replay_file, encoding='utf-8') as f:
        context = json.load(f)

    if "cookiecutter" not in context:
        raise ValueError("Context is required to contain a 'cookiecutter' key")

    return context


class CommandRouter:
    """Routes command line arguments to the appropriate subcommand.

    Encapsulates the logic for distinguishing between:
    - `cookiecutter replay ...` (replay subcommands)
    - `cookiecutter create ...` (explicit create subcommand)
    - `cookiecutter <template> ...` (legacy template invocation, routed to create)

    This is a pure logic component, fully testable without Click integration.
    """

    REPLAY_SUBCOMMANDS = {"list", "show", "remove", "export", "purge"}

    def __init__(self, known_subcommands: set[str] | None = None) -> None:
        """Initialize the router.

        Args:
            known_subcommands: Set of known subcommand names.
                Defaults to {'create', 'replay'}.
        """
        self.known_subcommands = known_subcommands or {"create", "replay"}

    def route(self, args: list[str]) -> tuple[str, list[str]]:
        """Route the given arguments to the appropriate subcommand.

        Args:
            args: List of command line arguments (excluding the program name
                and global options).

        Returns:
            Tuple of (subcommand_name, remaining_args).

        Examples:
            >>> router = CommandRouter()
            >>> router.route(['replay', 'list'])
            ('replay', ['list'])
            >>> router.route(['create', 'my-template'])
            ('create', ['my-template'])
            >>> router.route(['my-template', 'key=value'])
            ('create', ['my-template', 'key=value'])
            >>> router.route([])
            ('', [])
        """
        if not args:
            return ("", [])

        first_arg = args[0]

        if first_arg == "replay":
            return self._route_replay(args)

        if first_arg in self.known_subcommands:
            return (first_arg, args[1:])

        if first_arg.startswith("-"):
            return ("", args)

        return ("create", args)

    def _route_replay(self, args: list[str]) -> tuple[str, list[str]]:
        """Route replay subcommand arguments.

        Args:
            args: Arguments starting with 'replay'.

        Returns:
            Tuple of ('replay', remaining_args).
        """
        return ("replay", args[1:])

    def is_replay_subcommand(self, subcmd: str) -> bool:
        """Check if a string is a known replay subcommand.

        Args:
            subcmd: Subcommand name to check.

        Returns:
            True if the subcommand is a known replay subcommand.
        """
        return subcmd in self.REPLAY_SUBCOMMANDS

    def is_known_subcommand(self, cmd: str) -> bool:
        """Check if a string is a known top-level subcommand.

        Args:
            cmd: Command name to check.

        Returns:
            True if the command is a known top-level subcommand.
        """
        return cmd in self.known_subcommands
