"""Tests for the unified runtime environment preparation."""

import os
from pathlib import Path

import pytest

from cookiecutter.config import DEFAULT_CONFIG
from cookiecutter.exceptions import (
    DirectoryCreationError,
    PathExpansionError,
    PermissionDeniedError,
)
from cookiecutter.runtime import RuntimeEnvironment


def test_prepare_creates_directories(tmp_path, mocker) -> None:
    """Verify RuntimeEnvironment.prepare() creates required directories."""
    mock_cookiecutters = tmp_path / "cookiecutters"
    mock_replay = tmp_path / "replay"

    def mock_get_user_config(**kwargs):
        config = dict(DEFAULT_CONFIG)
        config["cookiecutters_dir"] = str(mock_cookiecutters)
        config["replay_dir"] = str(mock_replay)
        return config

    mocker.patch("cookiecutter.config.get_user_config", side_effect=mock_get_user_config)

    assert not mock_cookiecutters.exists()
    assert not mock_replay.exists()

    env = RuntimeEnvironment.prepare()

    assert mock_cookiecutters.exists()
    assert mock_replay.exists()
    assert env.cookiecutters_dir == str(mock_cookiecutters)
    assert env.replay_dir == str(mock_replay)


def test_prepare_expands_paths(mocker) -> None:
    """Verify RuntimeEnvironment.prepare() expands paths."""
    def mock_get_user_config(**kwargs):
        config = dict(DEFAULT_CONFIG)
        config["cookiecutters_dir"] = "~/test_cookies"
        config["replay_dir"] = "~/test_replay"
        return config

    mocker.patch("cookiecutter.config.get_user_config", side_effect=mock_get_user_config)

    env = RuntimeEnvironment.prepare()

    assert env.cookiecutters_dir == os.path.expanduser("~/test_cookies")
    assert env.replay_dir == os.path.expanduser("~/test_replay")


def test_prepare_passes_config_args(mocker) -> None:
    """Verify RuntimeEnvironment.prepare() passes args to get_user_config."""
    mock_get_config = mocker.patch("cookiecutter.config.get_user_config")
    mock_get_config.return_value = dict(DEFAULT_CONFIG)

    RuntimeEnvironment.prepare(config_file="~/.myconfig", default_config=True)

    mock_get_config.assert_called_once_with(
        config_file="~/.myconfig",
        default_config=True,
    )


def test_prepare_handles_directory_creation_error(tmp_path, mocker) -> None:
    """Verify RuntimeEnvironment.prepare() handles directory creation errors."""
    def mock_get_user_config(**kwargs):
        config = dict(DEFAULT_CONFIG)
        config["cookiecutters_dir"] = str(tmp_path / "cookiecutters")
        config["replay_dir"] = str(tmp_path / "replay")
        return config

    mocker.patch("cookiecutter.config.get_user_config", side_effect=mock_get_user_config)
    mocker.patch("pathlib.Path.mkdir", side_effect=PermissionError)

    with pytest.raises(PermissionDeniedError):
        RuntimeEnvironment.prepare()


def test_environment_properties(tmp_path, mocker) -> None:
    """Verify RuntimeEnvironment properties."""
    def mock_get_user_config(**kwargs):
        config = dict(DEFAULT_CONFIG)
        config["cookiecutters_dir"] = str(tmp_path / "cookiecutters")
        config["replay_dir"] = str(tmp_path / "replay")
        config["default_context"] = {"name": "test"}
        config["abbreviations"] = {"test": "test"}
        return config

    mocker.patch("cookiecutter.config.get_user_config", side_effect=mock_get_user_config)

    env = RuntimeEnvironment.prepare()

    assert isinstance(env.abbreviations, dict)
    assert isinstance(env.default_context, dict)
    assert env.default_context["name"] == "test"
    assert "test" in env.abbreviations


def test_environment_config_access(tmp_path, mocker) -> None:
    """Verify RuntimeEnvironment config access methods."""
    def mock_get_user_config(**kwargs):
        config = dict(DEFAULT_CONFIG)
        config["cookiecutters_dir"] = str(tmp_path / "cookiecutters")
        config["replay_dir"] = str(tmp_path / "replay")
        return config

    mocker.patch("cookiecutter.config.get_user_config", side_effect=mock_get_user_config)

    env = RuntimeEnvironment.prepare()

    assert env["cookiecutters_dir"] == env.cookiecutters_dir
    assert env.get("cookiecutters_dir") == env.cookiecutters_dir
    assert "cookiecutters_dir" in env
    assert env.get("nonexistent", "default") == "default"


def test_ensure_clone_dir(tmp_path, mocker) -> None:
    """Verify RuntimeEnvironment.ensure_clone_dir works."""
    def mock_get_user_config(**kwargs):
        return dict(DEFAULT_CONFIG)

    mocker.patch("cookiecutter.config.get_user_config", side_effect=mock_get_user_config)

    env = RuntimeEnvironment.prepare()
    clone_dir = tmp_path / "clone" / "test"
    result = env.ensure_clone_dir(str(clone_dir))
    assert result == clone_dir
    assert clone_dir.exists()


def test_prepare_returns_fully_configured_env(tmp_path, mocker) -> None:
    """Verify prepare() returns a fully configured RuntimeEnvironment."""
    def mock_get_user_config(**kwargs):
        config = dict(DEFAULT_CONFIG)
        config["cookiecutters_dir"] = str(tmp_path / "cookies")
        config["replay_dir"] = str(tmp_path / "replay")
        return config

    mocker.patch("cookiecutter.config.get_user_config", side_effect=mock_get_user_config)

    env = RuntimeEnvironment.prepare()

    assert isinstance(env, RuntimeEnvironment)
    assert env.cookiecutters_dir == str(tmp_path / "cookies")
    assert env.replay_dir == str(tmp_path / "replay")
    assert isinstance(env.config, dict)
