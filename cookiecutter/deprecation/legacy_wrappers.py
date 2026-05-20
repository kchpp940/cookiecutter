"""Legacy API wrappers — deprecated entry points that emit warnings.

This module provides the outward-facing deprecation utilities:

- ``deprecated``      — decorator to mark a function as deprecated.
- ``forward_to``      — create a wrapper that forwards to a new function
                        while emitting a DeprecationWarning.
- ``emit_deprecation`` — emit a warning from an inline code path and
                        register the entry.

All wrappers register their metadata in the central registry owned by
:mod:`cookiecutter.deprecation.registry`.
"""

from __future__ import annotations

import functools
import inspect
import warnings
from typing import Any, Callable

from cookiecutter.deprecation.data_models import DeprecationInfo
from cookiecutter.deprecation.registry import _register_deprecation


def deprecated(
    removed_in: str,
    use_instead: str,
    *,
    category: str = "",
    module: str | None = None,
    extra_note: str = "",
    stacklevel: int = 2,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator to mark a function as deprecated.

    Wraps the decorated function so that calling it emits a
    DeprecationWarning.  The deprecation is automatically registered
    in the central map.

    :param removed_in: Version in which the API will be removed.
    :param use_instead: Fully-qualified name of the replacement API.
    :param category: Functional domain (replay, cache, hook, context).
    :param module: Module name (auto-detected if not provided).
    :param extra_note: Optional additional migration guidance.
    :param stacklevel: Stack level for warnings.warn (default 2).
    """

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        mod = module or func.__module__
        info = DeprecationInfo(
            deprecated_name=func.__name__,
            module=mod,
            removed_in=removed_in,
            use_instead=use_instead,
            category=category,
            extra_note=extra_note,
        )
        _register_deprecation(info)

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            warnings.warn(info.message(), DeprecationWarning, stacklevel=stacklevel)
            return func(*args, **kwargs)

        wrapper.__deprecated_info__ = info  # type: ignore[attr-defined]
        return wrapper

    return decorator


def forward_to(
    old_func_name: str,
    new_func: Callable[..., Any],
    *,
    removed_in: str,
    module: str,
    category: str = "",
    extra_note: str = "",
    stacklevel: int = 2,
) -> Callable[..., Any]:
    """Create a deprecated compatibility wrapper that forwards to a new function.

    This is the primary pattern for keeping old API names working while
    emitting deprecation warnings.  The wrapper transparently delegates all
    arguments to the new function and registers the deprecation centrally.

    :param old_func_name: Name of the deprecated function.
    :param new_func: The replacement function to forward calls to.
    :param removed_in: Version in which the API will be removed.
    :param module: Module where the deprecated wrapper lives.
    :param category: Functional domain (replay, cache, hook, context).
    :param extra_note: Optional additional migration guidance.
    :param stacklevel: Stack level for warnings.warn (default 2).

    :returns: A callable that emits DeprecationWarning then delegates to new_func.
    """
    use_instead = f"{new_func.__module__}.{new_func.__qualname__}"
    info = DeprecationInfo(
        deprecated_name=old_func_name,
        module=module,
        removed_in=removed_in,
        use_instead=use_instead,
        category=category,
        extra_note=extra_note,
    )
    _register_deprecation(info)

    try:
        sig = inspect.signature(new_func)
    except (ValueError, TypeError):
        sig = None

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        warnings.warn(info.message(), DeprecationWarning, stacklevel=stacklevel)
        return new_func(*args, **kwargs)

    wrapper.__name__ = old_func_name
    wrapper.__qualname__ = old_func_name
    wrapper.__module__ = module
    wrapper.__doc__ = (
        f"Deprecated: Use :func:`{use_instead}` instead. "
        f"Will be removed in {removed_in}."
    )
    if sig is not None:
        wrapper.__signature__ = sig  # type: ignore[attr-defined]
    wrapper.__deprecated_info__ = info  # type: ignore[attr-defined]
    return wrapper


def emit_deprecation(
    deprecated_name: str,
    *,
    module: str,
    removed_in: str,
    use_instead: str,
    category: str = "",
    extra_note: str = "",
    stacklevel: int = 2,
) -> None:
    """Emit a deprecation warning and register it in the central map.

    Use this for inline deprecation paths (e.g., conditional branches in
    existing functions) rather than full function wrappers.  The
    deprecation metadata is registered so it appears in
    ``get_deprecation_map()``.

    :param deprecated_name: Name of the deprecated API.
    :param module: Module where the deprecated API lives.
    :param removed_in: Version in which the API will be removed.
    :param use_instead: Fully-qualified name of the replacement.
    :param category: Functional domain (replay, cache, hook, context).
    :param extra_note: Optional additional guidance.
    :param stacklevel: Stack level for warnings.warn.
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
    warnings.warn(info.message(), DeprecationWarning, stacklevel=stacklevel)