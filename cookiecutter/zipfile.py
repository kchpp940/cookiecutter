"""Utility functions for handling and fetching repo archives in zip format."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import requests

from cookiecutter.cache import CacheTransaction
from cookiecutter.prompt import prompt_and_delete, read_repo_password

if TYPE_CHECKING:
    from typing import Optional


def unzip(
    zip_uri: str,
    is_url: bool,
    clone_to_dir: Path | str = ".",
    no_input: bool = False,
    password: str | None = None,
) -> str:
    """Download and unpack a zipfile at a given URI.

    This will download the zipfile to the cookiecutter repository,
    and unpack into a temporary directory.

    :param zip_uri: The URI for the zipfile.
    :param is_url: Is the zip URI a URL or a file?
    :param clone_to_dir: The cookiecutter repository directory
        to put the archive into.
    :param no_input: Do not prompt for user input and eventually force a refresh of
        cached resources.
    :param password: The password to use when unpacking the repository.
    """
    return CacheTransaction.fetch_zip(
        zip_uri=zip_uri,
        is_url=is_url,
        clone_to_dir=clone_to_dir,
        no_input=no_input,
        password=password,
        prompt_and_delete_fn=prompt_and_delete,
        read_password_fn=read_repo_password,
        requests_get_fn=requests.get,
    )
