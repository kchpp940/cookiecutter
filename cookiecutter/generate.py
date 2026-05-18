"""Functions for generating a project from a project template."""

from __future__ import annotations

import fnmatch
import json
import logging
import os
import shutil
import warnings
from abc import ABC, abstractmethod
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from binaryornot.check import is_binary
from jinja2 import Environment, FileSystemLoader
from jinja2.exceptions import TemplateSyntaxError, UndefinedError
from rich.prompt import InvalidResponse

from cookiecutter.exceptions import (
    ContextDecodingException,
    EmptyDirNameException,
    OutputDirExistsException,
    UndefinedVariableInTemplate,
)
from cookiecutter.find import find_template
from cookiecutter.hooks import run_hook_from_repo_dir, run_pre_prompt_hook
from cookiecutter.prompt import YesNoPrompt
from cookiecutter.replay import dump as dump_replay
from cookiecutter.utils import (
    create_env_with_context,
    make_sure_path_exists,
    rmtree,
    work_in,
)

logger = logging.getLogger(__name__)


@dataclass
class TemplateResult:
    """Result of a dry-run operation for a single template."""

    template_name: str
    project_dir: str
    output_root: str
    directories: list[str] = field(default_factory=list)
    files_to_render: list[str] = field(default_factory=list)
    files_to_copy: list[str] = field(default_factory=list)
    files_to_skip: list[str] = field(default_factory=list)
    hooks_skipped: list[str] = field(default_factory=list)
    replay_skipped: bool = False
    nested_templates: list["TemplateResult"] = field(default_factory=list)
    _all_paths: set[str] = field(default_factory=set, repr=False)

    def add_directory(self, path: str) -> None:
        if path not in self._all_paths:
            self._all_paths.add(path)
            self.directories.append(path)

    def add_file_to_copy(self, path: str) -> None:
        if path not in self._all_paths:
            self._all_paths.add(path)
            self.files_to_copy.append(path)

    def add_file_to_render(self, path: str) -> None:
        if path not in self._all_paths:
            self._all_paths.add(path)
            self.files_to_render.append(path)

    def add_file_to_skip(self, path: str) -> None:
        if path not in self._all_paths:
            self._all_paths.add(path)
            self.files_to_skip.append(path)

    def add_hook_skipped(self, hook_name: str) -> None:
        self.hooks_skipped.append(hook_name)

    def set_replay_skipped(self) -> None:
        self.replay_skipped = True

    def add_nested_template(self, nested: "TemplateResult") -> None:
        self.nested_templates.append(nested)

    def total_items(self) -> int:
        total = (
            len(self.directories)
            + len(self.files_to_render)
            + len(self.files_to_copy)
            + len(self.files_to_skip)
        )
        for nested in self.nested_templates:
            total += nested.total_items()
        return total

    def _format_summary(self, indent: str = "") -> list[str]:
        lines = []
        next_indent = indent + "  "

        lines.append(f"{indent}Template: {self.template_name}")
        lines.append(f"{indent}  Output root: {self.output_root}")
        lines.append(f"{indent}  Project directory: {self.project_dir}")

        if self.directories:
            lines.append(f"{indent}  Directories to create ({len(self.directories)}):")
            for d in self.directories:
                lines.append(f"{next_indent}  [DIR]  {d}")

        if self.files_to_render:
            lines.append(f"{indent}  Files to render ({len(self.files_to_render)}):")
            for f in self.files_to_render:
                lines.append(f"{next_indent}  [REND] {f}")

        if self.files_to_copy:
            lines.append(f"{indent}  Files to copy ({len(self.files_to_copy)}):")
            for f in self.files_to_copy:
                lines.append(f"{next_indent}  [COPY] {f}")

        if self.files_to_skip:
            lines.append(f"{indent}  Files to skip ({len(self.files_to_skip)}):")
            for f in self.files_to_skip:
                lines.append(f"{next_indent}  [SKIP] {f}")

        if self.hooks_skipped:
            lines.append(f"{indent}  Hooks skipped ({len(self.hooks_skipped)}):")
            for h in self.hooks_skipped:
                lines.append(f"{next_indent}  [HOOK] {h}")

        if self.replay_skipped:
            lines.append(f"{indent}  [REPLAY] Replay saving skipped")

        for nested in self.nested_templates:
            lines.append("")
            lines.extend(nested._format_summary(next_indent))

        return lines

    def summary(self) -> str:
        lines = self._format_summary("")
        lines.append("")
        lines.append(f"Total: {self.total_items()} items planned")
        return "\n".join(lines)


@dataclass
class DryRunResult:
    """Result of a dry-run operation containing the plan of files to create.

    This is a wrapper around the root TemplateResult for backward compatibility.
    """

    root: TemplateResult

    @property
    def project_dir(self) -> str:
        return self.root.project_dir

    @property
    def directories(self) -> list[str]:
        return self.root.directories

    @property
    def files_to_create(self) -> list[str]:
        return self.root.files_to_render

    @property
    def files_to_skip(self) -> list[str]:
        return self.root.files_to_skip

    @property
    def files_to_copy(self) -> list[str]:
        return self.root.files_to_copy

    @property
    def files_to_render(self) -> list[str]:
        return self.root.files_to_render

    @property
    def hooks_skipped(self) -> list[str]:
        return self.root.hooks_skipped

    @property
    def replay_skipped(self) -> bool:
        return self.root.replay_skipped

    def add_directory(self, path: str) -> None:
        self.root.add_directory(path)

    def add_file_to_create(self, path: str) -> None:
        self.root.add_file_to_render(path)

    def add_file_to_skip(self, path: str) -> None:
        self.root.add_file_to_skip(path)

    def add_file_to_copy(self, path: str) -> None:
        self.root.add_file_to_copy(path)

    def add_file_to_render(self, path: str) -> None:
        self.root.add_file_to_render(path)

    def add_hook_skipped(self, hook_name: str) -> None:
        self.root.add_hook_skipped(hook_name)

    def set_replay_skipped(self) -> None:
        self.root.set_replay_skipped()

    def summary(self) -> str:
        return self.root.summary()


class FileOperationExecutor(ABC):
    """Abstract base class for file operation executors.

    This defines the interface for all file system operations performed during
    project generation. Different implementations can either perform real
    operations (RealExecutor) or just collect a plan (DryRunExecutor).
    """

    @abstractmethod
    def create_directory(self, path: Path) -> bool:
        """Create a directory if it doesn't exist.

        :param path: Path to the directory to create.
        :return: True if the directory was created, False if it already existed.
        """

    @abstractmethod
    def copy_file(self, src: str, dst: str) -> None:
        """Copy a file from src to dst, preserving permissions.

        :param src: Source file path.
        :param dst: Destination file path.
        """

    @abstractmethod
    def copy_file_permissions(self, src: str, dst: str) -> None:
        """Copy only permissions from src file to dst file.

        :param src: Source file path.
        :param dst: Destination file path.
        """

    @abstractmethod
    def copy_tree(self, src: str, dst: str) -> None:
        """Recursively copy a directory tree from src to dst.

        :param src: Source directory path.
        :param dst: Destination directory path.
        """

    @abstractmethod
    def remove_tree(self, path: str) -> None:
        """Remove a project directory tree.

        This is used for project directories that are being generated.
        In dry-run mode, this operation is forbidden.

        :param path: Path to the project directory to remove.
        """

    @abstractmethod
    def cleanup_temp_repo(self, path: str) -> None:
        """Clean up a temporary repository directory.

        This is used for temporary repos created during template cloning
        or pre_prompt hook processing. This operation is always allowed,
        even in dry-run mode.

        :param path: Path to the temporary repository to clean up.
        """

    @abstractmethod
    def write_file(self, path: str, content: str, newline: str) -> None:
        """Write content to a file.

        :param path: Path to the file to write.
        :param content: Content to write.
        :param newline: Newline character to use.
        """

    @abstractmethod
    def run_hook(
        self,
        repo_dir: Path | str,
        hook_name: str,
        project_dir: Path | str,
        context: dict[str, Any],
        delete_project_on_failure: bool,
    ) -> None:
        """Run a hook from the repo directory.

        :param repo_dir: Project template input directory.
        :param hook_name: The hook to execute.
        :param project_dir: The directory to execute the script from.
        :param context: Cookiecutter project context.
        :param delete_project_on_failure: Delete the project directory on hook failure.
        """

    @abstractmethod
    def handle_existing_directory(
        self, path: Path, overwrite_if_exists: bool
    ) -> None:
        """Handle the case when a directory already exists.

        :param path: Path to the existing directory.
        :param overwrite_if_exists: Whether to allow overwriting.
        :raises OutputDirExistsException: If directory exists and overwrite is not allowed.
        """

    @abstractmethod
    def should_skip_existing_file(self, path: str, skip_if_file_exists: bool) -> bool:
        """Check if an existing file should be skipped.

        :param path: Path to check.
        :param skip_if_file_exists: Whether to skip if file exists.
        :return: True if the file should be skipped.
        """

    @abstractmethod
    def record_rendered_file(self, path: str, is_binary: bool) -> None:
        """Record a file that would be rendered or copied.

        :param path: Path to the file.
        :param is_binary: Whether the file is binary (copy only) or text (render).
        """

    @abstractmethod
    def dump_replay(
        self,
        replay_dir: Path | str,
        template_name: str,
        context: dict[str, Any],
    ) -> None:
        """Save replay context to file.

        :param replay_dir: Directory to save the replay file.
        :param template_name: Name of the template.
        :param context: Cookiecutter context to save.
        """

    @abstractmethod
    def run_pre_prompt_hook(self, repo_dir: Path | str) -> Path | str:
        """Run pre_prompt hook from repo directory.

        :param repo_dir: Project template input directory.
        :return: Possibly modified repo directory path.
        """

    def enter_template(
        self, template_name: str, project_dir: str, output_root: str
    ) -> None:
        """Called when entering a new template (including nested ones).

        Default implementation does nothing. Override in dry-run mode
        to track template hierarchy.

        :param template_name: Name of the template being processed.
        :param project_dir: Project directory for this template.
        :param output_root: Output root directory for this template.
        """
        pass

    def exit_template(self) -> None:
        """Called when exiting the current template.

        Default implementation does nothing. Override in dry-run mode
        to track template hierarchy.
        """
        pass


class RealExecutor(FileOperationExecutor):
    """Executor that performs real file system operations."""

    def create_directory(self, path: Path) -> bool:
        path_exists = path.exists()
        if not path_exists:
            make_sure_path_exists(path)
        return not path_exists

    def copy_file(self, src: str, dst: str) -> None:
        shutil.copyfile(src, dst)
        shutil.copymode(src, dst)

    def copy_file_permissions(self, src: str, dst: str) -> None:
        shutil.copymode(src, dst)

    def copy_tree(self, src: str, dst: str) -> None:
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        shutil.copytree(src, dst)

    def remove_tree(self, path: str) -> None:
        rmtree(path)

    def cleanup_temp_repo(self, path: str) -> None:
        rmtree(path)

    def write_file(self, path: str, content: str, newline: str) -> None:
        with open(path, 'w', encoding='utf-8', newline=newline) as fh:
            fh.write(content)

    def run_hook(
        self,
        repo_dir: Path | str,
        hook_name: str,
        project_dir: Path | str,
        context: dict[str, Any],
        delete_project_on_failure: bool,
    ) -> None:
        run_hook_from_repo_dir(
            repo_dir, hook_name, project_dir, context, delete_project_on_failure
        )

    def handle_existing_directory(
        self, path: Path, overwrite_if_exists: bool
    ) -> None:
        if not overwrite_if_exists:
            msg = f'Error: "{path}" directory already exists'
            raise OutputDirExistsException(msg)
        logger.debug('Output directory %s already exists, overwriting it', path)

    def should_skip_existing_file(self, path: str, skip_if_file_exists: bool) -> bool:
        if skip_if_file_exists and os.path.exists(path):
            logger.debug('The resulting file already exists: %s', path)
            return True
        return False

    def record_rendered_file(self, path: str, is_binary: bool) -> None:
        pass

    def dump_replay(
        self,
        replay_dir: Path | str,
        template_name: str,
        context: dict[str, Any],
    ) -> None:
        from cookiecutter.main import dump as main_dump
        main_dump(replay_dir, template_name, context)

    def run_pre_prompt_hook(self, repo_dir: Path | str) -> Path | str:
        return run_pre_prompt_hook(repo_dir)


class DryRunExecutor(FileOperationExecutor):
    """Executor that only collects the plan without performing any operations."""

    def __init__(self) -> None:
        # Create a root placeholder template result that will be updated
        # when enter_template is called for the first time
        root_template = TemplateResult(
            template_name="",
            project_dir="",
            output_root="",
        )
        self.template_stack: list[TemplateResult] = [root_template]
        self._root_initialized = False

    @property
    def current(self) -> TemplateResult:
        """Get the current template result (top of the stack)."""
        if not self.template_stack:
            raise RuntimeError("No template context active")
        return self.template_stack[-1]

    @property
    def result(self) -> DryRunResult:
        """Get the final DryRunResult wrapper for backward compatibility."""
        if not self.template_stack:
            raise RuntimeError("No template context active")
        return DryRunResult(root=self.template_stack[0])

    def enter_template(
        self, template_name: str, project_dir: str, output_root: str
    ) -> None:
        if not self._root_initialized:
            # Update the root placeholder with actual values
            root = self.template_stack[0]
            root.template_name = template_name
            root.project_dir = project_dir
            root.output_root = output_root
            self._root_initialized = True
        else:
            template_result = TemplateResult(
                template_name=template_name,
                project_dir=project_dir,
                output_root=output_root,
            )
            self.current.add_nested_template(template_result)
            self.template_stack.append(template_result)

    def exit_template(self) -> None:
        if len(self.template_stack) > 1:
            self.template_stack.pop()

    def create_directory(self, path: Path) -> bool:
        path_str = str(path)
        if not path.exists():
            self.current.add_directory(path_str)
            return True
        return False

    def copy_file(self, src: str, dst: str) -> None:
        self.current.add_file_to_copy(dst)

    def copy_file_permissions(self, src: str, dst: str) -> None:
        pass

    def copy_tree(self, src: str, dst: str) -> None:
        self.current.add_directory(dst)
        for dirpath, dirnames, filenames in os.walk(src):
            rel_dir = os.path.relpath(dirpath, src)
            for filename in filenames:
                if rel_dir == '.':
                    dst_path = os.path.normpath(os.path.join(dst, filename))
                else:
                    dst_path = os.path.normpath(os.path.join(dst, rel_dir, filename))
                self.current.add_file_to_copy(dst_path)

    def remove_tree(self, path: str) -> None:
        pass

    def cleanup_temp_repo(self, path: str) -> None:
        rmtree(path)

    def write_file(self, path: str, content: str, newline: str) -> None:
        pass

    def run_hook(
        self,
        repo_dir: Path | str,
        hook_name: str,
        project_dir: Path | str,
        context: dict[str, Any],
        delete_project_on_failure: bool,
    ) -> None:
        self.current.add_hook_skipped(hook_name)

    def handle_existing_directory(
        self, path: Path, overwrite_if_exists: bool
    ) -> None:
        if not overwrite_if_exists:
            msg = f'Error: "{path}" directory already exists'
            raise OutputDirExistsException(msg)
        logger.debug('Output directory %s already exists, overwriting it', path)

    def should_skip_existing_file(self, path: str, skip_if_file_exists: bool) -> bool:
        if skip_if_file_exists and os.path.exists(path):
            logger.debug('The resulting file already exists: %s', path)
            self.current.add_file_to_skip(path)
            return True
        return False

    def record_rendered_file(self, path: str, is_binary: bool) -> None:
        if is_binary:
            self.current.add_file_to_copy(path)
        else:
            self.current.add_file_to_render(path)

    def dump_replay(
        self,
        replay_dir: Path | str,
        template_name: str,
        context: dict[str, Any],
    ) -> None:
        self.current.set_replay_skipped()

    def run_pre_prompt_hook(self, repo_dir: Path | str) -> Path | str:
        self.current.add_hook_skipped('pre_prompt')
        return repo_dir


def is_copy_only_path(path: str, context: dict[str, Any]) -> bool:
    """Check whether the given `path` should only be copied and not rendered.

    Returns True if `path` matches a pattern in the given `context` dict,
    otherwise False.

    :param path: A file-system path referring to a file or dir that
        should be rendered or just copied.
    :param context: cookiecutter context.
    """
    try:
        for dont_render in context['cookiecutter']['_copy_without_render']:
            if fnmatch.fnmatch(path, dont_render):
                return True
    except KeyError:
        return False

    return False


def apply_overwrites_to_context(
    context: dict[str, Any],
    overwrite_context: dict[str, Any],
    *,
    in_dictionary_variable: bool = False,
) -> None:
    """Modify the given context in place based on the overwrite_context."""
    for variable, overwrite in overwrite_context.items():
        if variable not in context:
            if not in_dictionary_variable:
                # We are dealing with a new variable on first level, ignore
                continue
            # We are dealing with a new dictionary variable in a deeper level
            context[variable] = overwrite

        context_value = context[variable]
        if isinstance(context_value, list):
            if in_dictionary_variable:
                context[variable] = overwrite
                continue
            if isinstance(overwrite, list):
                # We are dealing with a multichoice variable
                # Let's confirm all choices are valid for the given context
                if set(overwrite).issubset(set(context_value)):
                    context[variable] = overwrite
                else:
                    msg = (
                        f"{overwrite} provided for multi-choice variable "
                        f"{variable}, but valid choices are {context_value}"
                    )
                    raise ValueError(msg)
            else:
                # We are dealing with a choice variable
                if overwrite in context_value:
                    # This overwrite is actually valid for the given context
                    # Let's set it as default (by definition first item in list)
                    # see ``cookiecutter.prompt.prompt_choice_for_config``
                    context_value.remove(overwrite)
                    context_value.insert(0, overwrite)
                else:
                    msg = (
                        f"{overwrite} provided for choice variable "
                        f"{variable}, but the choices are {context_value}."
                    )
                    raise ValueError(msg)
        elif isinstance(context_value, dict) and isinstance(overwrite, dict):
            # Partially overwrite some keys in original dict
            apply_overwrites_to_context(
                context_value, overwrite, in_dictionary_variable=True
            )
            context[variable] = context_value
        elif isinstance(context_value, bool) and isinstance(overwrite, str):
            # We are dealing with a boolean variable
            # Convert overwrite to its boolean counterpart
            try:
                context[variable] = YesNoPrompt().process_response(overwrite)
            except InvalidResponse as err:
                msg = (
                    f"{overwrite} provided for variable "
                    f"{variable} could not be converted to a boolean."
                )
                raise ValueError(msg) from err
        else:
            # Simply overwrite the value for this variable
            context[variable] = overwrite


def generate_context(
    context_file: str = 'cookiecutter.json',
    default_context: dict[str, Any] | None = None,
    extra_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate the context for a Cookiecutter project template.

    Loads the JSON file as a Python object, with key being the JSON filename.

    :param context_file: JSON file containing key/value pairs for populating
        the cookiecutter's variables.
    :param default_context: Dictionary containing config to take into account.
    :param extra_context: Dictionary containing configuration overrides
    """
    context = OrderedDict([])

    try:
        with open(context_file, encoding='utf-8') as file_handle:
            obj = json.load(file_handle, object_pairs_hook=OrderedDict)
    except ValueError as e:
        # JSON decoding error.  Let's throw a new exception that is more
        # friendly for the developer or user.
        full_fpath = os.path.abspath(context_file)
        json_exc_message = str(e)
        our_exc_message = (
            f"JSON decoding error while loading '{full_fpath}'. "
            f"Decoding error details: '{json_exc_message}'"
        )
        raise ContextDecodingException(our_exc_message) from e

    # Add the Python object to the context dictionary
    file_name = os.path.split(context_file)[1]
    file_stem = file_name.split('.')[0]
    context[file_stem] = obj

    # Overwrite context variable defaults with the default context from the
    # user's global config, if available
    if default_context:
        try:
            apply_overwrites_to_context(obj, default_context)
        except ValueError as error:
            warnings.warn(f"Invalid default received: {error}")
    if extra_context:
        apply_overwrites_to_context(obj, extra_context)

    logger.debug('Context generated is %s', context)
    return context


def generate_file(
    project_dir: str,
    infile: str,
    context: dict[str, Any],
    env: Environment,
    skip_if_file_exists: bool = False,
    executor: FileOperationExecutor | None = None,
) -> None:
    """Render filename of infile as name of outfile, handle infile correctly.

    Dealing with infile appropriately:

        a. If infile is a binary file, copy it over without rendering.
        b. If infile is a text file, render its contents and write the
           rendered infile to outfile.

    Precondition:

        When calling `generate_file()`, the root template dir must be the
        current working directory. Using `utils.work_in()` is the recommended
        way to perform this directory change.

    :param project_dir: Absolute path to the resulting generated project.
    :param infile: Input file to generate the file from. Relative to the root
        template dir.
    :param context: Dict for populating the cookiecutter's variables.
    :param env: Jinja2 template execution environment.
    :param skip_if_file_exists: Skip the files in the corresponding directories
        if they already exist.
    :param executor: File operation executor to use.
    """
    if executor is None:
        executor = RealExecutor()

    logger.debug('Processing file %s', infile)

    # Render the path to the output file (not including the root project dir)
    outfile_tmpl = env.from_string(infile)

    outfile = os.path.join(project_dir, outfile_tmpl.render(**context))
    file_name_is_empty = os.path.isdir(outfile)
    if file_name_is_empty:
        logger.debug('The resulting file name is empty: %s', outfile)
        return

    if executor.should_skip_existing_file(outfile, skip_if_file_exists):
        return

    logger.debug('Created file at %s', outfile)

    # Check if binary (copy only) or text (render)
    file_is_binary = is_binary(infile)
    executor.record_rendered_file(outfile, file_is_binary)

    if file_is_binary:
        logger.debug('Copying binary %s to %s without rendering', infile, outfile)
        executor.copy_file(infile, outfile)
        return

    # Force fwd slashes on Windows for get_template
    # This is a by-design Jinja issue
    infile_fwd_slashes = infile.replace(os.path.sep, '/')

    # Render the file
    try:
        tmpl = env.get_template(infile_fwd_slashes)
    except TemplateSyntaxError as exception:
        # Disable translated so that printed exception contains verbose
        # information about syntax error location
        exception.translated = False
        raise
    rendered_file = tmpl.render(**context)

    if context['cookiecutter'].get('_new_lines', False):
        # Use `_new_lines` from context, if configured.
        newline = context['cookiecutter']['_new_lines']
        logger.debug('Using configured newline character %s', repr(newline))
    else:
        # Detect original file newline to output the rendered file.
        # Note that newlines can be a tuple if file contains mixed line endings.
        # In this case, we pick the first line ending we detected.
        with open(infile, encoding='utf-8') as rd:
            rd.readline()  # Read only the first line to load a 'newlines' value.
        newline = rd.newlines[0] if isinstance(rd.newlines, tuple) else rd.newlines
        logger.debug('Using detected newline character %s', repr(newline))

    logger.debug('Writing contents to file %s', outfile)

    executor.write_file(outfile, rendered_file, newline)

    # Apply file permissions to output file
    executor.copy_file_permissions(infile, outfile)


def render_and_create_dir(
    dirname: str,
    context: dict[str, Any],
    output_dir: Path | str,
    environment: Environment,
    overwrite_if_exists: bool = False,
    executor: FileOperationExecutor | None = None,
) -> tuple[Path, bool]:
    """Render name of a directory, create the directory, return its path."""
    if executor is None:
        executor = RealExecutor()

    if not dirname or dirname == "":
        msg = 'Error: directory name is empty'
        raise EmptyDirNameException(msg)

    name_tmpl = environment.from_string(dirname)
    rendered_dirname = name_tmpl.render(**context)

    dir_to_create = Path(output_dir, rendered_dirname)

    logger.debug(
        'Rendered dir %s must exist in output_dir %s', dir_to_create, output_dir
    )

    output_dir_exists = dir_to_create.exists()

    if output_dir_exists:
        executor.handle_existing_directory(dir_to_create, overwrite_if_exists)
    else:
        executor.create_directory(dir_to_create)

    return dir_to_create, not output_dir_exists


def _run_hook_from_repo_dir(
    repo_dir: str,
    hook_name: str,
    project_dir: Path | str,
    context: dict[str, Any],
    delete_project_on_failure: bool,
) -> None:
    """Run hook from repo directory, clean project directory if hook fails.

    :param repo_dir: Project template input directory.
    :param hook_name: The hook to execute.
    :param project_dir: The directory to execute the script from.
    :param context: Cookiecutter project context.
    :param delete_project_on_failure: Delete the project directory on hook
        failure?
    """
    warnings.warn(
        "The '_run_hook_from_repo_dir' function is deprecated, "
        "use 'cookiecutter.hooks.run_hook_from_repo_dir' instead",
        DeprecationWarning,
        2,
    )
    run_hook_from_repo_dir(
        repo_dir, hook_name, project_dir, context, delete_project_on_failure
    )


def generate_files(
    repo_dir: Path | str,
    context: dict[str, Any] | None = None,
    output_dir: Path | str = '.',
    overwrite_if_exists: bool = False,
    skip_if_file_exists: bool = False,
    accept_hooks: bool = True,
    keep_project_on_failure: bool = False,
    executor: FileOperationExecutor | None = None,
) -> str | DryRunResult:
    """Render the templates and saves them to files.

    :param repo_dir: Project template input directory.
    :param context: Dict for populating the template's variables.
    :param output_dir: Where to output the generated project dir into.
    :param overwrite_if_exists: Overwrite the contents of the output directory
        if it exists.
    :param skip_if_file_exists: Skip the files in the corresponding directories
        if they already exist
    :param accept_hooks: Accept pre and post hooks if set to `True`.
    :param keep_project_on_failure: If `True` keep generated project directory even when
        generation fails
    :param executor: File operation executor to use. If None, a RealExecutor is used.
        If a DryRunExecutor is provided, returns a DryRunResult object instead of
        the project directory path.
    """
    context = context or OrderedDict([])

    if executor is None:
        executor = RealExecutor()

    env = create_env_with_context(context)

    template_dir = find_template(repo_dir, env)
    logger.debug('Generating project from %s...', template_dir)

    unrendered_dir = os.path.split(template_dir)[1]
    try:
        project_dir: Path | str
        project_dir, output_directory_created = render_and_create_dir(
            unrendered_dir,
            context,
            output_dir,
            env,
            overwrite_if_exists,
            executor=executor,
        )
    except UndefinedError as err:
        msg = f"Unable to create project directory '{unrendered_dir}'"
        raise UndefinedVariableInTemplate(msg, err, context) from err

    # Notify executor that we're entering this template
    template_name = os.path.basename(os.path.abspath(repo_dir))
    output_root = os.path.abspath(output_dir)
    executor.enter_template(template_name, str(project_dir), output_root)

    # We want the Jinja path and the OS paths to match. Consequently, we'll:
    #   + CD to the template folder
    #   + Set Jinja's path to '.'
    #
    #  In order to build our files to the correct folder(s), we'll use an
    # absolute path for the target folder (project_dir)

    project_dir = os.path.abspath(project_dir)
    logger.debug('Project directory is %s', project_dir)

    # if we created the output directory, then it's ok to remove it
    # if rendering fails
    delete_project_on_failure = output_directory_created and not keep_project_on_failure

    try:
        if accept_hooks:
            executor.run_hook(
                repo_dir, 'pre_gen_project', project_dir, context, delete_project_on_failure
            )

        with work_in(template_dir):
            env.loader = FileSystemLoader(['.', '../templates'])

            for root, dirs, files in os.walk('.'):
                # We must separate the two types of dirs into different lists.
                # The reason is that we don't want ``os.walk`` to go through the
                # unrendered directories, since they will just be copied.
                copy_dirs = []
                render_dirs = []

                for d in sorted(dirs):
                    d_ = os.path.normpath(os.path.join(root, d))
                    # We check the full path, because that's how it can be
                    # specified in the ``_copy_without_render`` setting, but
                    # we store just the dir name
                    if is_copy_only_path(d_, context):
                        logger.debug('Found copy only path %s', d)
                        copy_dirs.append(d)
                    else:
                        render_dirs.append(d)

                for copy_dir in copy_dirs:
                    indir = os.path.normpath(os.path.join(root, copy_dir))
                    outdir = os.path.normpath(os.path.join(project_dir, indir))
                    outdir = env.from_string(outdir).render(**context)
                    logger.debug('Copying dir %s to %s without rendering', indir, outdir)

                    executor.copy_tree(indir, outdir)

                # We mutate ``dirs``, because we only want to go through these dirs
                # recursively
                dirs[:] = render_dirs
                for d in dirs:
                    unrendered_dir = os.path.join(project_dir, root, d)
                    try:
                        render_and_create_dir(
                            unrendered_dir,
                            context,
                            output_dir,
                            env,
                            overwrite_if_exists,
                            executor=executor,
                        )
                    except UndefinedError as err:
                        if delete_project_on_failure:
                            executor.remove_tree(project_dir)
                        _dir = os.path.relpath(unrendered_dir, output_dir)
                        msg = f"Unable to create directory '{_dir}'"
                        raise UndefinedVariableInTemplate(msg, err, context) from err

                for f in sorted(files):
                    infile = os.path.normpath(os.path.join(root, f))
                    if is_copy_only_path(infile, context):
                        outfile_tmpl = env.from_string(infile)
                        outfile_rendered = outfile_tmpl.render(**context)
                        outfile = os.path.join(project_dir, outfile_rendered)
                        logger.debug(
                            'Copying file %s to %s without rendering', infile, outfile
                        )
                        if executor.should_skip_existing_file(outfile, skip_if_file_exists):
                            continue
                        executor.copy_file(infile, outfile)
                        continue
                    try:
                        generate_file(
                            project_dir,
                            infile,
                            context,
                            env,
                            skip_if_file_exists,
                            executor=executor,
                        )
                    except UndefinedError as err:
                        if delete_project_on_failure:
                            executor.remove_tree(project_dir)
                        msg = f"Unable to create file '{infile}'"
                        raise UndefinedVariableInTemplate(msg, err, context) from err

        if accept_hooks:
            executor.run_hook(
                repo_dir,
                'post_gen_project',
                project_dir,
                context,
                delete_project_on_failure,
            )

        # Return appropriate result based on executor type
        if isinstance(executor, DryRunExecutor):
            return executor.result
        return project_dir
    finally:
        executor.exit_template()
