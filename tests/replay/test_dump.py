"""test_dump."""

import json
import os

import pytest

from cookiecutter import replay
from cookiecutter.exceptions import EnvironmentNotPreparedError


@pytest.fixture
def template_name() -> str:
    """Fixture to return a valid template_name."""
    return 'cookiedozer'


@pytest.fixture
def replay_file(replay_test_dir, template_name):
    """Fixture to return a actual file name of the dump."""
    file_name = f'{template_name}.json'
    return os.path.join(replay_test_dir, file_name)


@pytest.fixture(autouse=True)
def remove_replay_dump(request, replay_file) -> None:
    """Remove the replay file created by tests."""

    def fin_remove_replay_file() -> None:
        if os.path.exists(replay_file):
            os.remove(replay_file)

    request.addfinalizer(fin_remove_replay_file)


def test_value_error_if_key_missing_in_context(replay_test_dir, template_name) -> None:
    """Test that replay.dump raises if the context does not contain a key \
    named 'cookiecutter'."""
    with pytest.raises(ValueError):
        replay.dump(replay_test_dir, template_name, {'foo': 'bar'})


def test_environment_not_prepared_if_replay_dir_missing(
    tmp_path, template_name
) -> None:
    """Test that replay.dump raises EnvironmentNotPreparedError when \
    the replay_dir does not exist."""
    missing_dir = tmp_path / "does_not_exist"
    with pytest.raises(EnvironmentNotPreparedError) as exc_info:
        replay.dump(missing_dir, template_name, {'cookiecutter': {'hello': 'world'}})
    assert "does not exist" in str(exc_info.value)
    assert "RuntimeEnvironment.prepare()" in str(exc_info.value)


def test_run_json_dump(
    mocker,
    mock_user_config,
    template_name,
    context,
    replay_test_dir,
    replay_file,
) -> None:
    """Test that replay.dump runs json.dump under the hood and that the context \
    is correctly written to the expected file in the replay_dir.

    Note: Directory creation is no longer the responsibility of replay.dump.
    The caller (typically RuntimeEnvironment) must ensure the directory exists.
    """
    spy_get_replay_file = mocker.spy(replay, 'get_file_name')
    mock_ensure = mocker.patch(
        'cookiecutter.replay.ensure_environment_prepared', return_value=None
    )

    mock_json_dump = mocker.patch('json.dump', side_effect=json.dump)

    replay.dump(replay_test_dir, template_name, context)

    mock_ensure.assert_called_once_with(replay_test_dir, "writing replay file")
    spy_get_replay_file.assert_called_once_with(replay_test_dir, template_name)

    assert mock_json_dump.call_count == 1
    (dumped_context, outfile_handler), _kwargs = mock_json_dump.call_args
    assert outfile_handler.name == replay_file
    assert dumped_context == context
