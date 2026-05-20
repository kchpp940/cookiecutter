"""Data model for deprecation metadata.

This is the foundation of the deprecation system.  ``DeprecationInfo`` is
defined here so both the registry and the legacy wrappers can depend on it
without pulling in the full system.
"""

from __future__ import annotations

from dataclasses import dataclass


_CATEGORY_REPLAY = "replay"
_CATEGORY_CACHE = "cache"
_CATEGORY_HOOK = "hook"
_CATEGORY_CONTEXT = "context"

VALID_CATEGORIES = frozenset(
    {_CATEGORY_REPLAY, _CATEGORY_CACHE, _CATEGORY_HOOK, _CATEGORY_CONTEXT}
)


@dataclass(frozen=True)
class DeprecationInfo:
    """Immutable metadata for a single deprecated API.

    Attributes:
        deprecated_name: The name of the deprecated function, method, or key.
        module: The module where the deprecated API lives.
        removed_in: Version string when the API will be removed (e.g. "3.0.0").
        use_instead: Fully-qualified name of the replacement API.
        category: Functional domain (replay, cache, hook, context).
        extra_note: Optional additional migration guidance.
    """

    deprecated_name: str
    module: str
    removed_in: str
    use_instead: str
    category: str = ""
    extra_note: str = ""

    def __post_init__(self) -> None:
        if self.category and self.category not in VALID_CATEGORIES:
            raise ValueError(
                f"Invalid category '{self.category}'. "
                f"Must be one of {sorted(VALID_CATEGORIES)}."
            )

    @property
    def key(self) -> str:
        """Fully-qualified key used in the registry."""
        return f"{self.module}.{self.deprecated_name}"

    def message(self) -> str:
        """Return a formatted deprecation warning message."""
        msg = (
            f"'{self.deprecated_name}' from '{self.module}' is deprecated "
            f"and will be removed in version {self.removed_in}. "
            f"Use '{self.use_instead}' instead."
        )
        if self.extra_note:
            msg += f" {self.extra_note}"
        return msg