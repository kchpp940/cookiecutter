"""Verify correct work of `_copy_without_render` context option."""

import os
from pathlib import Path

import pytest

from cookiecutter import generate, utils
from cookiecutter.exceptions import InvalidCopyWithoutRenderPattern


@pytest.fixture
def remove_test_dir():
    """Fixture. Remove the folders that are created by the tests."""
    yield
    if os.path.exists('test_copy_without_render'):
        utils.rmtree('test_copy_without_render')
    if os.path.exists('my_project'):
        utils.rmtree('my_project')


@pytest.mark.usefixtures('clean_system', 'remove_test_dir')
def test_generate_copy_without_render_extensions() -> None:
    """Verify correct work of `_copy_without_render` context option.

    Some files/directories should be rendered during invocation,
    some just copied, without any modification.
    """
    generate.generate_files(
        context={
            'cookiecutter': {
                'repo_name': 'test_copy_without_render',
                'render_test': 'I have been rendered!',
                '_copy_without_render': [
                    '*not-rendered',
                    'rendered/not_rendered.yml',
                    '*.txt',
                    '{{cookiecutter.repo_name}}-rendered/README.md',
                ],
            }
        },
        repo_dir='tests/test-generate-copy-without-render',
    )

    dir_contents = os.listdir('test_copy_without_render')

    assert 'test_copy_without_render-not-rendered' in dir_contents
    assert 'test_copy_without_render-rendered' in dir_contents

    file_1 = Path('test_copy_without_render/README.txt').read_text()
    assert '{{cookiecutter.render_test}}' in file_1

    file_2 = Path('test_copy_without_render/README.rst').read_text()
    assert 'I have been rendered!' in file_2

    file_3 = Path(
        'test_copy_without_render/test_copy_without_render-rendered/README.txt'
    ).read_text()
    assert '{{cookiecutter.render_test}}' in file_3

    file_4 = Path(
        'test_copy_without_render/test_copy_without_render-rendered/README.rst'
    ).read_text()
    assert 'I have been rendered' in file_4

    file_5 = Path(
        'test_copy_without_render/'
        'test_copy_without_render-not-rendered/'
        'README.rst'
    ).read_text()
    assert '{{cookiecutter.render_test}}' in file_5

    file_6 = Path('test_copy_without_render/rendered/not_rendered.yml').read_text()
    assert '{{cookiecutter.render_test}}' in file_6

    file_7 = Path(
        'test_copy_without_render/' 'test_copy_without_render-rendered/' 'README.md'
    ).read_text()
    assert '{{cookiecutter.render_test}}' in file_7


@pytest.mark.usefixtures('clean_system', 'remove_test_dir')
def test_generate_copy_without_render_rendered_path() -> None:
    """Verify copy-without-render works with rendered directory names.

    When a directory name contains Jinja2 variables, the rendered path
    should also be considered for copy-without-render matching.
    """
    generate.generate_files(
        context={
            'cookiecutter': {
                'project_slug': 'my_project',
                'render_test': 'I have been rendered!',
                '_copy_without_render': [
                    'my_project-assets/*',
                ],
            }
        },
        repo_dir='tests/test-generate-copy-without-render-rendered-path',
    )

    readme = Path('my_project/README.md').read_text()
    assert 'I have been rendered!' in readme
    assert '{{cookiecutter.render_test}}' not in readme

    image_file = Path('my_project/my_project-assets/image.png').read_text()
    assert '{{cookiecutter.render_test}}' in image_file
    assert 'I have been rendered!' not in image_file


@pytest.mark.usefixtures('clean_system', 'remove_test_dir')
def test_generate_copy_without_render_windows_separator() -> None:
    """Verify copy-without-render works with Windows-style backslash patterns.

    Patterns containing backslashes should be normalized to forward slashes
    and correctly match files.
    """
    generate.generate_files(
        context={
            'cookiecutter': {
                'project_slug': 'my_project',
                'render_test': 'I have been rendered!',
                '_copy_without_render': [
                    'win-assets\\*',
                ],
            }
        },
        repo_dir='tests/test-generate-copy-without-render-windows-sep',
    )

    readme = Path('my_project/README.md').read_text()
    assert 'I have been rendered!' in readme
    assert '{{cookiecutter.render_test}}' not in readme

    config_file = Path('my_project/win-assets/config.json').read_text()
    assert '{{cookiecutter.render_test}}' in config_file
    assert 'I have been rendered!' not in config_file


@pytest.mark.usefixtures('clean_system', 'remove_test_dir')
def test_generate_copy_without_render_invalid_pattern_raises() -> None:
    """Verify invalid Jinja2 syntax in _copy_without_render raises an error."""
    with pytest.raises(InvalidCopyWithoutRenderPattern) as exc_info:
        generate.generate_files(
            context={
                'cookiecutter': {
                    'project_slug': 'my_project',
                    '_copy_without_render': [
                        '{{invalid',
                    ],
                }
            },
            repo_dir='tests/test-generate-copy-without-render-windows-sep',
        )
    assert exc_info.value.pattern == '{{invalid'
    assert "Invalid _copy_without_render pattern" in str(exc_info.value)
