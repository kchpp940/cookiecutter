"""Tests for EnvironmentNotPreparedError in vcs and zipfile modules."""

import pytest

from cookiecutter.exceptions import EnvironmentNotPreparedError
from cookiecutter.vcs import clone
from cookiecutter.zipfile import unzip


def test_vcs_clone_raises_when_clone_dir_missing(tmp_path) -> None:
    """Verify vcs.clone raises EnvironmentNotPreparedError when clone_to_dir doesn't exist.

    vcs.clone should NOT create directories itself. Directory preparation
    is the responsibility of the caller (typically via RuntimeEnvironment
    or repository.determine_repo_dir).
    """
    missing_dir = tmp_path / "does_not_exist"
    with pytest.raises(EnvironmentNotPreparedError) as exc_info:
        clone("https://example.com/test.git", clone_to_dir=missing_dir)
    assert "does not exist" in str(exc_info.value)
    assert "RuntimeEnvironment.prepare()" in str(exc_info.value)


def test_zipfile_unzip_raises_when_clone_dir_missing(tmp_path) -> None:
    """Verify zipfile.unzip raises EnvironmentNotPreparedError when clone_to_dir doesn't exist.

    zipfile.unzip should NOT create directories itself. Directory preparation
    is the responsibility of the caller (typically via RuntimeEnvironment
    or repository.determine_repo_dir).
    """
    missing_dir = tmp_path / "does_not_exist"
    with pytest.raises(EnvironmentNotPreparedError) as exc_info:
        unzip("https://example.com/test.zip", is_url=True, clone_to_dir=missing_dir)
    assert "does not exist" in str(exc_info.value)
    assert "RuntimeEnvironment.prepare()" in str(exc_info.value)


def test_vcs_clone_works_with_existing_dir(tmp_path) -> None:
    """Verify vcs.clone works when clone_to_dir exists.

    The clone will fail for an invalid repo URL, but it should pass
    the environment preparation check and raise a different error.
    """
    existing_dir = tmp_path / "exists"
    existing_dir.mkdir()
    try:
        clone("invalid://test", clone_to_dir=existing_dir)
    except EnvironmentNotPreparedError as e:
        pytest.fail(f"vcs.clone raised EnvironmentNotPreparedError for existing dir: {e}")
    except Exception:
        pass  # Expected to fail for invalid repo, but not for env reasons


def test_zipfile_unzip_works_with_existing_dir(tmp_path) -> None:
    """Verify zipfile.unzip works when clone_to_dir exists.

    The unzip will fail for an invalid URL, but it should pass
    the environment preparation check and raise a different error.
    """
    existing_dir = tmp_path / "exists"
    existing_dir.mkdir()
    try:
        unzip("invalid://test.zip", is_url=True, clone_to_dir=existing_dir)
    except EnvironmentNotPreparedError as e:
        pytest.fail(f"zipfile.unzip raised EnvironmentNotPreparedError for existing dir: {e}")
    except Exception:
        pass  # Expected to fail for invalid URL, but not for env reasons


def test_repository_determine_repo_dir_creates_clone_dir(tmp_path) -> None:
    """Verify repository.determine_repo_dir creates clone_to_dir if it doesn't exist.

    repository.determine_repo_dir is the entry point that should prepare
    the clone directory before calling vcs.clone or zipfile.unzip.
    """
    from cookiecutter.repository import determine_repo_dir

    missing_dir = tmp_path / "will_be_created"
    assert not missing_dir.exists()

    try:
        determine_repo_dir(
            template="https://example.com/test.git",
            abbreviations={},
            clone_to_dir=missing_dir,
            checkout=None,
            no_input=True,
        )
    except Exception:
        pass  # Expected to fail for invalid repo, but directory should be created

    assert missing_dir.exists(), "determine_repo_dir should have created clone_to_dir"
