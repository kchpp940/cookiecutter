"""Backward-compatibility re-exports from ``cookiecutter.deprecation``.

.. deprecated::
    Prefer importing from ``cookiecutter.deprecation`` instead.  This
    module exists only so that existing imports continue to work.

Usage::

    # Old (still works, but prefer new):
    from cookiecutter._deprecated import ReplayStore

    # New (preferred):
    from cookiecutter.deprecation import ReplayStore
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