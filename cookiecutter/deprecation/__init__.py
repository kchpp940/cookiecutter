"""Centralized deprecation management for Cookiecutter.

This package is the single source of truth for all deprecated APIs, their
compatibility forwarding, and migration guidance.  Instead of scattering
deprecation warnings and compatibility shims across multiple modules, all
deprecation logic lives here.

Architecture
------------

The package is organized into four modules, each with a single
responsibility:

- ``data_models``   — ``DeprecationInfo`` and category constants.
- ``registry``       — central registry, ``get_deprecation_map``,
                     ``register_only``, and ``migration_guide``.
- ``legacy_wrappers`` — outward-facing deprecation utilities:
                     ``deprecated``, ``forward_to``, ``emit_deprecation``.
- ``domain``         — the new canonical implementations
                     (``ReplayStore``, ``CacheManager``, ``HookRunner``,
                     ``ContextBuilder``).
- ``aliases``        — ``CompatibilityAliases``: silent internal bindings
                     that production code uses without triggering warnings.

Usage
-----

For a new deprecated API, register it and create a forwarding wrapper::

    from cookiecutter.deprecation.legacy_wrappers import forward_to
    from cookiecutter.deprecation.domain import ReplayStore

    my_old_func = forward_to(
        old_func_name="my_old_func",
        new_func=ReplayStore.my_new_method,
        removed_in="3.0.0",
        module="cookiecutter.my_module",
        category="replay",
    )

Inside production code, use the silent alias instead::

    from cookiecutter.deprecation.aliases import CompatibilityAliases
    my_func = CompatibilityAliases.my_new_method
"""

from cookiecutter.deprecation.data_models import DeprecationInfo, VALID_CATEGORIES
from cookiecutter.deprecation.registry import (
    get_deprecation_map,
    migration_guide,
    register_only,
)
from cookiecutter.deprecation.legacy_wrappers import (
    deprecated,
    emit_deprecation,
    forward_to,
)
from cookiecutter.deprecation.domain import (
    CacheManager,
    ContextBuilder,
    HookRunner,
    ReplayStore,
    cache_manager,
    context_builder,
    hook_runner,
    replay_store,
)
from cookiecutter.deprecation.aliases import CompatibilityAliases

__all__ = [
    "DeprecationInfo",
    "VALID_CATEGORIES",
    "get_deprecation_map",
    "migration_guide",
    "register_only",
    "deprecated",
    "emit_deprecation",
    "forward_to",
    "ReplayStore",
    "CacheManager",
    "HookRunner",
    "ContextBuilder",
    "replay_store",
    "cache_manager",
    "hook_runner",
    "context_builder",
    "CompatibilityAliases",
]


# ---------------------------------------------------------------------------
# Pre-register all known deprecation entries at import time so that
# ``get_deprecation_map()`` always returns the full picture, even before
# the first deprecated API is called.
# ---------------------------------------------------------------------------


def _register_all() -> None:
    """Register all deprecation entries at module load."""
    # -- replay --
    register_only(
        deprecated_name="dump",
        module="cookiecutter.replay",
        removed_in="3.0.0",
        use_instead="cookiecutter.deprecation.domain.ReplayStore.dump",
        category="replay",
        extra_note=(
            "ReplayStore.dump() is the new canonical API. "
            "The module-level cookiecutter.replay.dump will continue to "
            "work via forwarding."
        ),
    )
    register_only(
        deprecated_name="load",
        module="cookiecutter.replay",
        removed_in="3.0.0",
        use_instead="cookiecutter.deprecation.domain.ReplayStore.load",
        category="replay",
        extra_note=(
            "ReplayStore.load() is the new canonical API. "
            "The module-level cookiecutter.replay.load will continue to "
            "work via forwarding."
        ),
    )
    register_only(
        deprecated_name="get_file_name",
        module="cookiecutter.replay",
        removed_in="3.0.0",
        use_instead="cookiecutter.deprecation.domain.ReplayStore.get_file_name",
        category="replay",
        extra_note=(
            "ReplayStore.get_file_name() is the new canonical API. "
            "The module-level cookiecutter.replay.get_file_name will continue "
            "to work via forwarding."
        ),
    )

    # -- cache --
    register_only(
        deprecated_name="prompt_and_delete",
        module="cookiecutter.prompt",
        removed_in="3.0.0",
        use_instead="cookiecutter.deprecation.domain.CacheManager.prompt_and_delete",
        category="cache",
        extra_note=(
            "CacheManager.prompt_and_delete() is the new canonical API. "
            "The module-level cookiecutter.prompt.prompt_and_delete will "
            "continue to work via forwarding."
        ),
    )


_register_all()