"""
cookiecutter.replay.

Deprecated module-level functions. Use ``cookiecutter._deprecated.ReplayStore``
instead.  The functions in this module are thin forwarding wrappers that
emit a ``DeprecationWarning`` before delegating to ``ReplayStore``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from cookiecutter.deprecation import ReplayStore, forward_to

if TYPE_CHECKING:
    from pathlib import Path

get_file_name = forward_to(
    old_func_name="get_file_name",
    new_func=ReplayStore.get_file_name,
    removed_in="3.0.0",
    module="cookiecutter.replay",
    category="replay",
)

dump = forward_to(
    old_func_name="dump",
    new_func=ReplayStore.dump,
    removed_in="3.0.0",
    module="cookiecutter.replay",
    category="replay",
)

load = forward_to(
    old_func_name="load",
    new_func=ReplayStore.load,
    removed_in="3.0.0",
    module="cookiecutter.replay",
    category="replay",
)