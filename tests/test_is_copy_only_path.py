"""Verify correct work of copy-without-render path matching functions."""

from collections import OrderedDict

import pytest
from jinja2 import Environment, StrictUndefined

from cookiecutter.exceptions import InvalidCopyWithoutRenderPattern
from cookiecutter.generate import (
    _copy_only_candidates,
    _normalize_copy_path,
    _render_copy_pattern,
    is_copy_only_path,
)


@pytest.fixture
def context():
    """Fixture. Provide a cookiecutter context with copy_without_render patterns."""
    return OrderedDict([
        ('cookiecutter', OrderedDict([
            ('project_slug', 'my_project'),
            ('repo_name', 'my-repo'),
            ('_copy_without_render', [
                '*.txt',
                'rendered/not_rendered.yml',
                'my_project-rendered/README.md',
                'nested/dir/*.bin',
                '{{cookiecutter.repo_name}}-not-rendered',
            ]),
        ])),
    ])


@pytest.fixture
def env():
    """Fixture. Provide a Jinja2 environment with StrictUndefined.

    This matches the StrictEnvironment used in actual cookiecutter execution.
    """
    return Environment(undefined=StrictUndefined)


class TestNormalizeCopyPath:
    """Test `_normalize_copy_path` helper function."""

    def test_forward_slash_unchanged(self):
        """Test paths with forward slashes are unchanged."""
        assert _normalize_copy_path('path/to/file.txt') == 'path/to/file.txt'

    def test_backslash_converted(self):
        """Test Windows backslashes are converted to forward slashes."""
        assert _normalize_copy_path('path\\to\\file.txt') == 'path/to/file.txt'

    def test_mixed_separators(self):
        """Test mixed separators are normalized."""
        assert _normalize_copy_path('path/to\\file.txt') == 'path/to/file.txt'

    def test_leading_dot_slash_removed(self):
        """Test leading './' prefix is removed."""
        assert _normalize_copy_path('./path/to/file.txt') == 'path/to/file.txt'

    def test_leading_dot_slash_with_backslash(self):
        """Test leading './' with backslash is handled correctly."""
        assert _normalize_copy_path('.\\path\\to\\file.txt') == 'path/to/file.txt'

    def test_no_leading_dot_slash(self):
        """Test paths without './' prefix are unchanged."""
        assert _normalize_copy_path('path/to/file.txt') == 'path/to/file.txt'

    def test_root_path(self):
        """Test paths starting with '/' are unchanged."""
        assert _normalize_copy_path('/absolute/path.txt') == '/absolute/path.txt'


class TestRenderCopyPattern:
    """Test `_render_copy_pattern` helper function."""

    def test_pattern_without_template(self, context, env):
        """Test patterns without Jinja2 syntax are unchanged."""
        assert _render_copy_pattern('*.txt', context, env) == '*.txt'
        assert _render_copy_pattern('path/to/file.yml', context, env) == 'path/to/file.yml'

    def test_pattern_with_template(self, context, env):
        """Test patterns with Jinja2 syntax are rendered."""
        assert _render_copy_pattern(
            '{{cookiecutter.repo_name}}-not-rendered',
            context,
            env,
        ) == 'my-repo-not-rendered'

    def test_pattern_with_backslash(self, context, env):
        """Test patterns with backslashes are normalized."""
        assert _render_copy_pattern(
            '{{cookiecutter.repo_name}}\\not-rendered',
            context,
            env,
        ) == 'my-repo/not-rendered'

    def test_invalid_template_syntax(self, context, env):
        """Test invalid template syntax raises InvalidCopyWithoutRenderPattern."""
        with pytest.raises(InvalidCopyWithoutRenderPattern) as exc_info:
            _render_copy_pattern('{{invalid', context, env)
        assert exc_info.value.pattern == '{{invalid'
        assert "Invalid _copy_without_render pattern" in str(exc_info.value)

    def test_undefined_variable(self, context, env):
        """Test undefined variable returns normalized original."""
        assert _render_copy_pattern(
            '{{undefined_var}}/file.txt',
            context,
            env,
        ) == '{{undefined_var}}/file.txt'


class TestCopyOnlyCandidates:
    """Test `_copy_only_candidates` helper function."""

    def test_no_copy_without_render_key(self):
        """Test returns empty list when key is missing."""
        ctx = {'cookiecutter': {}}
        assert _copy_only_candidates(ctx) == []

    def test_empty_patterns_list(self):
        """Test returns empty list when patterns list is empty."""
        ctx = {'cookiecutter': {'_copy_without_render': []}}
        assert _copy_only_candidates(ctx) == []

    def test_without_env(self, context):
        """Test returns only normalized original patterns when no env."""
        candidates = _copy_only_candidates(context)
        assert '*.txt' in candidates
        assert 'rendered/not_rendered.yml' in candidates
        assert 'my_project-rendered/README.md' in candidates
        assert 'nested/dir/*.bin' in candidates
        assert '{{cookiecutter.repo_name}}-not-rendered' in candidates

    def test_with_env(self, context, env):
        """Test returns both original and rendered patterns when env provided."""
        candidates = _copy_only_candidates(context, env)
        assert '*.txt' in candidates
        assert 'rendered/not_rendered.yml' in candidates
        assert 'my_project-rendered/README.md' in candidates
        assert 'nested/dir/*.bin' in candidates
        assert '{{cookiecutter.repo_name}}-not-rendered' in candidates
        assert 'my-repo-not-rendered' in candidates

    def test_no_duplicates(self, context, env):
        """Test no duplicate patterns in candidates."""
        ctx = {
            'cookiecutter': {
                '_copy_without_render': [
                    '*.txt',
                    '*.txt',
                ],
            },
        }
        candidates = _copy_only_candidates(ctx, env)
        assert candidates.count('*.txt') == 1


class TestIsCopyOnlyPath:
    """Test `is_copy_only_path` function with various path patterns."""

    def test_empty_candidates_list(self, context, env):
        """Test return False when candidates list is empty."""
        assert is_copy_only_path('any/file.txt', [], context, env) is False

    def test_match_file_extension(self, context, env):
        """Test matching files by extension."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path('README.txt', candidates, context, env) is True
        assert is_copy_only_path('src/main.txt', candidates, context, env) is True
        assert is_copy_only_path('README.rst', candidates, context, env) is False

    def test_match_specific_path(self, context, env):
        """Test matching specific file paths."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path('rendered/not_rendered.yml', candidates, context, env) is True
        assert is_copy_only_path('rendered/other.yml', candidates, context, env) is False

    def test_match_rendered_path(self, context, env):
        """Test matching rendered paths when env is provided."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path(
            '{{cookiecutter.repo_name}}-not-rendered',
            candidates,
            context,
            env,
        ) is True
        assert is_copy_only_path(
            'my-repo-not-rendered',
            candidates,
            context,
            env,
        ) is True

    def test_match_rendered_project_slug_path(self, context, env):
        """Test matching paths with rendered project_slug."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path(
            'my_project-rendered/README.md',
            candidates,
            context,
            env,
        ) is True

    def test_windows_separator_in_path(self, context, env):
        """Test matching paths with Windows separators."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path('rendered\\not_rendered.yml', candidates, context, env) is True
        assert is_copy_only_path('my_project-rendered\\README.md', candidates, context, env) is True

    def test_windows_separator_in_pattern(self, env):
        """Test matching when patterns contain Windows separators."""
        ctx = {
            'cookiecutter': {
                '_copy_without_render': ['rendered\\not_rendered.yml'],
            },
        }
        candidates = _copy_only_candidates(ctx, env)
        assert is_copy_only_path('rendered/not_rendered.yml', candidates, ctx, env) is True
        assert is_copy_only_path('rendered\\not_rendered.yml', candidates, ctx, env) is True

    def test_nested_directory_pattern(self, context, env):
        """Test matching nested directory patterns."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path('nested/dir/file.bin', candidates, context, env) is True
        assert is_copy_only_path('nested/other/file.bin', candidates, context, env) is False

    def test_pattern_with_wildcard_in_path(self, env):
        """Test matching patterns with wildcards in path."""
        ctx = {
            'cookiecutter': {
                '_copy_without_render': ['nested/*/*.bin'],
            },
        }
        candidates = _copy_only_candidates(ctx, env)
        assert is_copy_only_path('nested/dir/file.bin', candidates, ctx, env) is True
        assert is_copy_only_path('nested/other/file.bin', candidates, ctx, env) is True
        assert is_copy_only_path('nested/file.bin', candidates, ctx, env) is False

    def test_path_with_dot_slash_prefix(self, context, env):
        """Test matching paths with './' prefix."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path('./README.txt', candidates, context, env) is True
        assert is_copy_only_path('./rendered/not_rendered.yml', candidates, context, env) is True

    def test_directory_match(self, context, env):
        """Test matching directory patterns."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path(
            '{{cookiecutter.repo_name}}-not-rendered',
            candidates,
            context,
            env,
        ) is True
        assert is_copy_only_path(
            'my-repo-not-rendered',
            candidates,
            context,
            env,
        ) is True
        assert is_copy_only_path('other-dir', candidates, context, env) is False

    def test_no_env_provided(self, context):
        """Test behavior when env is not provided."""
        candidates = _copy_only_candidates(context)
        assert is_copy_only_path('README.txt', candidates, context) is True
        assert is_copy_only_path(
            '{{cookiecutter.repo_name}}-not-rendered',
            candidates,
            context,
        ) is True

    def test_invalid_template_in_path(self, context, env):
        """Test handling of invalid template syntax in path."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path('{{invalid', candidates, context, env) is False

    def test_undefined_variable_in_path(self, context, env):
        """Test handling of undefined variables in path."""
        candidates = _copy_only_candidates(context, env)
        assert is_copy_only_path('{{undefined_var}}/file.yml', candidates, context, env) is False
