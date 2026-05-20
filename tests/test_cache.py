"""Tests for the cache management module."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from cookiecutter import cache


@pytest.mark.parametrize(
    'url, expected_name',
    [
        ('https://github.com/user/repo.git', 'repo'),
        ('https://github.com/user/repo', 'repo'),
        ('git@github.com:user/repo.git', 'repo'),
        ('git@github.com:user/repo', 'repo'),
        ('git@host:gitoliterepo', 'gitoliterepo'),
        ('https://bitbucket.org/user/repo', 'repo'),
        ('https://example.com/path/to/repo.zip', 'repo'),
        ('https://example.com/path/to/repo/', 'repo'),
        ('tests/files/fake-repo-tmpl.zip', 'fake-repo-tmpl'),
        ('/local/path/to/repo', 'repo'),
    ],
)
def test_get_repo_name_from_url(url: str, expected_name: str) -> None:
    """Test that repository names are correctly extracted from URLs."""
    assert cache.get_repo_name_from_url(url) == expected_name


class TestCacheTransaction:
    """Tests for CacheTransaction context manager."""

    def test_persist_mode_new_repo(self, tmp_path: Path) -> None:
        """Test CacheTransaction with persist=True for a new repository."""
        url = 'https://github.com/user/test-repo.git'

        with cache.CacheTransaction(
            url=url,
            clone_to_dir=tmp_path,
            no_input=True,
            persist=True,
            direct_content=False,
        ) as tx:
            assert tx.should_download is True
            assert tx.repo_name == 'test-repo'
            assert tx.cache_dir == os.path.normpath(
                os.path.join(tmp_path, 'test-repo')
            )
            assert tx.temp_dir.startswith(tempfile.gettempdir())

            temp_repo_dir = os.path.join(tx.temp_dir, tx.repo_name)
            os.makedirs(temp_repo_dir)
            with open(os.path.join(temp_repo_dir, 'cookiecutter.json'), 'w') as f:
                f.write('{}')

            tx.content_dir = temp_repo_dir

        assert os.path.isdir(tx.cache_dir)
        assert os.path.isfile(os.path.join(tx.cache_dir, 'cookiecutter.json'))
        assert not os.path.isdir(tx.temp_dir)
        assert tx.result_dir == os.path.normpath(str(tx.cache_dir))

    def test_persist_mode_existing_repo_reuse(self, mocker, tmp_path: Path) -> None:
        """Test CacheTransaction reuses existing persistent cache when prompted."""
        mocker.patch(
            'cookiecutter.prompt.prompt_and_delete', return_value=False
        )

        url = 'https://github.com/user/test-repo.git'
        repo_dir = tmp_path / 'test-repo'
        repo_dir.mkdir()
        (repo_dir / 'cookiecutter.json').write_text('{}')

        with cache.CacheTransaction(
            url=url,
            clone_to_dir=tmp_path,
            no_input=False,
            persist=True,
            direct_content=False,
        ) as tx:
            assert tx.should_download is False
            assert tx.temp_dir == ''

        assert os.path.isdir(repo_dir)
        assert (repo_dir / 'cookiecutter.json').exists()
        assert tx.result_dir == os.path.normpath(str(repo_dir))

    def test_persist_mode_existing_repo_overwrite(self, mocker, tmp_path: Path) -> None:
        """Test CacheTransaction overwrites existing persistent cache when prompted."""
        mocker.patch(
            'cookiecutter.prompt.prompt_and_delete', return_value=True
        )

        url = 'https://github.com/user/test-repo.git'
        repo_dir = tmp_path / 'test-repo'
        repo_dir.mkdir()
        (repo_dir / 'old_file.txt').write_text('old')

        with cache.CacheTransaction(
            url=url,
            clone_to_dir=tmp_path,
            no_input=False,
            persist=True,
            direct_content=False,
        ) as tx:
            assert tx.should_download is True

            temp_repo_dir = os.path.join(tx.temp_dir, tx.repo_name)
            os.makedirs(temp_repo_dir)
            with open(os.path.join(temp_repo_dir, 'new_file.txt'), 'w') as f:
                f.write('new')

            tx.content_dir = temp_repo_dir

        assert os.path.isdir(repo_dir)
        assert (repo_dir / 'new_file.txt').exists()
        assert not (repo_dir / 'old_file.txt').exists()

    def test_temp_mode_returns_temp_dir(self, tmp_path: Path) -> None:
        """Test CacheTransaction with persist=False returns temp directory."""
        url = 'https://example.com/repo.zip'

        with cache.CacheTransaction(
            url=url,
            clone_to_dir=tmp_path,
            no_input=True,
            persist=False,
            direct_content=False,
        ) as tx:
            assert tx.should_download is True

            extract_dir = os.path.join(tx.temp_dir, 'fake-repo-tmpl')
            os.makedirs(extract_dir)
            with open(os.path.join(extract_dir, 'cookiecutter.json'), 'w') as f:
                f.write('{}')

            tx.content_dir = extract_dir

        assert tx.result_dir.startswith(tempfile.gettempdir())
        assert os.path.isdir(tx.result_dir)
        assert os.path.isfile(os.path.join(tx.result_dir, 'cookiecutter.json'))
        assert not os.path.isdir(tx.cache_dir)

    def test_temp_mode_does_not_check_existing_cache(self, mocker, tmp_path: Path) -> None:
        """Test persist=False mode ignores existing cache and always downloads."""
        mock_prompt = mocker.patch(
            'cookiecutter.prompt.prompt_and_delete', return_value=False
        )

        url = 'https://example.com/repo.zip'
        existing_cache = tmp_path / 'repo'
        existing_cache.mkdir()

        with cache.CacheTransaction(
            url=url,
            clone_to_dir=tmp_path,
            no_input=False,
            persist=False,
            direct_content=False,
        ) as tx:
            assert tx.should_download is True

            extract_dir = os.path.join(tx.temp_dir, 'fake-repo-tmpl')
            os.makedirs(extract_dir)
            tx.content_dir = extract_dir

        mock_prompt.assert_not_called()

    def test_exception_rollback_persist_mode(self, tmp_path: Path) -> None:
        """Test CacheTransaction cleans up on exception in persist mode."""
        url = 'https://github.com/user/test-repo.git'
        temp_dir_path = ''

        try:
            with cache.CacheTransaction(
                url=url,
                clone_to_dir=tmp_path,
                no_input=True,
                persist=True,
                direct_content=False,
            ) as tx:
                temp_dir_path = tx.temp_dir
                assert os.path.isdir(temp_dir_path)
                raise RuntimeError('Simulated failure')
        except RuntimeError:
            pass

        assert not os.path.isdir(temp_dir_path)

    def test_exception_rollback_temp_mode(self, tmp_path: Path) -> None:
        """Test CacheTransaction cleans up on exception in temp mode."""
        url = 'https://example.com/repo.zip'
        temp_dir_path = ''

        try:
            with cache.CacheTransaction(
                url=url,
                clone_to_dir=tmp_path,
                no_input=True,
                persist=False,
                direct_content=False,
            ) as tx:
                temp_dir_path = tx.temp_dir
                assert os.path.isdir(temp_dir_path)
                raise RuntimeError('Simulated failure')
        except RuntimeError:
            pass

        assert not os.path.isdir(temp_dir_path)

    def test_custom_prompt_strategy(self, mocker, tmp_path: Path) -> None:
        """Test CacheTransaction with custom prompt strategy in persist mode."""
        custom_prompt = mocker.MagicMock(return_value=False)

        url = 'https://github.com/user/test-repo.git'
        repo_dir = tmp_path / 'test-repo'
        repo_dir.mkdir()

        with cache.CacheTransaction(
            url=url,
            clone_to_dir=tmp_path,
            no_input=False,
            persist=True,
            direct_content=False,
            prompt_strategy=custom_prompt,
        ) as tx:
            assert tx.should_download is False

        custom_prompt.assert_called_once_with(os.path.normpath(str(repo_dir)), False)

    def test_missing_content_dir_raises(self, tmp_path: Path) -> None:
        """Test CacheTransaction raises when content_dir doesn't exist."""
        url = 'https://github.com/user/test-repo.git'

        with pytest.raises(RuntimeError, match="Content directory.*does not exist"):
            with cache.CacheTransaction(
                url=url,
                clone_to_dir=tmp_path,
                no_input=True,
                persist=True,
                direct_content=False,
            ) as tx:
                tx.content_dir = '/nonexistent/path'

    def test_direct_content_persist_mode(self, tmp_path: Path) -> None:
        """Test CacheTransaction with direct_content=True in persist mode."""
        url = 'https://example.com/repo.zip'

        with cache.CacheTransaction(
            url=url,
            clone_to_dir=tmp_path,
            no_input=True,
            persist=True,
            direct_content=True,
        ) as tx:
            assert tx.should_download is True
            assert tx.content_dir == tx.temp_dir

            with open(os.path.join(tx.temp_dir, 'cookiecutter.json'), 'w') as f:
                f.write('{}')

        assert os.path.isdir(tx.cache_dir)
        assert os.path.isfile(os.path.join(tx.cache_dir, 'cookiecutter.json'))

    def test_direct_content_temp_mode(self, tmp_path: Path) -> None:
        """Test CacheTransaction with direct_content=True in temp mode."""
        url = 'https://example.com/repo.zip'

        with cache.CacheTransaction(
            url=url,
            clone_to_dir=tmp_path,
            no_input=True,
            persist=False,
            direct_content=True,
        ) as tx:
            assert tx.should_download is True
            assert tx.content_dir == tx.temp_dir

            with open(os.path.join(tx.temp_dir, 'cookiecutter.json'), 'w') as f:
                f.write('{}')

        assert os.path.isdir(tx.result_dir)
        assert tx.result_dir.startswith(tempfile.gettempdir())
        assert os.path.isfile(os.path.join(tx.result_dir, 'cookiecutter.json'))
