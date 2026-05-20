"""Internal compatibility aliases for production code.

This module provides *silent* aliases that bind old-style names directly
to the new domain-class methods without emitting DeprecationWarning.
Production code (``main.py``, ``vcs.py``, ``zipfile.py``, etc.) pulls
its internal names from this single namespace so the compatibility layer
has exactly one entry point instead of scattered ad-hoc bindings.

External callers who import the deprecated module-level names (e.g.
``cookiecutter.replay.dump``) go through the ``forward_to()`` wrappers
in :mod:`cookiecutter.deprecation.legacy_wrappers` which DO emit
warnings.  Internal callers use these aliases so they don't get spammed
by their own deprecation warnings.

Usage in production code::

    from cookiecutter.deprecation.aliases import CompatibilityAliases
    dump = CompatibilityAliases.dump
"""

from __future__ import annotations

from cookiecutter.deprecation.domain import (
    CacheManager,
    ContextBuilder,
    ReplayStore,
)


class CompatibilityAliases:
    """Single source of truth for internal compatibility aliases.

    Every attribute on this class is a module-level name that production
    code uses internally without triggering deprecation warnings.  When a
    domain class method signature changes, update only this class.
    """

    dump = ReplayStore.dump
    load = ReplayStore.load
    choose_nested_template = ContextBuilder.choose_nested_template
    prompt_and_delete = CacheManager.prompt_and_delete