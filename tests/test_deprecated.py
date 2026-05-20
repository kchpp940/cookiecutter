"""Tests for the centralized deprecation management module."""

from __future__ import annotations

import os
import warnings
from pathlib import Path

import pytest

from cookiecutter._deprecated import (
    DeprecationInfo,
    deprecated,
    emit_deprecation,
    forward_to,
    get_deprecation_map,
    migration_guide,
    register_only,
    VALID_CATEGORIES,
)


def _sample_new_func(x: int, y: str = "default") -> str:
    return f"{x}-{y}"


class TestDeprecationInfo:
    def test_message_without_extra_note(self) -> None:
        info = DeprecationInfo(
            deprecated_name="old_func",
            module="cookiecutter.old_module",
            removed_in="3.0.0",
            use_instead="cookiecutter.new_module.new_func",
        )
        msg = info.message()
        assert "old_func" in msg
        assert "cookiecutter.old_module" in msg
        assert "3.0.0" in msg
        assert "cookiecutter.new_module.new_func" in msg

    def test_message_with_extra_note(self) -> None:
        info = DeprecationInfo(
            deprecated_name="old_func",
            module="cookiecutter.old_module",
            removed_in="3.0.0",
            use_instead="cookiecutter.new_module.new_func",
            extra_note="See migration guide for details.",
        )
        msg = info.message()
        assert "See migration guide for details." in msg

    def test_key_property(self) -> None:
        info = DeprecationInfo(
            deprecated_name="old_func",
            module="cookiecutter.old_module",
            removed_in="3.0.0",
            use_instead="cookiecutter.new_module.new_func",
        )
        assert info.key == "cookiecutter.old_module.old_func"

    def test_invalid_category_raises(self) -> None:
        with pytest.raises(ValueError, match="Invalid category"):
            DeprecationInfo(
                deprecated_name="old_func",
                module="cookiecutter.old_module",
                removed_in="3.0.0",
                use_instead="cookiecutter.new_module.new_func",
                category="invalid_cat",
            )

    def test_valid_categories(self) -> None:
        for cat in ("replay", "cache", "hook", "context"):
            info = DeprecationInfo(
                deprecated_name="old_func",
                module="cookiecutter.old_module",
                removed_in="3.0.0",
                use_instead="cookiecutter.new_module.new_func",
                category=cat,
            )
            assert info.category == cat


class TestForwardTo:
    def test_forward_to_emits_deprecation_warning(self) -> None:
        wrapper = forward_to(
            old_func_name="old_api",
            new_func=_sample_new_func,
            removed_in="3.0.0",
            module="cookiecutter.test_module",
        )
        with pytest.deprecated_call():
            result = wrapper(42, y="hello")
        assert result == "42-hello"

    def test_forward_to_registers_in_map(self) -> None:
        wrapper = forward_to(
            old_func_name="registered_api",
            new_func=_sample_new_func,
            removed_in="3.0.0",
            module="cookiecutter.test_module",
        )
        deprecation_map = get_deprecation_map()
        assert "cookiecutter.test_module.registered_api" in deprecation_map

    def test_forward_to_preserves_metadata(self) -> None:
        wrapper = forward_to(
            old_func_name="meta_api",
            new_func=_sample_new_func,
            removed_in="3.0.0",
            module="cookiecutter.test_module",
        )
        assert wrapper.__name__ == "meta_api"
        assert wrapper.__module__ == "cookiecutter.test_module"
        assert "3.0.0" in wrapper.__doc__

    def test_forward_to_with_category(self) -> None:
        wrapper = forward_to(
            old_func_name="cat_api",
            new_func=_sample_new_func,
            removed_in="3.0.0",
            module="cookiecutter.test_module",
            category="hook",
        )
        assert wrapper.__deprecated_info__.category == "hook"  # type: ignore[attr-defined]


class TestDeprecatedDecorator:
    def test_deprecated_decorator_emits_warning(self) -> None:
        @deprecated(
            removed_in="3.0.0",
            use_instead="cookiecutter.new_module.new_func",
        )
        def my_old_func(a: int) -> int:
            return a * 2

        with pytest.deprecated_call():
            result = my_old_func(5)
        assert result == 10

    def test_deprecated_decorator_registers_in_map(self) -> None:
        @deprecated(
            removed_in="3.0.0",
            use_instead="cookiecutter.new_module.new_func",
            module="cookiecutter.test_module",
        )
        def decorated_func() -> str:
            return "ok"

        deprecation_map = get_deprecation_map()
        assert "cookiecutter.test_module.decorated_func" in deprecation_map

    def test_deprecated_decorator_with_category(self) -> None:
        @deprecated(
            removed_in="3.0.0",
            use_instead="cookiecutter.new_module.new_func",
            module="cookiecutter.test_module",
            category="context",
        )
        def cat_decorated_func() -> str:
            return "ok"

        deprecation_map = get_deprecation_map()
        info = deprecation_map["cookiecutter.test_module.cat_decorated_func"]
        assert info.category == "context"


class TestEmitDeprecation:
    def test_emit_deprecation_emits_warning(self) -> None:
        with pytest.deprecated_call():
            emit_deprecation(
                deprecated_name="inline_old_api",
                module="cookiecutter.test_module",
                removed_in="3.0.0",
                use_instead="cookiecutter.new_module.new_func",
                stacklevel=1,
            )

    def test_emit_deprecation_registers_in_map(self) -> None:
        emit_deprecation(
            deprecated_name="inline_registered_api",
            module="cookiecutter.test_module",
            removed_in="3.0.0",
            use_instead="cookiecutter.new_module.new_func",
            stacklevel=1,
        )
        deprecation_map = get_deprecation_map()
        assert "cookiecutter.test_module.inline_registered_api" in deprecation_map


class TestRegisterOnly:
    def test_register_only_does_not_emit_warning(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            register_only(
                deprecated_name="planned_deprecation",
                module="cookiecutter.test_module",
                removed_in="4.0.0",
                use_instead="cookiecutter.future_module.new_func",
            )

    def test_register_only_appears_in_map(self) -> None:
        register_only(
            deprecated_name="planned_visible",
            module="cookiecutter.test_module",
            removed_in="4.0.0",
            use_instead="cookiecutter.future_module.new_func",
            category="replay",
        )
        deprecation_map = get_deprecation_map()
        info = deprecation_map["cookiecutter.test_module.planned_visible"]
        assert info.removed_in == "4.0.0"
        assert info.category == "replay"


class TestGetDeprecationMap:
    def test_map_contains_pre_registered_entries(self) -> None:
        import cookiecutter.generate  # noqa: F401

        deprecation_map = get_deprecation_map()
        assert len(deprecation_map) > 0
        assert "cookiecutter.generate._run_hook_from_repo_dir" in deprecation_map

    def test_map_contains_all_categories(self) -> None:
        deprecation_map = get_deprecation_map()
        categories_found = {
            info.category for info in deprecation_map.values() if info.category
        }
        expected = {"replay", "cache", "hook", "context"}
        assert expected.issubset(categories_found)

    def test_map_returns_copy(self) -> None:
        map1 = get_deprecation_map()
        map2 = get_deprecation_map()
        assert map1 is not map2
        assert map1 == map2


class TestMigrationGuide:
    def test_migration_guide_returns_string(self) -> None:
        guide = migration_guide()
        assert isinstance(guide, str)
        assert "3.0.0" in guide

    def test_migration_guide_filter_by_category(self) -> None:
        guide = migration_guide(category="hook")
        assert "## HOOK" in guide
        assert "## REPLAY" not in guide

    def test_migration_guide_invalid_category_raises(self) -> None:
        with pytest.raises(ValueError, match="Invalid category"):
            migration_guide(category="invalid")

    def test_migration_guide_includes_use_instead(self) -> None:
        guide = migration_guide()
        assert "Use instead" in guide


class TestIntegrationWithGenerate:
    def test_generate_module_has_deprecated_wrapper(self) -> None:
        from cookiecutter import generate

        assert hasattr(generate, '_run_hook_from_repo_dir')
        assert callable(generate._run_hook_from_repo_dir)  # noqa: SLF001
        assert hasattr(generate._run_hook_from_repo_dir, '__deprecated_info__')  # noqa: SLF001

    def test_generate_wrapper_still_works(self) -> None:
        from cookiecutter import generate

        cwd = os.getcwd()
        repo_dir = os.path.join(cwd, "tests/test-shellhooks/")
        with pytest.deprecated_call():
            generate._run_hook_from_repo_dir(  # noqa: SLF001
                repo_dir=repo_dir,
                hook_name="pre_gen_project",
                project_dir=Path(repo_dir),
                context={},
                delete_project_on_failure=False,
            )

    def test_generate_deprecation_info_has_category(self) -> None:
        from cookiecutter import generate

        info = generate._run_hook_from_repo_dir.__deprecated_info__  # noqa: SLF001
        assert info.category == "hook"


class TestValidCategories:
    def test_valid_categories_are_frozen(self) -> None:
        assert isinstance(VALID_CATEGORIES, frozenset)
        assert VALID_CATEGORIES == {"replay", "cache", "hook", "context"}


# ===================================================================
# Domain class integration tests
# ===================================================================


class TestReplayStore:
    def test_replay_store_get_file_name(self) -> None:
        from cookiecutter._deprecated import ReplayStore

        store = ReplayStore()
        result = store.get_file_name("/tmp/replay", "my_template")
        assert result == "/tmp/replay/my_template.json"

    def test_replay_store_get_file_name_with_json_suffix(self) -> None:
        from cookiecutter._deprecated import ReplayStore

        store = ReplayStore()
        result = store.get_file_name("/tmp/replay", "my_template.json")
        assert result == "/tmp/replay/my_template.json"

    def test_replay_store_dump_and_load(self, tmp_path) -> None:
        from cookiecutter._deprecated import ReplayStore

        store = ReplayStore()
        context = {"cookiecutter": {"name": "test"}}
        replay_dir = tmp_path / "replay"
        store.dump(str(replay_dir), "my_template", context)
        loaded = store.load(str(replay_dir), "my_template")
        assert loaded == context

    def test_replay_store_dump_raises_without_cookiecutter_key(self, tmp_path) -> None:
        from cookiecutter._deprecated import ReplayStore

        store = ReplayStore()
        with pytest.raises(ValueError, match="cookiecutter key"):
            store.dump(str(tmp_path), "my_template", {"other": "data"})

    def test_replay_store_load_raises_without_cookiecutter_key(self, tmp_path) -> None:
        from cookiecutter._deprecated import ReplayStore

        import json

        store = ReplayStore()
        replay_file = tmp_path / "my_template.json"
        replay_file.write_text(json.dumps({"other": "data"}))
        with pytest.raises(ValueError, match="cookiecutter key"):
            store.load(str(tmp_path), "my_template")


class TestCacheManager:
    def test_cache_manager_no_input_returns_true(self, tmp_path) -> None:
        from cookiecutter._deprecated import CacheManager

        cache = CacheManager()
        fake_path = tmp_path / "nonexistent_file.txt"
        fake_path.write_text("data")
        result = cache.prompt_and_delete(str(fake_path), no_input=True)
        assert result is True
        assert not fake_path.exists()

    def test_cache_manager_singleton(self) -> None:
        from cookiecutter._deprecated import CacheManager, cache_manager

        assert isinstance(cache_manager, CacheManager)


class TestHookRunner:
    def test_hook_runner_run_from_repo_dir(self) -> None:
        from cookiecutter._deprecated import HookRunner

        runner = HookRunner()
        assert callable(runner.run_from_repo_dir)

    def test_hook_runner_singleton(self) -> None:
        from cookiecutter._deprecated import HookRunner, hook_runner

        assert isinstance(hook_runner, HookRunner)


class TestContextBuilder:
    def test_context_builder_singleton(self) -> None:
        from cookiecutter._deprecated import ContextBuilder, context_builder

        assert isinstance(context_builder, ContextBuilder)

    def test_choose_nested_template_new_style(self, tmp_path) -> None:
        from cookiecutter._deprecated import ContextBuilder

        builder = ContextBuilder()
        subdir = tmp_path / "subdir1"
        subdir.mkdir()
        context = {
            "cookiecutter": {
                "templates": {
                    "Option 1": {"path": "./subdir1"},
                    "Option 2": {"path": "./subdir2"},
                }
            }
        }
        result = builder.choose_nested_template(context, str(tmp_path), no_input=True)
        assert str(subdir) == result

    def test_choose_nested_template_old_style_emits_warning(self, tmp_path) -> None:
        from cookiecutter._deprecated import ContextBuilder

        builder = ContextBuilder()
        subdir = tmp_path / "mysubdir"
        subdir.mkdir()
        context = {
            "cookiecutter": {
                "template": ["(./mysubdir) Option 1"]
            }
        }
        with pytest.deprecated_call():
            result = builder.choose_nested_template(context, str(tmp_path), no_input=True)
        assert str(subdir) == result

    def test_choose_nested_template_old_style_registers_in_map(self, tmp_path) -> None:
        from cookiecutter._deprecated import ContextBuilder, get_deprecation_map

        builder = ContextBuilder()
        subdir = tmp_path / "mysubdir2"
        subdir.mkdir()
        context = {
            "cookiecutter": {
                "template": ["(./mysubdir2) Option 1"]
            }
        }
        with pytest.deprecated_call():
            builder.choose_nested_template(context, str(tmp_path), no_input=True)

        deprecation_map = get_deprecation_map()
        keys = [k for k in deprecation_map if "old-style" in k]
        assert len(keys) > 0


class TestForwardingWrappers:
    def test_replay_dump_emits_warning(self, tmp_path) -> None:
        from cookiecutter import replay

        context = {"cookiecutter": {"name": "test"}}
        with pytest.deprecated_call():
            replay.dump(str(tmp_path), "my_template", context)
        loaded = replay.load(str(tmp_path), "my_template")
        assert loaded == context

    def test_replay_dump_has_deprecated_info(self) -> None:
        from cookiecutter import replay

        assert hasattr(replay.dump, '__deprecated_info__')
        info = replay.dump.__deprecated_info__
        assert info.category == "replay"
        assert info.module == "cookiecutter.replay"

    def test_replay_load_has_deprecated_info(self) -> None:
        from cookiecutter import replay

        assert hasattr(replay.load, '__deprecated_info__')
        info = replay.load.__deprecated_info__
        assert info.category == "replay"
        assert "ReplayStore.load" in info.use_instead

    def test_replay_get_file_name_has_deprecated_info(self) -> None:
        from cookiecutter import replay

        assert hasattr(replay.get_file_name, '__deprecated_info__')
        info = replay.get_file_name.__deprecated_info__
        assert info.category == "replay"

    def test_prompt_and_delete_emits_warning(self, tmp_path) -> None:
        from cookiecutter import prompt

        fake_path = tmp_path / "cached_file.txt"
        fake_path.write_text("data")
        with pytest.deprecated_call():
            result = prompt.prompt_and_delete(str(fake_path), no_input=True)
        assert result is True
        assert not fake_path.exists()

    def test_prompt_choose_nested_template_forwards(self, tmp_path) -> None:
        from cookiecutter import prompt

        subdir = tmp_path / "subdir1"
        subdir.mkdir()
        context = {
            "cookiecutter": {
                "templates": {
                    "Option 1": {"path": "./subdir1"},
                }
            }
        }
        result = prompt.choose_nested_template(
            context, str(tmp_path), no_input=True
        )
        assert str(subdir) == result


class TestMigrationGuideIntegration:
    def test_migration_guide_includes_hook_entry(self) -> None:
        import cookiecutter.generate  # noqa: F401

        guide = migration_guide()
        assert "## HOOK" in guide
        assert "_run_hook_from_repo_dir" in guide
        assert "HookRunner" in guide

    def test_migration_guide_includes_replay_entries(self) -> None:
        import cookiecutter.replay  # noqa: F401

        guide = migration_guide(category="replay")
        assert "## REPLAY" in guide
        assert "ReplayStore" in guide

    def test_migration_guide_includes_cache_entries(self) -> None:
        guide = migration_guide(category="cache")
        assert "## CACHE" in guide
        assert "CacheManager" in guide

    def test_migration_guide_includes_context_entries(self, tmp_path) -> None:
        from cookiecutter._deprecated import ContextBuilder

        subdir = tmp_path / "mysubdir3"
        subdir.mkdir()
        context = {
            "cookiecutter": {
                "template": ["(./mysubdir3) Option 1"]
            }
        }
        with pytest.deprecated_call():
            ContextBuilder().choose_nested_template(context, str(tmp_path), no_input=True)

        guide = migration_guide(category="context")
        assert "## CONTEXT" in guide
        assert "old-style" in guide.lower()

    def test_migration_guide_has_code_examples(self) -> None:
        import cookiecutter.replay  # noqa: F401

        guide = migration_guide()
        assert "```python" in guide
        assert "Before (deprecated)" in guide
        assert "After (use this instead)" in guide