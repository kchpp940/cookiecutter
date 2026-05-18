"""test_replay."""

import json
import os
import re
import tempfile

import pytest

from cookiecutter import exceptions, main, replay
from cookiecutter.replay import ReplayIdentity


def test_replay_identity_basic() -> None:
    """Test ReplayIdentity creation and hash_input."""
    identity = ReplayIdentity(
        template='https://github.com/user/repo',
        repo_dir='/path/to/repo',
        checkout='main',
        directory='subdir',
    )
    assert identity.template == 'https://github.com/user/repo'
    assert identity.repo_dir == '/path/to/repo'
    assert identity.checkout == 'main'
    assert identity.directory == 'subdir'
    assert 'template=https://github.com/user/repo' in identity.hash_input
    assert 'repo_dir=/path/to/repo' in identity.hash_input
    assert 'checkout=main' in identity.hash_input
    assert 'directory=subdir' in identity.hash_input


def test_replay_identity_defaults() -> None:
    """Test ReplayIdentity with optional fields."""
    identity = ReplayIdentity(template='local-template', repo_dir='/path/to/template')
    assert identity.checkout is None
    assert identity.directory is None
    assert 'template=local-template' in identity.hash_input
    assert 'repo_dir=/path/to/template' in identity.hash_input


def test_slug_github_https() -> None:
    """Test slug generation for GitHub HTTPS URL."""
    identity = ReplayIdentity(
        template='https://github.com/cookiecutter/cookiecutter',
        repo_dir='/path/to/repo',
    )
    assert identity.slug == 'cookiecutter-cookiecutter'


def test_slug_github_https_with_git_suffix() -> None:
    """Test slug generation for GitHub HTTPS URL with .git suffix."""
    identity = ReplayIdentity(
        template='https://github.com/cookiecutter/cookiecutter.git',
        repo_dir='/path/to/repo',
    )
    assert identity.slug == 'cookiecutter-cookiecutter'


def test_slug_github_ssh() -> None:
    """Test slug generation for GitHub SSH URL."""
    identity = ReplayIdentity(
        template='git@github.com:cookiecutter/cookiecutter.git',
        repo_dir='/path/to/repo',
    )
    assert identity.slug == 'cookiecutter-cookiecutter'


def test_slug_local_path() -> None:
    """Test slug generation for local path."""
    identity = ReplayIdentity(
        template='/path/to/my-template',
        repo_dir='/path/to/repo',
    )
    assert identity.slug == 'my-template'


def test_slug_fallback() -> None:
    """Test slug fallback when basename is empty."""
    identity = ReplayIdentity(
        template='/',
        repo_dir='/path/to/repo',
    )
    assert identity.slug == 'template'


def test_hash_includes_all_fields() -> None:
    """Test that hash changes when ANY identity field changes."""
    base = ReplayIdentity(
        template='https://github.com/user/repo',
        repo_dir='/path/to/repo',
        checkout='main',
        directory='subdir',
    )
    base_hash = replay._generate_hash(base)

    diff_template = ReplayIdentity(
        template='https://github.com/user/other',
        repo_dir='/path/to/repo',
        checkout='main',
        directory='subdir',
    )
    assert replay._generate_hash(diff_template) != base_hash

    diff_repo_dir = ReplayIdentity(
        template='https://github.com/user/repo',
        repo_dir='/path/to/other',
        checkout='main',
        directory='subdir',
    )
    assert replay._generate_hash(diff_repo_dir) != base_hash

    diff_checkout = ReplayIdentity(
        template='https://github.com/user/repo',
        repo_dir='/path/to/repo',
        checkout='develop',
        directory='subdir',
    )
    assert replay._generate_hash(diff_checkout) != base_hash

    diff_directory = ReplayIdentity(
        template='https://github.com/user/repo',
        repo_dir='/path/to/repo',
        checkout='main',
        directory='other',
    )
    assert replay._generate_hash(diff_directory) != base_hash


def test_hash_is_fixed_length() -> None:
    """Test that hash is always 16 characters."""
    identity = ReplayIdentity(
        template='https://github.com/user/repo',
        repo_dir='/path/to/repo',
        checkout='main',
    )
    hash_str = replay._generate_hash(identity)
    assert len(hash_str) == 16
    assert re.match(r'^[a-f0-9]{16}$', hash_str)


def test_new_filename_format() -> None:
    """Test that new filename follows slug-hash.json format."""
    identity = ReplayIdentity(
        template='https://github.com/cookiecutter/cookiecutter',
        repo_dir='/path/to/repo',
        checkout='main',
    )
    file_path = replay._get_new_file_name('replay_dir', identity)
    file_name = os.path.basename(file_path)

    assert file_name.endswith('.json')
    parts = file_name[:-5].split('-')
    assert len(parts) >= 2
    assert parts[0] == 'cookiecutter'
    assert parts[1] == 'cookiecutter'
    assert re.match(r'^[a-f0-9]{16}$', parts[-1])


def test_get_new_file_name_sanitizes_slashes() -> None:
    """Template names with slashes should be properly sanitized."""
    identity = ReplayIdentity(
        template='path/to/template-name', repo_dir='/path/to/template-name'
    )
    replay_file_path = replay._get_new_file_name('foo', identity)
    file_name = os.path.basename(replay_file_path)
    assert '/' not in file_name
    assert '\\' not in file_name


def test_get_new_file_name_stable() -> None:
    """Same inputs should always generate the same file name."""
    identity = ReplayIdentity(
        template='https://github.com/user/repo',
        repo_dir='/path/to/repo',
        checkout='main',
        directory='subdir',
    )
    path1 = replay._get_new_file_name('replay_dir', identity)
    path2 = replay._get_new_file_name('replay_dir', identity)
    assert path1 == path2


def test_get_legacy_file_name() -> None:
    """Test legacy filename generation."""
    identity = ReplayIdentity(template='test', repo_dir='/path/to/some-repo-dir')
    legacy_path = replay._get_legacy_file_name('replay_dir', identity)
    assert legacy_path == os.path.join('replay_dir', 'some-repo-dir.json')


def test_load_fallback_to_legacy() -> None:
    """Test that load() falls back to legacy file when new file doesn't exist."""
    with tempfile.TemporaryDirectory() as tmpdir:
        identity = ReplayIdentity(
            template='test-template', repo_dir='/path/to/fake-repo-dir'
        )
        context = {'cookiecutter': {'project_name': 'Test', 'version': '1.0.0'}}

        legacy_file = os.path.join(tmpdir, 'fake-repo-dir.json')
        with open(legacy_file, 'w', encoding='utf-8') as f:
            json.dump(context, f)

        loaded = replay.load(tmpdir, identity)
        assert loaded == context


def test_load_prefers_new_over_legacy() -> None:
    """Test that load() prefers new-style file over legacy if both exist."""
    with tempfile.TemporaryDirectory() as tmpdir:
        identity = ReplayIdentity(
            template='test-template', repo_dir='/path/to/fake-repo-dir'
        )
        new_context = {'cookiecutter': {'project_name': 'New', 'version': '2.0.0'}}
        legacy_context = {'cookiecutter': {'project_name': 'Old', 'version': '1.0.0'}}

        replay.dump(tmpdir, identity, new_context)

        legacy_file = os.path.join(tmpdir, 'fake-repo-dir.json')
        with open(legacy_file, 'w', encoding='utf-8') as f:
            json.dump(legacy_context, f)

        loaded = replay.load(tmpdir, identity)
        assert loaded == new_context


def test_dump_never_overwrites_legacy() -> None:
    """Test that dump() NEVER writes to or modifies legacy files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        identity = ReplayIdentity(
            template='test-template', repo_dir='/path/to/fake-repo-dir'
        )
        context = {'cookiecutter': {'project_name': 'Test', 'version': '1.0.0'}}
        legacy_content = 'LEGACY CONTENT THAT SHOULD NOT CHANGE'

        legacy_file = os.path.join(tmpdir, 'fake-repo-dir.json')
        with open(legacy_file, 'w', encoding='utf-8') as f:
            f.write(legacy_content)

        replay.dump(tmpdir, identity, context)

        with open(legacy_file, encoding='utf-8') as f:
            assert f.read() == legacy_content

        new_file = replay._get_new_file_name(tmpdir, identity)
        assert os.path.exists(new_file)


def test_legacy_migration_creates_new_file() -> None:
    """Test migration: load legacy, dump creates new file without touching old."""
    with tempfile.TemporaryDirectory() as tmpdir:
        identity = ReplayIdentity(
            template='test-template', repo_dir='/path/to/fake-repo-dir'
        )
        context = {'cookiecutter': {'project_name': 'Test', 'version': '1.0.0'}}

        legacy_file = os.path.join(tmpdir, 'fake-repo-dir.json')
        with open(legacy_file, 'w', encoding='utf-8') as f:
            json.dump(context, f)

        legacy_mtime = os.path.getmtime(legacy_file)

        loaded = replay.load(tmpdir, identity)
        replay.dump(tmpdir, identity, loaded)

        new_file = replay._get_new_file_name(tmpdir, identity)
        assert os.path.exists(new_file)
        assert os.path.exists(legacy_file)
        assert os.path.getmtime(legacy_file) == legacy_mtime

        with open(new_file, encoding='utf-8') as f:
            reloaded = json.load(f)
        assert reloaded == context


def test_dump_writes_new_style() -> None:
    """Test that dump() always writes to new-style filename."""
    with tempfile.TemporaryDirectory() as tmpdir:
        identity = ReplayIdentity(
            template='https://github.com/user/repo',
            repo_dir='/path/to/repo',
            checkout='main',
        )
        context = {'cookiecutter': {'project_name': 'Test', 'version': '1.0.0'}}

        replay.dump(tmpdir, identity, context)

        new_file = replay._get_new_file_name(tmpdir, identity)
        assert os.path.exists(new_file)

        with open(new_file, encoding='utf-8') as f:
            loaded = json.load(f)
        assert loaded == context


@pytest.mark.parametrize(
    'invalid_kwargs',
    (
        {'no_input': True},
        {'extra_context': {}},
        {'no_input': True, 'extra_context': {}},
    ),
)
def test_raise_on_invalid_mode(invalid_kwargs) -> None:
    """Test `cookiecutter` raise exception on unacceptable `replay` request."""
    with pytest.raises(exceptions.InvalidModeException):
        main.cookiecutter('foo', replay=True, **invalid_kwargs)


def test_main_does_not_invoke_dump_but_load(mocker) -> None:
    """Test `cookiecutter` calling correct functions on `replay`."""
    mock_prompt = mocker.patch('cookiecutter.main.prompt_for_config')
    mock_gen_context = mocker.patch('cookiecutter.main.generate_context')
    mock_gen_files = mocker.patch('cookiecutter.main.generate_files')
    mock_replay_dump = mocker.patch('cookiecutter.main.dump')
    mock_replay_load = mocker.patch('cookiecutter.main.load')

    main.cookiecutter('tests/fake-repo-tmpl/', replay=True)

    assert not mock_prompt.called
    assert mock_gen_context.called
    assert mock_replay_dump.called
    assert mock_replay_load.called
    assert mock_gen_files.called


def test_main_does_not_invoke_load_but_dump(mocker) -> None:
    """Test `cookiecutter` calling correct functions on non-replay launch."""
    mock_prompt = mocker.patch('cookiecutter.main.prompt_for_config')
    mock_gen_context = mocker.patch('cookiecutter.main.generate_context')
    mock_gen_files = mocker.patch('cookiecutter.main.generate_files')
    mock_replay_dump = mocker.patch('cookiecutter.main.dump')
    mock_replay_load = mocker.patch('cookiecutter.main.load')

    main.cookiecutter('tests/fake-repo-tmpl/', replay=False)

    assert mock_prompt.called
    assert mock_gen_context.called
    assert mock_replay_dump.called
    assert not mock_replay_load.called
    assert mock_gen_files.called
