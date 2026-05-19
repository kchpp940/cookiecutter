"""Summary collection for cookiecutter generation process."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal


class EventType(Enum):
    """Types of events that can be emitted during generation."""

    TEMPLATE_SOURCE = "template_source"
    PROJECT_DIR = "project_dir"
    REPLAY_FILE = "replay_file"
    REPLAY_SKIPPED = "replay_skipped"
    HOOK_EXECUTED = "hook_executed"
    HOOK_SKIPPED = "hook_skipped"
    FILE_CREATED = "file_created"
    FILE_SKIPPED = "file_skipped"
    FILE_COPIED = "file_copied"
    FILE_RENDERED = "file_rendered"


@dataclass
class SummaryEvent:
    """A single event emitted during generation.

    :param is_planned: True if this is a planned event (dry-run),
        False if it actually happened.
    """

    event_type: EventType
    data: Any = None
    is_planned: bool = False


@dataclass
class FileStats:
    """File statistics for a generation process."""

    created: int = 0
    skipped: int = 0
    copied: int = 0
    rendered: int = 0

    @property
    def total(self) -> int:
        """Get total number of files."""
        return self.created + self.skipped + self.copied + self.rendered

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "created": self.created,
            "skipped": self.skipped,
            "copied": self.copied,
            "rendered": self.rendered,
            "total": self.total,
        }


@dataclass
class GenerationSummary:
    """Aggregated summary of a cookiecutter generation process.

    Separates planned (dry-run) and actual statistics.
    """

    mode: Literal["execute", "dry_run"] = "execute"
    template_source: str = ""
    project_dir: str = ""
    replay_file: str = ""
    replay_skipped: bool = False
    hooks_executed: list[str] = field(default_factory=list)
    hooks_planned: list[str] = field(default_factory=list)
    hooks_skipped: list[str] = field(default_factory=list)
    files_actual: FileStats = field(default_factory=FileStats)
    files_planned: FileStats = field(default_factory=FileStats)

    def to_dict(self) -> dict[str, Any]:
        """Convert summary to a dictionary."""
        return {
            "mode": self.mode,
            "template_source": self.template_source,
            "project_dir": self.project_dir,
            "replay_file": self.replay_file,
            "replay_skipped": self.replay_skipped,
            "hooks_executed": self.hooks_executed,
            "hooks_planned": self.hooks_planned,
            "hooks_skipped": self.hooks_skipped,
            "files_actual": self.files_actual.to_dict(),
            "files_planned": self.files_planned.to_dict(),
        }

    def to_json(self, indent: int = 2) -> str:
        """Convert summary to a JSON string."""
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    def format_text(self) -> str:
        """Format summary as human-readable text for terminal output.

        Returns a formatted string that works for both execute and dry_run modes.
        CLI should use this instead of building its own output.
        """
        lines = []
        lines.append("=" * 60)
        if self.mode == "dry_run":
            lines.append("Generation Summary (DRY-RUN)")
        else:
            lines.append("Generation Summary")
        lines.append("=" * 60)
        lines.append(f"Mode: {self.mode}")
        lines.append(f"Template Source: {self.template_source}")
        lines.append(f"Project Directory: {self.project_dir}")

        if self.replay_file:
            lines.append(f"Replay File: {self.replay_file}")
        elif self.replay_skipped:
            lines.append("Replay: Skipped (not used)")

        if self.mode == "dry_run":
            if self.hooks_planned:
                lines.append(f"Hooks Planned: {', '.join(self.hooks_planned)}")
            else:
                lines.append("Hooks Planned: None")
            if self.hooks_skipped:
                lines.append(f"Hooks Skipped: {', '.join(self.hooks_skipped)}")
            lines.append(f"Files Planned to Create: {self.files_planned.created}")
            lines.append(f"Files Planned to Copy: {self.files_planned.copied}")
            lines.append(f"Files Planned to Render: {self.files_planned.rendered}")
        else:
            if self.hooks_executed:
                lines.append(f"Hooks Executed: {', '.join(self.hooks_executed)}")
            else:
                lines.append("Hooks Executed: None")
            if self.hooks_skipped:
                lines.append(f"Hooks Skipped: {', '.join(self.hooks_skipped)}")
            lines.append(f"Files Created: {self.files_actual.created}")
            lines.append(f"Files Skipped: {self.files_actual.skipped}")
            lines.append(f"Files Copied: {self.files_actual.copied}")
            lines.append(f"Files Rendered: {self.files_actual.rendered}")

        lines.append("=" * 60)
        return "\n".join(lines)


@dataclass
class GenerationResult:
    """Result of a cookiecutter generation.

    Returned when `summary=True` is passed to `cookiecutter()`.
    """

    project_dir: str
    summary: GenerationSummary

    def __str__(self) -> str:
        """Return the project directory string representation."""
        return self.project_dir

    def __fspath__(self) -> str:
        """Return the file system path for os.PathLike compatibility."""
        return self.project_dir


class SummaryCollector:
    """Collects events during generation and aggregates them into a summary."""

    def __init__(self, is_dry_run: bool = False) -> None:
        self._events: list[SummaryEvent] = []
        self._summary = GenerationSummary()
        self._is_dry_run = is_dry_run
        self._summary.mode = "dry_run" if is_dry_run else "execute"

    def emit(self, event_type: EventType, data: Any = None, is_planned: bool | None = None) -> None:
        """Emit an event to be collected.

        :param event_type: Type of the event.
        :param data: Optional data associated with the event.
        :param is_planned: If True, mark as planned event (dry-run).
            If False, mark as actual event.
            If None (default), use the collector's default.
        """
        planned = is_planned if is_planned is not None else self._is_dry_run
        event = SummaryEvent(event_type=event_type, data=data, is_planned=planned)
        self._events.append(event)
        self._aggregate(event)

    def _aggregate(self, event: SummaryEvent) -> None:
        """Aggregate a single event into the summary."""
        stats = self._summary.files_planned if event.is_planned else self._summary.files_actual
        hooks_list = self._summary.hooks_planned if event.is_planned else self._summary.hooks_executed

        if event.event_type == EventType.TEMPLATE_SOURCE:
            self._summary.template_source = event.data or ""
        elif event.event_type == EventType.PROJECT_DIR:
            self._summary.project_dir = event.data or ""
        elif event.event_type == EventType.REPLAY_FILE:
            self._summary.replay_file = event.data or ""
        elif event.event_type == EventType.REPLAY_SKIPPED:
            self._summary.replay_skipped = True
        elif event.event_type == EventType.HOOK_EXECUTED:
            if event.data and event.data not in hooks_list:
                hooks_list.append(event.data)
        elif event.event_type == EventType.HOOK_SKIPPED:
            if event.data and event.data not in self._summary.hooks_skipped:
                self._summary.hooks_skipped.append(event.data)
        elif event.event_type == EventType.FILE_CREATED:
            stats.created += 1
        elif event.event_type == EventType.FILE_SKIPPED:
            stats.skipped += 1
        elif event.event_type == EventType.FILE_COPIED:
            stats.copied += 1
        elif event.event_type == EventType.FILE_RENDERED:
            stats.rendered += 1

    @property
    def summary(self) -> GenerationSummary:
        """Get the aggregated summary."""
        return self._summary

    @property
    def events(self) -> list[SummaryEvent]:
        """Get all collected events."""
        return list(self._events)


class GenerationExecutionContext:
    """Execution context for a cookiecutter generation process.

    Encapsulates all state needed during generation including the summary
    collector. This allows nested templates and hooks to share the same
    collector without exposing it to the public API.
    """

    def __init__(
        self,
        template: str,
        checkout: str | None = None,
        no_input: bool = False,
        extra_context: dict[str, Any] | None = None,
        replay: bool | str | None = None,
        overwrite_if_exists: bool = False,
        output_dir: str = '.',
        config_file: str | None = None,
        default_config: bool = False,
        password: str | None = None,
        directory: str | None = None,
        skip_if_file_exists: bool = False,
        accept_hooks: bool = True,
        keep_project_on_failure: bool = False,
        dry_run: bool = False,
    ) -> None:
        self.template = template
        self.checkout = checkout
        self.no_input = no_input
        self.extra_context = extra_context
        self.replay = replay
        self.overwrite_if_exists = overwrite_if_exists
        self.output_dir = output_dir
        self.config_file = config_file
        self.default_config = default_config
        self.password = password
        self.directory = directory
        self.skip_if_file_exists = skip_if_file_exists
        self.accept_hooks = accept_hooks
        self.keep_project_on_failure = keep_project_on_failure
        self.dry_run = dry_run
        self._collector = SummaryCollector(is_dry_run=dry_run)
        self._project_dir: str | None = None

    def emit(self, event_type: EventType, data: Any = None, is_planned: bool | None = None) -> None:
        """Emit an event to the collector.

        :param event_type: Type of the event.
        :param data: Optional data associated with the event.
        :param is_planned: Override the planned/actual flag for this event.
        """
        self._collector.emit(event_type, data, is_planned)

    @property
    def collector(self) -> SummaryCollector:
        """Get the summary collector."""
        return self._collector

    @property
    def summary(self) -> GenerationSummary:
        """Get the aggregated summary."""
        return self._collector.summary

    @property
    def project_dir(self) -> str | None:
        """Get the project directory once generation is complete."""
        return self._project_dir

    @project_dir.setter
    def project_dir(self, value: str) -> None:
        """Set the project directory."""
        self._project_dir = value
