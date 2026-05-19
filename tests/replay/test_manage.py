"""Tests for replay management functions."""

import json
import os
import tempfile

import pytest

from cookiecutter import replay


@pytest.fixture
def replay_dir():
    """Create a temporary directory for replay files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield tmpdir


@pytest.fixture
def sample_replay(replay_dir):
    """Create a sample replay file for testing."""
    context = {
        'cookiecutter': {
            'project_name': 'Test Project',
            'repo_name': 'test-project',
            '_template': 'https://github.com/test/template.git',
            '_checkout': 'main',
            '_repo_dir': '/tmp/test-repo',
            '_output_dir': '/tmp/output',
        }
    }
    replay.dump(replay_dir, 'test-template', context)
    return context


def test_list_replays_empty(replay_dir):
    """Test list_replays with empty directory."""
    result = replay.list_replays(replay_dir)
    assert result == []


def test_list_replays_nonexistent_dir():
    """Test list_replays with non-existent directory."""
    result = replay.list_replays('/nonexistent/directory')
    assert result == []


def test_list_replays_with_data(replay_dir, sample_replay):
    """Test list_replays returns correct metadata."""
    result = replay.list_replays(replay_dir)
    assert len(result) == 1
    replay_info = result[0]
    assert replay_info['template_name'] == 'test-template'
    assert replay_info['template'] == 'https://github.com/test/template.git'
    assert replay_info['checkout'] == 'main'
    assert replay_info['directory'] == '/tmp/test-repo'
    assert replay_info['output_dir'] == '/tmp/output'
    assert 'saved_time' in replay_info
    assert 'file_path' in replay_info


def test_list_replays_ignores_invalid_files(replay_dir):
    """Test list_replays ignores non-JSON and invalid files."""
    with open(os.path.join(replay_dir, 'not-json.txt'), 'w') as f:
        f.write('not json')
    with open(os.path.join(replay_dir, 'invalid.json'), 'w') as f:
        f.write('{invalid json}')
    with open(os.path.join(replay_dir, 'no-cookiecutter.json'), 'w') as f:
        json.dump({'other': 'data'}, f)

    result = replay.list_replays(replay_dir)
    assert result == []


def test_list_replays_sorted_by_time(replay_dir):
    """Test list_replays returns replays sorted by saved time (newest first)."""
    import time
    contexts = [
        {'cookiecutter': {'project_name': 'First', '_template': 'first'}},
        {'cookiecutter': {'project_name': 'Second', '_template': 'second'}},
    ]
    for i, ctx in enumerate(contexts):
        replay.dump(replay_dir, f'template-{i}', ctx)
        time.sleep(0.1)

    result = replay.list_replays(replay_dir)
    assert len(result) == 2
    assert result[0]['template_name'] == 'template-1'
    assert result[1]['template_name'] == 'template-0'


def test_show_replay(replay_dir, sample_replay):
    """Test show_replay returns full context."""
    result = replay.show_replay(replay_dir, 'test-template')
    assert result == sample_replay


def test_show_replay_not_found(replay_dir):
    """Test show_replay raises FileNotFoundError for non-existent replay."""
    with pytest.raises(FileNotFoundError):
        replay.show_replay(replay_dir, 'nonexistent')


def test_remove_replay(replay_dir, sample_replay):
    """Test remove_replay deletes the replay file."""
    result = replay.remove_replay(replay_dir, 'test-template')
    assert result is True
    assert not os.path.exists(os.path.join(replay_dir, 'test-template.json'))


def test_remove_replay_not_found(replay_dir):
    """Test remove_replay returns False for non-existent replay."""
    result = replay.remove_replay(replay_dir, 'nonexistent')
    assert result is False


def test_export_replay_to_file(replay_dir, sample_replay, tmp_path):
    """Test export_replay exports to a specific file path."""
    output_file = tmp_path / 'exported.json'
    result = replay.export_replay(replay_dir, 'test-template', str(output_file))
    assert result == str(output_file)
    assert output_file.exists()
    with open(output_file) as f:
        exported = json.load(f)
    assert exported == sample_replay


def test_export_replay_to_directory(replay_dir, sample_replay, tmp_path):
    """Test export_replay exports to a directory (uses original filename)."""
    result = replay.export_replay(replay_dir, 'test-template', str(tmp_path))
    expected_path = str(tmp_path / 'test-template.json')
    assert result == expected_path
    assert os.path.exists(expected_path)


def test_export_replay_not_found(replay_dir, tmp_path):
    """Test export_replay raises FileNotFoundError for non-existent replay."""
    with pytest.raises(FileNotFoundError):
        replay.export_replay(replay_dir, 'nonexistent', str(tmp_path))
