"""Central deprecation registry and migration guide generation.

This module owns the registry data structure and provides read-only access
via ``get_deprecation_map``.  It also hosts ``migration_guide`` which
renders human-readable migration documentation from the registry.

Write access to the registry is provided by ``register_only`` — a silent
register that does not emit warnings.  Warning-emitting registration
functions live in :mod:`cookiecutter.deprecation.legacy_wrappers`.
"""

from __future__ import annotations

from typing import Any

from cookiecutter.deprecation.data_models import DeprecationInfo, VALID_CATEGORIES

# ---------------------------------------------------------------------------
# Internal registry
# ---------------------------------------------------------------------------

_DEPRECATION_REGISTRY: dict[str, DeprecationInfo] = {}


def _register_deprecation(info: DeprecationInfo) -> None:
    _DEPRECATION_REGISTRY[info.key] = info


def register_only(
    deprecated_name: str,
    *,
    module: str,
    removed_in: str,
    use_instead: str,
    category: str = "",
    extra_note: str = "",
) -> None:
    """Register a deprecation entry without emitting a warning.

    Use this for planned deprecations that are documented but not yet
    enforced at runtime, or for entries whose warning is emitted from
    inside a domain method.

    :param deprecated_name: Name of the deprecated API.
    :param module: Module where the deprecated API lives.
    :param removed_in: Version in which the API will be removed.
    :param use_instead: Fully-qualified name of the replacement.
    :param category: Functional domain (replay, cache, hook, context).
    :param extra_note: Optional additional guidance.
    """
    info = DeprecationInfo(
        deprecated_name=deprecated_name,
        module=module,
        removed_in=removed_in,
        use_instead=use_instead,
        category=category,
        extra_note=extra_note,
    )
    _register_deprecation(info)


# ---------------------------------------------------------------------------
# Public read access
# ---------------------------------------------------------------------------


def get_deprecation_map() -> dict[str, DeprecationInfo]:
    """Return a copy of the full deprecation registry.

    This is the central reference for all deprecated APIs in Cookiecutter.
    Each entry contains the deprecated name, module, removal version,
    replacement API, category, and optional guidance.

    Returns:
        A dict mapping fully-qualified deprecated names to their DeprecationInfo.
    """
    return dict(_DEPRECATION_REGISTRY)


# ---------------------------------------------------------------------------
# Migration guide
# ---------------------------------------------------------------------------


def _migration_example(entry: DeprecationInfo) -> dict[str, str] | None:
    """Generate a before/after code example for a deprecation entry."""
    key = entry.key

    if key == "cookiecutter.generate._run_hook_from_repo_dir":
        return {
            "before": (
                "from cookiecutter.generate import _run_hook_from_repo_dir\n"
                "_run_hook_from_repo_dir("
                "repo_dir, 'pre_gen_project', project_dir, context, False)"
            ),
            "after": (
                "from cookiecutter.hooks import run_hook_from_repo_dir\n"
                "run_hook_from_repo_dir("
                "repo_dir, 'pre_gen_project', project_dir, context, False)"
            ),
        }

    if key == "cookiecutter.replay.dump":
        return {
            "before": (
                "from cookiecutter.replay import dump\n"
                "dump(replay_dir, 'my-template', context)"
            ),
            "after": (
                "from cookiecutter.deprecation.domain import ReplayStore\n"
                "ReplayStore.dump(replay_dir, 'my-template', context)"
            ),
        }

    if key == "cookiecutter.replay.load":
        return {
            "before": (
                "from cookiecutter.replay import load\n"
                "context = load(replay_dir, 'my-template')"
            ),
            "after": (
                "from cookiecutter.deprecation.domain import ReplayStore\n"
                "context = ReplayStore.load(replay_dir, 'my-template')"
            ),
        }

    if key == "cookiecutter.replay.get_file_name":
        return {
            "before": (
                "from cookiecutter.replay import get_file_name\n"
                "path = get_file_name(replay_dir, 'my-template')"
            ),
            "after": (
                "from cookiecutter.deprecation.domain import ReplayStore\n"
                "path = ReplayStore.get_file_name(replay_dir, 'my-template')"
            ),
        }

    if key == "cookiecutter.prompt.prompt_and_delete":
        return {
            "before": (
                "from cookiecutter.prompt import prompt_and_delete\n"
                "prompt_and_delete(cached_path, no_input=False)"
            ),
            "after": (
                "from cookiecutter.deprecation.domain import CacheManager\n"
                "CacheManager.prompt_and_delete(cached_path, no_input=False)"
            ),
        }

    if "choose_nested_template (old-style 'template' key)" in entry.deprecated_name:
        return {
            "before": (
                "# cookiecutter.json uses old-style 'template' key:\n"
                '{\n'
                '  "template": ["(./subdir1) Option 1", "(./subdir2) Option 2"]\n'
                '}'
            ),
            "after": (
                "# cookiecutter.json uses new-style 'templates' key:\n"
                '{\n'
                '  "templates": {\n'
                '    "Option 1": {"path": "./subdir1"},\n'
                '    "Option 2": {"path": "./subdir2"}\n'
                "  }\n"
                "}"
            ),
        }

    return None


def migration_guide(*, category: str | None = None) -> str:
    """Return a human-readable migration guide for deprecated APIs.

    Groups deprecations by category and provides clear before/after
    guidance derived from the registry.  Useful for release notes,
    changelogs, and developer documentation.

    :param category: If provided, only include entries for this category.
        Must be one of: replay, cache, hook, context.
    :returns: A formatted string with migration guidance.
    """
    if category is not None and category not in VALID_CATEGORIES:
        raise ValueError(
            f"Invalid category '{category}'. "
            f"Must be one of {sorted(VALID_CATEGORIES)}."
        )

    entries = sorted(
        _DEPRECATION_REGISTRY.values(),
        key=lambda e: (e.category or "zzz", e.module, e.deprecated_name),
    )

    if category is not None:
        entries = [e for e in entries if e.category == category]

    if not entries:
        return "No deprecations registered."

    lines: list[str] = []
    lines.append("# Cookiecutter Deprecation Migration Guide")
    lines.append("")
    lines.append(
        "> Auto-generated from `cookiecutter.deprecation.registry.get_deprecation_map()`."
    )
    lines.append("")

    current_cat: str | None = None
    for entry in entries:
        cat = entry.category or "uncategorized"
        if cat != current_cat:
            current_cat = cat
            lines.append("")
            lines.append(f"## {cat.upper()}")
            lines.append("")

        lines.append(f"### `{entry.module}.{entry.deprecated_name}`")
        lines.append("")
        lines.append(f"- **Removed in:** {entry.removed_in}")
        lines.append(f"- **Use instead:** `{entry.use_instead}`")
        if entry.extra_note:
            lines.append(f"- **Notes:** {entry.extra_note}")
        lines.append("")

        example = _migration_example(entry)
        if example:
            lines.append("**Migration example:**")
            lines.append("")
            lines.append("```python")
            lines.append("# Before (deprecated)")
            lines.append(example["before"])
            lines.append("")
            lines.append("# After (use this instead)")
            lines.append(example["after"])
            lines.append("```")
            lines.append("")

    return "\n".join(lines)