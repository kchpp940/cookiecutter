"""Utility functions for handling and fetching repo archives in zip format."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import requests

from cookiecutter.exceptions import InvalidZipRepository
from cookiecutter.prompt import prompt_and_delete, read_repo_password
from cookiecutter.runtime import ensure_environment_prepared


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

    The clone_to_dir MUST already exist, be writable, and have user home
    already expanded. Directory preparation is the responsibility of the
    caller, typically through RuntimeEnvironment.

    :param zip_uri: The URI for the zipfile.
    :param is_url: Is the zip URI a URL or a file?
    :param clone_to_dir: The cookiecutter repository directory
        to put the archive into. Must already exist.
    :param no_input: Do not prompt for user input and eventually force a refresh of
        cached resources.
    :param password: The password to use when unpacking the repository.
    :raises EnvironmentNotPreparedError: If clone_to_dir doesn't exist.
    """
    ensure_environment_prepared(clone_to_dir, "unzipping repository")
    clone_to_dir = Path(clone_to_dir)

    if is_url:
        identifier = zip_uri.rsplit('/', 1)[1]
        zip_path = os.path.join(clone_to_dir, identifier)

        if os.path.exists(zip_path):
            download = prompt_and_delete(zip_path, no_input=no_input)
        else:
            download = True

        if download:
            r = requests.get(zip_uri, stream=True, timeout=100)
            with open(zip_path, 'wb') as f:
                for chunk in r.iter_content(chunk_size=1024):
                    if chunk:
                        f.write(chunk)
    else:
        zip_path = os.path.abspath(zip_uri)

    try:
        with ZipFile(zip_path) as zip_file:
            if len(zip_file.namelist()) == 0:
                msg = f'Zip repository {zip_uri} is empty'
                raise InvalidZipRepository(msg)

            first_filename = zip_file.namelist()[0]
            if not first_filename.endswith('/'):
                msg = f"Zip repository {zip_uri} does not include a top-level directory"
                raise InvalidZipRepository(msg)

            project_name = first_filename[:-1]
            unzip_base = tempfile.mkdtemp()
            unzip_path = os.path.join(unzip_base, project_name)

            try:
                zip_file.extractall(path=unzip_base)
            except RuntimeError as runtime_err:
                if password is not None:
                    try:
                        zip_file.extractall(
                            path=unzip_base, pwd=password.encode('utf-8')
                        )
                    except RuntimeError as e:
                        msg = 'Invalid password provided for protected repository'
                        raise InvalidZipRepository(msg) from e
                elif no_input:
                    msg = 'Unable to unlock password protected repository'
                    raise InvalidZipRepository(msg) from runtime_err
                else:
                    retry: int | None = 0
                    while retry is not None:
                        try:
                            password = read_repo_password('Repo password')
                            zip_file.extractall(
                                path=unzip_base, pwd=password.encode('utf-8')
                            )
                            retry = None
                        except RuntimeError as e:
                            retry += 1
                            if retry == 3:
                                msg = (
                                    'Invalid password provided for protected repository'
                                )
                                raise InvalidZipRepository(msg) from e

    except BadZipFile as e:
        msg = f'Zip repository {zip_uri} is not a valid zip archive:'
        raise InvalidZipRepository(msg) from e

    return unzip_path
