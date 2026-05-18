"""test_load."""

import json
import os

import pytest

from cookiecutter import replay
from cookiecutter.replay import ReplayIdentity


@pytest.fixture
def identity() -> ReplayIdentity:
    """Fixture to return a valid ReplayIdentity."""
    return ReplayIdentity(
        template='cookiedozer_load',
        repo_dir='/path/to/cookiedozer_load',
    )


@pytest.fixture
def replay_file(replay_test_dir, identity):
    """Fixture to return a actual file name of the dump."""
    file_name = 'cookiedozer_load.json'
    return os.path.join(replay_test_dir, file_name)


def test_value_error_if_key_missing_in_context(replay_test_dir, tmp_path) -> None:
    """Test that replay.load raises if the loaded context does not contain \
    'cookiecutter'."""
    repo_dir = os.path.join(tmp_path, 'invalid_replay')
    os.makedirs(repo_dir)
    identity = ReplayIdentity(template='invalid_replay', repo_dir=repo_dir)
    with open(os.path.join(tmp_path, 'invalid_replay.json'), 'w') as f:
        json.dump({'foo': 'bar'}, f)

    with pytest.raises(ValueError):
        replay.load(str(tmp_path), identity)


def test_io_error_if_no_replay_file(replay_test_dir, tmp_path) -> None:
    """Test that replay.load raises if it cannot find a replay file."""
    repo_dir = os.path.join(tmp_path, 'no_replay')
    os.makedirs(repo_dir)
    identity = ReplayIdentity(template='no_replay', repo_dir=repo_dir)
    with pytest.raises(IOError):
        replay.load(replay_test_dir, identity)


def test_run_json_load(
    mocker, mock_user_config, identity, context, replay_test_dir, replay_file
) -> None:
    """Test that replay.load runs json.load under the hood and that the context \
    is correctly loaded from the file in replay_dir."""
    mock_json_load = mocker.patch('json.load', side_effect=json.load)

    loaded_context = replay.load(replay_test_dir, identity)

    assert not mock_user_config.called

    assert mock_json_load.call_count == 1
    (infile_handler,), _kwargs = mock_json_load.call_args
    assert infile_handler.name == replay_file
    assert loaded_context == context
