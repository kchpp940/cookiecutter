"""Cookiecutter repository functions."""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

from cookiecutter.exceptions import RepositoryNotFound
from cookiecutter.vcs import clone
from cookiecutter.zipfile import unzip

if TYPE_CHECKING:
    from pathlib import Path


def _is_in_cache_dir(repo_path: str, clone_to_dir: str | Path) -> bool:
    """Check if a repository path is inside the cache directory.

    :param repo_path: Path to the repository.
    :param clone_to_dir: The cache/clone directory.
    :return: True if repo_path is inside clone_to_dir.
    """
    try:
        repo_abs = os.path.abspath(repo_path)
        cache_abs = os.path.abspath(str(clone_to_dir))
        return os.path.commonpath([cache_abs, repo_abs]) == cache_abs
    except ValueError:
        return False

REPO_REGEX = re.compile(
    r"""
# something like git:// ssh:// file:// etc.
((((git|hg)\+)?(git|ssh|file|https?):(//)?)
 |                                      # or
 (\w+@[\w\.]+)                          # something like user@...
)
""",
    re.VERBOSE,
)


def is_repo_url(value: str) -> bool:
    """Return True if value is a repository URL."""
    return bool(REPO_REGEX.match(value))


def is_zip_file(value: str) -> bool:
    """Return True if value is a zip file."""
    return value.lower().endswith('.zip')


def expand_abbreviations(template: str, abbreviations: dict[str, str]) -> str:
    """Expand abbreviations in a template name.

    :param template: The project template name.
    :param abbreviations: Abbreviation definitions.
    """
    if template in abbreviations:
        return abbreviations[template]

    # Split on colon. If there is no colon, rest will be empty
    # and prefix will be the whole template
    prefix, _sep, rest = template.partition(':')
    if prefix in abbreviations:
        return abbreviations[prefix].format(rest)

    return template


def repository_has_cookiecutter_json(repo_directory: str) -> bool:
    """Determine if `repo_directory` contains a `cookiecutter.json` file.

    :param repo_directory: The candidate repository directory.
    :return: True if the `repo_directory` is valid, else False.
    """
    repo_directory_exists = os.path.isdir(repo_directory)

    repo_config_exists = os.path.isfile(
        os.path.join(repo_directory, 'cookiecutter.json')
    )
    return repo_directory_exists and repo_config_exists


def determine_repo_dir(
    template: str,
    abbreviations: dict[str, str],
    clone_to_dir: Path | str,
    checkout: str | None,
    no_input: bool,
    password: str | None = None,
    directory: str | None = None,
) -> tuple[str, bool]:
    """
    Locate the repository directory from a template reference.

    Applies repository abbreviations to the template reference.
    If the template refers to a repository URL, clone it.
    If the template is a path to a local repository, use it.

    :param template: A directory containing a project template directory,
        or a URL to a git repository.
    :param abbreviations: A dictionary of repository abbreviation
        definitions.
    :param clone_to_dir: The directory to clone the repository into.
    :param checkout: The branch, tag or commit ID to checkout after clone.
    :param no_input: Do not prompt for user input and eventually force a refresh of
        cached resources.
    :param password: The password to use when extracting the repository.
    :param directory: Directory within repo where cookiecutter.json lives.
    :return: A tuple containing the cookiecutter template directory, and
        a boolean describing whether that directory should be cleaned up
        after the template has been instantiated.
    :raises: `RepositoryNotFound` if a repository directory could not be found.
    """
    original_ref = template
    expanded_template = expand_abbreviations(template, abbreviations)

    template_type = 'local'
    source_url = expanded_template

    if is_zip_file(expanded_template):
        unzipped_dir = unzip(
            zip_uri=expanded_template,
            is_url=is_repo_url(expanded_template),
            clone_to_dir=clone_to_dir,
            no_input=no_input,
            password=password,
        )
        repository_candidates = [unzipped_dir]
        cleanup = True
        template_type = 'zip'
    elif is_repo_url(expanded_template):
        cloned_repo = clone(
            repo_url=expanded_template,
            checkout=checkout,
            clone_to_dir=clone_to_dir,
            no_input=no_input,
        )
        repository_candidates = [cloned_repo]
        cleanup = False
        template_type = 'git'
    else:
        repository_candidates = [
            expanded_template,
            os.path.join(clone_to_dir, expanded_template),
        ]
        cleanup = False
        source_url = os.path.abspath(expanded_template)

    if directory:
        repository_candidates = [
            os.path.join(s, directory) for s in repository_candidates
        ]

    for repo_candidate in repository_candidates:
        if repository_has_cookiecutter_json(repo_candidate):
            if _is_in_cache_dir(repo_candidate, clone_to_dir):
                from cookiecutter.cache import add_to_cache_index, CacheIdentity

                base_repo_dir = repo_candidate
                if directory:
                    base_repo_dir = os.path.dirname(
                        repo_candidate[: -len(directory) - 1]
                    )

                template_name = os.path.basename(os.path.normpath(base_repo_dir))
                identity = CacheIdentity(
                    template_type=template_type,
                    source_url=source_url,
                    original_ref=original_ref,
                    checkout=checkout,
                    directory=directory,
                )
                add_to_cache_index(
                    identity=identity,
                    cache_dir=str(clone_to_dir),
                    template_name=template_name,
                )

            return repo_candidate, cleanup

    msg = (
        'A valid repository for "{}" could not be found in the following '
        'locations:\n{}'.format(template, '\n'.join(repository_candidates))
    )
    raise RepositoryNotFound(msg)
