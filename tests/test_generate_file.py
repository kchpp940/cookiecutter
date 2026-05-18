"""Tests for `generate_file` function, part of `generate_files` function workflow."""

import json
import os
import re
from pathlib import Path

import pytest
from jinja2 import FileSystemLoader
from jinja2.exceptions import TemplateSyntaxError

from cookiecutter import generate
from cookiecutter.environment import StrictEnvironment
from cookiecutter.utils import work_in


@pytest.fixture(scope='function', autouse=True)
def tear_down():
    """
    Fixture. Remove the test text file which is created by the tests.

    Used for all tests in this file.
    """
    yield
    files_to_remove = [
        'tests/files/cheese.txt',
        'tests/files/cheese_lf_newlines.txt',
        'tests/files/cheese_crlf_newlines.txt',
        'tests/files/cheese_mixed_newlines.txt',
        'tests/files/{{cookiecutter.generate_file}}_mixed_newlines.txt',
    ]
    for file_path in files_to_remove:
        if os.path.exists(file_path):
            os.remove(file_path)


@pytest.fixture
def env():
    """Fixture. Set Jinja2 environment settings for other tests."""
    environment = StrictEnvironment()
    environment.loader = FileSystemLoader('.')
    return environment


def test_generate_file(env) -> None:
    """Verify simple file is generated with rendered context data."""
    infile = 'tests/files/{{cookiecutter.generate_file}}.txt'
    generate.generate_file(
        project_dir=".",
        infile=infile,
        context={'cookiecutter': {'generate_file': 'cheese'}},
        env=env,
    )
    assert os.path.isfile('tests/files/cheese.txt')
    generated_text = Path('tests/files/cheese.txt').read_text()
    assert generated_text == 'Testing cheese'


def test_generate_file_jsonify_filter(env) -> None:
    """Verify jsonify filter works during files generation process."""
    infile = 'tests/files/{{cookiecutter.jsonify_file}}.txt'
    data = {'jsonify_file': 'cheese', 'type': 'roquefort'}
    generate.generate_file(
        project_dir=".", infile=infile, context={'cookiecutter': data}, env=env
    )
    assert os.path.isfile('tests/files/cheese.txt')
    generated_text = Path('tests/files/cheese.txt').read_text()
    assert json.loads(generated_text) == data


@pytest.mark.parametrize("length", (10, 40))
@pytest.mark.parametrize("punctuation", (True, False))
def test_generate_file_random_ascii_string(env, length, punctuation) -> None:
    """Verify correct work of random_ascii_string extension on file generation."""
    infile = 'tests/files/{{cookiecutter.random_string_file}}.txt'
    data = {'random_string_file': 'cheese'}
    context = {"cookiecutter": data, "length": length, "punctuation": punctuation}
    generate.generate_file(project_dir=".", infile=infile, context=context, env=env)
    assert os.path.isfile('tests/files/cheese.txt')
    generated_text = Path('tests/files/cheese.txt').read_text()
    assert len(generated_text) == length


def test_generate_file_with_true_condition(env) -> None:
    """Verify correct work of boolean condition in file name on file generation.

    This test has positive answer, so file should be rendered.
    """
    infile = (
        'tests/files/{% if cookiecutter.generate_file == \'y\' %}cheese.txt{% endif %}'
    )
    generate.generate_file(
        project_dir=".",
        infile=infile,
        context={'cookiecutter': {'generate_file': 'y'}},
        env=env,
    )
    assert os.path.isfile('tests/files/cheese.txt')
    generated_text = Path('tests/files/cheese.txt').read_text()
    assert generated_text == 'Testing that generate_file was y'


def test_generate_file_with_false_condition(env) -> None:
    """Verify correct work of boolean condition in file name on file generation.

    This test has negative answer, so file should not be rendered.
    """
    infile = (
        'tests/files/{% if cookiecutter.generate_file == \'y\' %}cheese.txt{% endif %}'
    )
    generate.generate_file(
        project_dir=".",
        infile=infile,
        context={'cookiecutter': {'generate_file': 'n'}},
        env=env,
    )
    assert not os.path.isfile('tests/files/cheese.txt')


@pytest.fixture
def expected_msg_regex():
    """Fixture. Used to ensure that exception generated text contain full data."""
    return re.compile(
        'Missing end of comment tag\n'
        ' {2}File "(.[/\\\\])*tests[/\\\\]files[/\\\\]syntax_error.txt", line 1\n'
        ' {4}I eat {{ syntax_error }} {# this comment is not closed}'
    )


def test_generate_file_verbose_template_syntax_error(env, expected_msg_regex) -> None:
    """Verify correct exception raised on syntax error in file before generation."""
    with pytest.raises(TemplateSyntaxError) as exception:
        generate.generate_file(
            project_dir=".",
            infile='tests/files/syntax_error.txt',
            context={'syntax_error': 'syntax_error'},
            env=env,
        )
    assert expected_msg_regex.match(str(exception.value))


def test_generate_file_does_not_translate_lf_newlines_to_crlf(env) -> None:
    """Verify that file generation use same line ending, as in source file."""
    infile = 'tests/files/{{cookiecutter.generate_file}}_lf_newlines.txt'
    generate.generate_file(
        project_dir=".",
        infile=infile,
        context={'cookiecutter': {'generate_file': 'cheese'}},
        env=env,
    )

    # this generated file should have a LF line ending
    gf = 'tests/files/cheese_lf_newlines.txt'
    with Path(gf).open(encoding='utf-8', newline='') as f:
        simple_text = f.readline()
    assert simple_text == 'newline is LF\n'
    assert f.newlines == '\n'


def test_generate_file_does_not_translate_crlf_newlines_to_lf(env) -> None:
    """Verify that file generation use same line ending, as in source file."""
    infile = 'tests/files/{{cookiecutter.generate_file}}_crlf_newlines.txt'
    generate.generate_file(
        project_dir=".",
        infile=infile,
        context={'cookiecutter': {'generate_file': 'cheese'}},
        env=env,
    )

    # this generated file should have a CRLF line ending
    gf = 'tests/files/cheese_crlf_newlines.txt'
    with Path(gf).open(encoding='utf-8', newline='') as f:
        simple_text = f.readline()
    assert simple_text == 'newline is CRLF\r\n'
    assert f.newlines == '\r\n'


def test_generate_file_handles_mixed_line_endings(env) -> None:
    """Verify that file generation gracefully handles mixed line endings."""
    infile = 'tests/files/{{cookiecutter.generate_file}}_mixed_newlines.txt'
    with open(infile, mode='w', encoding='utf-8', newline='') as f:
        f.write('newline is CRLF\r\n')
        f.write('newline is LF\n')
    generate.generate_file(
        project_dir=".",
        infile=infile,
        context={'cookiecutter': {'generate_file': 'cheese'}},
        env=env,
    )

    gf = 'tests/files/cheese_mixed_newlines.txt'
    with Path(gf).open(encoding='utf-8', newline='') as f:
        simple_text = f.readline()
    assert simple_text in ('newline is CRLF\r\n', 'newline is CRLF\n')
    assert f.newlines in ('\r\n', '\n')


def test_generate_file_preserves_utf8_bom(env, tmp_path) -> None:
    """Verify that file generation preserves UTF-8 BOM when source has it."""
    infile = tmp_path / '{{cookiecutter.generate_file}}_bom.txt'
    with open(infile, mode='w', encoding='utf-8-sig', newline='') as f:
        f.write('Hello {{cookiecutter.name}}\n')

    env.loader = FileSystemLoader(str(tmp_path))
    env.keep_trailing_newline = True

    with work_in(tmp_path):
        generate.generate_file(
            project_dir=str(tmp_path),
            infile='{{cookiecutter.generate_file}}_bom.txt',
            context={'cookiecutter': {'generate_file': 'cheese', 'name': 'World'}},
            env=env,
        )

    gf = tmp_path / 'cheese_bom.txt'
    raw_bytes = gf.read_bytes()
    assert raw_bytes.startswith(b'\xef\xbb\xbf')

    generated_text = gf.read_text(encoding='utf-8-sig')
    assert generated_text == 'Hello World\n'


def test_generate_file_does_not_add_bom_for_non_bom_source(env, tmp_path) -> None:
    """Verify that file generation does not add BOM when source does not have it."""
    infile = tmp_path / '{{cookiecutter.generate_file}}_nobom.txt'
    with open(infile, mode='w', encoding='utf-8', newline='') as f:
        f.write('Hello {{cookiecutter.name}}\n')

    env.loader = FileSystemLoader(str(tmp_path))
    env.keep_trailing_newline = True

    with work_in(tmp_path):
        generate.generate_file(
            project_dir=str(tmp_path),
            infile='{{cookiecutter.generate_file}}_nobom.txt',
            context={'cookiecutter': {'generate_file': 'cheese', 'name': 'World'}},
            env=env,
        )

    gf = tmp_path / 'cheese_nobom.txt'
    raw_bytes = gf.read_bytes()
    assert not raw_bytes.startswith(b'\xef\xbb\xbf')

    generated_text = gf.read_text(encoding='utf-8')
    assert generated_text == 'Hello World\n'


def test_generate_file_empty_file(env, tmp_path) -> None:
    """Verify that file generation correctly handles empty files."""
    infile = tmp_path / '{{cookiecutter.generate_file}}_empty.txt'
    with open(infile, mode='w', encoding='utf-8') as f:
        pass

    env.loader = FileSystemLoader(str(tmp_path))

    with work_in(tmp_path):
        generate.generate_file(
            project_dir=str(tmp_path),
            infile='{{cookiecutter.generate_file}}_empty.txt',
            context={'cookiecutter': {'generate_file': 'cheese'}},
            env=env,
        )

    gf = tmp_path / 'cheese_empty.txt'
    generated_text = gf.read_text(encoding='utf-8')
    assert generated_text == ''


def test_generate_file_skip_if_file_exists(env, tmp_path) -> None:
    """Verify that skip_if_file_exists correctly skips existing files."""
    infile = tmp_path / '{{cookiecutter.generate_file}}.txt'
    infile.write_text('Testing {{cookiecutter.generate_file}}')

    outfile = tmp_path / 'cheese.txt'
    outfile.write_text('existing content')

    env.loader = FileSystemLoader(str(tmp_path))

    with work_in(tmp_path):
        generate.generate_file(
            project_dir=str(tmp_path),
            infile='{{cookiecutter.generate_file}}.txt',
            context={'cookiecutter': {'generate_file': 'cheese'}},
            env=env,
            skip_if_file_exists=True,
        )

    assert outfile.read_text() == 'existing content'


def test_generate_file_skip_if_file_exists_with_dir(env, tmp_path) -> None:
    """Verify that skip_if_file_exists does not skip when path is a directory."""
    infile = tmp_path / '{{cookiecutter.generate_file}}.txt'
    infile.write_text('Testing {{cookiecutter.generate_file}}')

    outdir = tmp_path / 'cheese.txt'
    outdir.mkdir()

    env.loader = FileSystemLoader(str(tmp_path))

    with work_in(tmp_path):
        generate.generate_file(
            project_dir=str(tmp_path),
            infile='{{cookiecutter.generate_file}}.txt',
            context={'cookiecutter': {'generate_file': 'cheese'}},
            env=env,
            skip_if_file_exists=True,
        )

    assert outdir.is_dir()
    assert (tmp_path / 'cheese.txt').is_dir()
