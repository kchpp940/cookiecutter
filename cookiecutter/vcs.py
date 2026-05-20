"""Helper functions for working with version control systems."""

from __future__ import annotations

from typing import TYPE_CHECKING
from shutil import which

from cookiecutter.cache import CacheTransaction
from cookiecutter.exceptions import UnknownRepoType
from cookiecutter.prompt import prompt_and_delete

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Literal


def identify_repo(repo_url: str) -> tuple[Literal["git", "hg"], str]:
    """Determine if `repo_url` should be treated as a URL to a git or hg repo.

    Repos can be identified by prepending "hg+" or "git+" to the repo URL.

    :param repo_url: Repo URL of unknown type.
    :returns: ('git', repo_url), ('hg', repo_url), or None.
    """
    repo_url_values = repo_url.split('+')
    if len(repo_url_values) == 2:
        repo_type = repo_url_values[0]
        if repo_type in ["git", "hg"]:
            return repo_type, repo_url_values[1]  # type: ignore[return-value]
        raise UnknownRepoType
    if 'git' in repo_url:
        return 'git', repo_url
    if 'bitbucket' in repo_url:
        return 'hg', repo_url
    raise UnknownRepoType


def is_vcs_installed(repo_type: str) -> bool:
    """
    Check if the version control system for a repo type is installed.

    :param repo_type:
    """
    return bool(which(repo_type))


def clone(
    repo_url: str,
    checkout: str | None = None,
    clone_to_dir: Path | str = ".",
    no_input: bool = False,
) -> str:
    """Clone a repo to the current directory.

    :param repo_url: Repo URL of unknown type.
    :param checkout: The branch, tag or commit ID to checkout after clone.
    :param clone_to_dir: The directory to clone to.
                         Defaults to the current directory.
    :param no_input: Do not prompt for user input and eventually force a refresh of
        cached resources.
    :returns: str with path to the new directory of the repository.
    """
    repo_type, repo_url = identify_repo(repo_url)

    return CacheTransaction.clone_vcs(
        repo_type=repo_type,
        repo_url=repo_url,
        checkout=checkout,
        clone_to_dir=clone_to_dir,
        no_input=no_input,
        prompt_strategy=prompt_and_delete,
    )
