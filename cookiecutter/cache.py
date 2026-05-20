"""Cache management for downloaded repositories.

This module provides a unified interface for managing the download and caching
of repositories from various sources (git, hg, zip). It handles:
- Directory naming from URLs/URIs
- Overwrite strategy for existing cached content
- Temporary directory management
- Atomic migration from temp to cache (for persistent mode)
- Failure rollback
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING, Callable
from zipfile import BadZipFile, ZipFile

from cookiecutter.exceptions import (
    InvalidZipRepository,
    RepositoryCloneFailed,
    RepositoryNotFound,
    VCSNotInstalled,
)
from cookiecutter.utils import make_sure_path_exists, rmtree

if TYPE_CHECKING:
    from typing import Optional

logger = logging.getLogger(__name__)

BRANCH_ERRORS = [
    'error: pathspec',
    'unknown revision',
]


def get_repo_name_from_url(url: str) -> str:
    """Extract repository name from a URL or URI.

    Supports:
    - Git URLs: https://github.com/user/repo.git -> repo
    - Git SSH: git@github.com:user/repo.git -> repo
    - Mercurial URLs: https://bitbucket.org/user/repo -> repo
    - Zip URLs: https://example.com/path/to/repo.zip -> repo

    :param url: The URL or URI to extract the name from.
    :return: The extracted repository name.
    """
    url = url.rstrip('/')

    if '://' in url or '@' in url:
        if '@' in url and '://' not in url:
            path_part = url.split(':')[-1]
        else:
            path_part = url.rsplit('/', 1)[-1]

        if path_part.endswith('.git'):
            path_part = path_part[:-4]

        if path_part.endswith('.zip'):
            path_part = path_part[:-4]

        return os.path.basename(path_part)

    if os.path.isfile(url):
        basename = os.path.basename(url)
        if basename.endswith('.zip'):
            return basename[:-4]
        return os.path.splitext(basename)[0]

    return os.path.basename(url.rstrip('/'))


class CacheTransaction:
    """Context manager for a cache transaction.

    Encapsulates the entire lifecycle of downloading/extracting a repository:
    1. Determine cache directory name from URL
    2. Check if cache exists and handle overwrite strategy
    3. Create temporary directory for download/extraction
    4. On success:
       - If persist=True: atomically move temp directory to cache location
       - If persist=False: return the temporary directory (caller manages cleanup)
    5. On failure: always clean up temporary directory

    Usage for VCS (low-level API):
        with CacheTransaction(url, clone_to_dir, no_input, persist=True) as tx:
            if tx.should_download:
                subprocess.run([repo_type, 'clone', url, tx.repo_name], cwd=tx.temp_dir)
                tx.content_dir = os.path.join(tx.temp_dir, tx.repo_name)
        result_dir = tx.result_dir

    Usage for VCS (high-level API):
        result_dir = CacheTransaction.clone_vcs(
            repo_type, repo_url, checkout, clone_to_dir, no_input, prompt_strategy
        )

    Usage for zip (high-level API):
        result_dir = CacheTransaction.extract_zip(
            url, zip_path, clone_to_dir, no_input, password, read_password_fn, prompt_strategy
        )
    """

    def __init__(
        self,
        url: str,
        clone_to_dir: Path | str,
        no_input: bool = False,
        persist: bool = True,
        direct_content: bool = False,
        prompt_strategy: Optional[Callable[[str, bool], bool]] = None,
    ) -> None:
        """Initialize a cache transaction.

        :param url: The source URL or URI of the repository.
        :param clone_to_dir: The base directory for cached repositories.
        :param no_input: If True, suppress prompts and automatically overwrite.
        :param persist: If True, move content to cache_dir on success.
                        If False, keep content in temp_dir on success (caller manages cleanup).
        :param direct_content: If True, content is directly in temp_dir (e.g., zip extraction to root).
                               If False, content is in temp_dir/repo_name (e.g., git/hg clone, zip with top-level dir).
        :param prompt_strategy: Optional callable for handling existing cache.
                                Signature: (path: str, no_input: bool) -> bool
                                Returns True if content should be re-downloaded.
        """
        self.url = url
        self.clone_to_dir = Path(clone_to_dir).expanduser()
        self.no_input = no_input
        self.persist = persist
        self.direct_content = direct_content
        self.prompt_strategy = prompt_strategy

        self.repo_name = get_repo_name_from_url(url)
        self.cache_dir: str = os.path.normpath(
            os.path.join(self.clone_to_dir, self.repo_name)
        )
        self.temp_dir: str = ""
        self.content_dir: str = ""
        self.should_download: bool = False
        self.result_dir: str = ""
        self._completed: bool = False

        logger.debug(f'CacheTransaction initialized for {url}')
        logger.debug(f'cache_dir: {self.cache_dir}, repo_name: {self.repo_name}, persist: {persist}')

    def __enter__(self) -> 'CacheTransaction':
        """Start the cache transaction.

        Creates the base directory, checks for existing cache, and creates
        a temporary directory if needed.
        """
        make_sure_path_exists(self.clone_to_dir)

        if self.persist and os.path.isdir(self.cache_dir):
            if self.prompt_strategy is not None:
                self.should_download = self.prompt_strategy(
                    self.cache_dir, self.no_input
                )
            else:
                from cookiecutter.prompt import prompt_and_delete

                self.should_download = prompt_and_delete(
                    self.cache_dir, no_input=self.no_input
                )
        else:
            self.should_download = True

        # For non-persistent mode, we always download/extract
        # (no cache reuse for temp directories)
        if not self.persist:
            self.should_download = True

        logger.debug(f'should_download: {self.should_download}')

        if self.should_download:
            self.temp_dir = tempfile.mkdtemp(prefix='cookiecutter-cache-')
            if self.direct_content:
                self.content_dir = self.temp_dir
            logger.debug(f'Created temp_dir: {self.temp_dir}')
        else:
            self.result_dir = self.cache_dir

        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        """Complete or rollback the cache transaction.

        If no exception occurred and should_download is True:
            - If persist=True: move content from temp_dir to cache_dir
            - If persist=False: set result_dir to content_dir
        If an exception occurred:
            Always clean up temp_dir
        """
        if exc_type is not None:
            self._rollback()
            return False

        if self.should_download and not self._completed:
            self._commit()

        return True

    def _commit(self) -> None:
        """Commit the transaction.

        For persist=True: move content to cache directory.
        For persist=False: set result_dir to content_dir (caller manages cleanup).
        """
        if self.direct_content:
            source_dir = self.temp_dir
        else:
            if not self.content_dir:
                self.content_dir = os.path.join(self.temp_dir, self.repo_name)
            source_dir = self.content_dir

        if not os.path.isdir(source_dir):
            msg = f"Content directory '{source_dir}' does not exist, cannot commit cache transaction"
            raise RuntimeError(msg)

        if self.persist:
            cache_path = Path(self.cache_dir).resolve()
            source_path = Path(source_dir).resolve()

            if cache_path.is_dir():
                rmtree(cache_path)

            cache_parent = cache_path.parent
            if not cache_parent.is_dir():
                make_sure_path_exists(cache_parent)

            shutil.move(str(source_path), str(cache_path))
            logger.debug(f'Committed cache: moved {source_path} to {cache_path}')

            if not self.direct_content and os.path.isdir(self.temp_dir):
                rmtree(self.temp_dir)
                logger.debug(f'Cleaned up temp_dir: {self.temp_dir}')

            self.result_dir = str(cache_path)
        else:
            self.result_dir = source_dir
            logger.debug(f'Committed temp cache: {source_dir}')

        self._completed = True

    def _rollback(self) -> None:
        """Rollback the transaction: clean up temporary directory."""
        if self.temp_dir and os.path.isdir(self.temp_dir):
            rmtree(self.temp_dir)
            logger.debug(f'Rolled back cache transaction, cleaned up: {self.temp_dir}')

    @classmethod
    def clone_vcs(
        cls,
        repo_type: str,
        repo_url: str,
        checkout: str | None,
        clone_to_dir: Path | str,
        no_input: bool = False,
        prompt_strategy: Optional[Callable[[str, bool], bool]] = None,
    ) -> str:
        """High-level API to clone a VCS repository with cache management.

        :param repo_type: The VCS type ('git' or 'hg').
        :param repo_url: The URL of the repository to clone.
        :param checkout: Optional branch, tag, or commit to checkout after clone.
        :param clone_to_dir: The base directory for cached repositories.
        :param no_input: If True, suppress prompts and automatically overwrite.
        :param prompt_strategy: Optional callable for handling existing cache.
        :return: Path to the cloned directory.
        """
        if not which(repo_type):
            msg = f"'{repo_type}' is not installed."
            raise VCSNotInstalled(msg)

        repo_url = repo_url.rstrip('/')

        tx = cls(
            url=repo_url,
            clone_to_dir=clone_to_dir,
            no_input=no_input,
            persist=True,
            direct_content=False,
            prompt_strategy=prompt_strategy,
        )

        with tx:
            if not tx.should_download:
                pass  # result_dir already set in __enter__
            else:
                temp_repo_dir = os.path.join(tx.temp_dir, tx.repo_name)

                try:
                    subprocess.check_output(
                        [repo_type, 'clone', repo_url, tx.repo_name],
                        cwd=tx.temp_dir,
                        stderr=subprocess.STDOUT,
                    )
                    if checkout is not None:
                        checkout_params = [checkout]
                        if repo_type == "hg":
                            checkout_params.insert(0, "--")
                        subprocess.check_output(
                            [repo_type, 'checkout', *checkout_params],
                            cwd=temp_repo_dir,
                            stderr=subprocess.STDOUT,
                        )
                except subprocess.CalledProcessError as clone_error:
                    output = clone_error.output.decode('utf-8')
                    if 'not found' in output.lower():
                        msg = (
                            f'The repository {repo_url} could not be found, '
                            'have you made a typo?'
                        )
                        raise RepositoryNotFound(msg) from clone_error
                    if any(error in output for error in BRANCH_ERRORS):
                        msg = (
                            f'The {checkout} branch of repository '
                            f'{repo_url} could not found, have you made a typo?'
                        )
                        raise RepositoryCloneFailed(msg) from clone_error
                    logger.exception('git clone failed with error: %s', output)
                    raise

                tx.content_dir = temp_repo_dir

        return tx.result_dir

    @classmethod
    def extract_zip(
        cls,
        url: str,
        zip_path: str,
        clone_to_dir: Path | str,
        no_input: bool = False,
        password: str | None = None,
        read_password_fn: Optional[Callable[[str], str]] = None,
        prompt_strategy: Optional[Callable[[str, bool], bool]] = None,
    ) -> str:
        """High-level API to extract a zip file with cache management.

        :param url: The source URL or URI of the repository (for cache naming).
        :param zip_path: Path to the zip file to extract.
        :param clone_to_dir: The base directory for cached repositories.
        :param no_input: If True, suppress prompts and automatically overwrite.
        :param password: Optional password for protected zip files.
        :param read_password_fn: Optional function to prompt for password.
        :param prompt_strategy: Optional callable for handling existing cache.
        :return: Path to the extracted directory.
        """
        tx = cls(
            url=url,
            clone_to_dir=clone_to_dir,
            no_input=no_input,
            persist=False,
            direct_content=False,
            prompt_strategy=prompt_strategy,
        )

        with tx:
            if not tx.should_download:
                pass  # result_dir already set in __enter__
            else:
                try:
                    with ZipFile(zip_path) as zip_file:
                        if len(zip_file.namelist()) == 0:
                            msg = f'Zip repository {url} is empty'
                            raise InvalidZipRepository(msg)

                        first_filename = zip_file.namelist()[0]
                        if not first_filename.endswith('/'):
                            msg = f"Zip repository {url} does not include a top-level directory"
                            raise InvalidZipRepository(msg)

                        project_name = first_filename[:-1]
                        extract_dir = os.path.join(tx.temp_dir, project_name)

                        try:
                            zip_file.extractall(path=tx.temp_dir)
                        except RuntimeError as runtime_err:
                            if password is not None:
                                try:
                                    zip_file.extractall(
                                        path=tx.temp_dir, pwd=password.encode('utf-8')
                                    )
                                except RuntimeError as e:
                                    msg = 'Invalid password provided for protected repository'
                                    raise InvalidZipRepository(msg) from e
                            elif tx.no_input:
                                msg = 'Unable to unlock password protected repository'
                                raise InvalidZipRepository(msg) from runtime_err
                            else:
                                if read_password_fn is None:
                                    from cookiecutter.prompt import read_repo_password
                                    read_password_fn = read_repo_password

                                retry: int | None = 0
                                while retry is not None:
                                    try:
                                        user_password = read_password_fn('Repo password')
                                        zip_file.extractall(
                                            path=tx.temp_dir, pwd=user_password.encode('utf-8')
                                        )
                                        retry = None
                                    except RuntimeError as e:  # noqa: PERF203
                                        retry += 1  # type: ignore[operator]
                                        if retry == 3:
                                            msg = (
                                                'Invalid password provided for protected repository'
                                            )
                                            raise InvalidZipRepository(msg) from e

                except BadZipFile as e:
                    msg = f'Zip repository {url} is not a valid zip archive:'
                    raise InvalidZipRepository(msg) from e

                tx.content_dir = extract_dir

        return tx.result_dir

    @classmethod
    def fetch_zip(
        cls,
        zip_uri: str,
        is_url: bool,
        clone_to_dir: Path | str,
        no_input: bool = False,
        password: str | None = None,
        prompt_and_delete_fn: Optional[Callable[[str, bool], bool]] = None,
        read_password_fn: Optional[Callable[[str], str]] = None,
        requests_get_fn: Optional[Callable] = None,
    ) -> str:
        """High-level API to download and extract a zip file.

        This handles the full lifecycle:
        1. If it's a URL, download the zip file (with overwrite strategy)
        2. Extract the zip file
        3. Handle password-protected zip files
        4. Wrap all zip-related exceptions

        :param zip_uri: The URI for the zipfile (URL or local path).
        :param is_url: Is the zip URI a URL or a file?
        :param clone_to_dir: The base directory for cached repositories.
        :param no_input: If True, suppress prompts and automatically overwrite.
        :param password: Optional password for protected zip files.
        :param prompt_and_delete_fn: Function to prompt for overwrite confirmation.
                                     Signature: (path: str, no_input: bool) -> bool
        :param read_password_fn: Function to prompt for password.
                                 Signature: (prompt: str) -> str
        :param requests_get_fn: Function to download URL content.
                                Signature: (url, stream, timeout) -> Response
        :return: Path to the extracted directory.
        """
        import requests as requests_lib

        if prompt_and_delete_fn is None:
            from cookiecutter.prompt import prompt_and_delete
            prompt_and_delete_fn = prompt_and_delete

        if requests_get_fn is None:
            requests_get_fn = requests_lib.get

        if is_url:
            zip_filename = zip_uri.rsplit('/', 1)[1]
            zip_path = os.path.join(Path(clone_to_dir).expanduser(), zip_filename)

            if os.path.exists(zip_path):
                download = prompt_and_delete_fn(zip_path, no_input)
            else:
                download = True

            if download:
                r = requests_get_fn(zip_uri, stream=True, timeout=100)
                with open(zip_path, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=1024):
                        if chunk:
                            f.write(chunk)
        else:
            zip_path = os.path.abspath(zip_uri)

        return cls.extract_zip(
            url=zip_uri,
            zip_path=zip_path,
            clone_to_dir=clone_to_dir,
            no_input=no_input,
            password=password,
            read_password_fn=read_password_fn,
        )
