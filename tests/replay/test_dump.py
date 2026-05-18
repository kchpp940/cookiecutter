"""test_dump."""

import json
import os

import pytest

from cookiecutter import replay
from cookiecutter.replay import ReplayIdentity


@pytest.fixture
def identity() -> ReplayIdentity:
    """Fixture to return a valid ReplayIdentity."""
    return ReplayIdentity(
        template='cookiedozer',
        repo_dir='/path/to/cookiedozer',
    )


@pytest.fixture
def replay_file(replay_test_dir, identity):
    """Fixture to return a actual file name of the dump."""
    return replay._get_new_file_name(replay_test_dir, identity)


@pytest.fixture(autouse=True)
def remove_replay_dump(request, replay_file) -> None:
    """Remove the replay file created by tests."""

    def fin_remove_replay_file() -> None:
        if os.path.exists(replay_file):
            os.remove(replay_file)

    request.addfinalizer(fin_remove_replay_file)


def test_value_error_if_key_missing_in_context(replay_test_dir, identity) -> None:
    """Test that replay.dump raises if the context does not contain a key \
    named 'cookiecutter'."""
    with pytest.raises(ValueError):
        replay.dump(replay_test_dir, identity, {'foo': 'bar'})


@pytest.fixture
def mock_ensure_failure(mocker):
    """Replace cookiecutter.replay.make_sure_path_exists function.

    Used to mock internal function and limit test scope.
    Always return expected value: False
    """
    return mocker.patch(
        'cookiecutter.replay.make_sure_path_exists', side_effect=OSError
    )


@pytest.fixture
def mock_ensure_success(mocker):
    """Replace cookiecutter.replay.make_sure_path_exists function.

    Used to mock internal function and limit test scope.
    Always return expected value: True
    """
    return mocker.patch('cookiecutter.replay.make_sure_path_exists', return_value=True)


def test_ioerror_if_replay_dir_creation_fails(
    mock_ensure_failure, replay_test_dir
) -> None:
    """Test that replay.dump raises when the replay_dir cannot be created."""
    identity = ReplayIdentity(template='foo', repo_dir='/path/to/foo')
    with pytest.raises(OSError):
        replay.dump(replay_test_dir, identity, {'cookiecutter': {'hello': 'world'}})

    mock_ensure_failure.assert_called_once_with(replay_test_dir)


def test_run_json_dump(
    mocker,
    mock_ensure_success,
    mock_user_config,
    identity,
    context,
    replay_test_dir,
    replay_file,
) -> None:
    """Test that replay.dump runs json.dump under the hood and that the context \
    is correctly written to the expected file in the replay_dir."""
    mock_json_dump = mocker.patch('json.dump', side_effect=json.dump)

    replay.dump(replay_test_dir, identity, context)

    assert not mock_user_config.called
    mock_ensure_success.assert_called_once_with(replay_test_dir)

    assert mock_json_dump.call_count == 1
    (dumped_context, outfile_handler), _kwargs = mock_json_dump.call_args
    assert outfile_handler.name == replay_file
    assert dumped_context == context
