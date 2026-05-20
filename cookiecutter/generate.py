"""Functions for generating a project from a project template."""

from __future__ import annotations

import dataclasses
import enum
import fnmatch
import json
import logging
import os
import shutil
import warnings
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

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
from cookiecutter.hooks import run_hook_from_repo_dir
from cookiecutter.prompt import YesNoPrompt
from cookiecutter.utils import (
    create_env_with_context,
    make_sure_path_exists,
    rmtree,
    work_in,
)


class ActionType(enum.Enum):
    """Enumeration of file generation actions."""

    CREATE_DIR = "create_dir"
    COPY_ONLY_DIR = "copy_only_dir"
    COPY_ONLY_FILE = "copy_only_file"
    COPY_BINARY = "copy_binary"
    RENDER_TEXT = "render_text"
    SKIP = "skip"


@dataclasses.dataclass
class GenerationPlanItem:
    """A single item in the generation plan.

    This is a complete contract: execution phase only needs to follow the plan,
    no additional detection or decision making is required.
    """

    action: ActionType
    source: str
    target: str
    encoding: str | None = None
    newline: str | None = None
    copy_permissions: bool = True
    skip_reason: str | None = None


@dataclasses.dataclass
class GenerationSummary:
    """Summary statistics from a generation plan."""

    total_items: int
    directories_created: int
    directories_copied: int
    files_rendered: int
    files_copied: int
    binaries_copied: int
    files_skipped: int
    skipped_reasons: Counter[str]

    @classmethod
    def from_plan(cls, plan: list[GenerationPlanItem]) -> GenerationSummary:
        """Create a summary from a generation plan without executing it."""
        counter: Counter[ActionType] = Counter(item.action for item in plan)
        skipped_reasons = Counter(
            item.skip_reason for item in plan if item.action == ActionType.SKIP and item.skip_reason
        )
        return cls(
            total_items=len(plan),
            directories_created=counter.get(ActionType.CREATE_DIR, 0),
            directories_copied=counter.get(ActionType.COPY_ONLY_DIR, 0),
            files_rendered=counter.get(ActionType.RENDER_TEXT, 0),
            files_copied=counter.get(ActionType.COPY_ONLY_FILE, 0),
            binaries_copied=counter.get(ActionType.COPY_BINARY, 0),
            files_skipped=counter.get(ActionType.SKIP, 0),
            skipped_reasons=skipped_reasons,
        )

    def format_report(self) -> str:
        """Format a human-readable report."""
        lines = [
            f"Generation Summary:",
            f"  Total items: {self.total_items}",
            f"  Directories created: {self.directories_created}",
            f"  Directories copied (copy-only): {self.directories_copied}",
            f"  Text files rendered: {self.files_rendered}",
            f"  Files copied (copy-only): {self.files_copied}",
            f"  Binary files copied: {self.binaries_copied}",
            f"  Items skipped: {self.files_skipped}",
        ]
        if self.skipped_reasons:
            lines.append("  Skip reasons:")
            for reason, count in self.skipped_reasons.items():
                lines.append(f"    {reason}: {count}")
        return "\n".join(lines)


@runtime_checkable
class GenerationExecutor(Protocol):
    """Protocol for generation executors.

    Implementations can execute generation plans in different ways:
    - RealExecutor writes files to disk
    - PreviewExecutor only records operations without writing
    """

    def create_dir(self, item: GenerationPlanItem) -> None:
        """Create a directory."""
        ...

    def copy_only_dir(self, item: GenerationPlanItem) -> None:
        """Copy a directory without rendering."""
        ...

    def copy_only_file(self, item: GenerationPlanItem) -> None:
        ...

    def copy_binary(self, item: GenerationPlanItem) -> None:
        """Copy a binary file."""
        ...

    def render_text(
        self, item: GenerationPlanItem, context: dict[str, Any], env: Environment
    ) -> None:
        """Render a text file using the given context and environment."""
        ...

    def skip(self, item: GenerationPlanItem) -> None:
        """Handle a skipped item."""
        ...


@dataclasses.dataclass
class ExecutorResult:
    """Result from executing a plan."""

    executed: list[GenerationPlanItem] = dataclasses.field(default_factory=list)
    skipped: list[GenerationPlanItem] = dataclasses.field(default_factory=list)
    errors: list[tuple[GenerationPlanItem, Exception]] = dataclasses.field(
        default_factory=list
    )


@dataclasses.dataclass
class GenerationResult:
    """Unified result from a generation operation.

    Contains both the plan summary and execution result.
    This is the return type for generate_files regardless of executor type.
    """

    project_dir: str
    plan_summary: GenerationSummary
    execution_result: ExecutorResult
    executor_type: str

    def format_report(self) -> str:
        """Format a human-readable report combining summary and execution info."""
        lines = [self.plan_summary.format_report()]
        lines.append("")
        lines.append(f"Execution: {self.executor_type}")
        if self.execution_result.executed:
            lines.append(f"  Items executed: {len(self.execution_result.executed)}")
        if self.execution_result.skipped:
            lines.append(f"  Items skipped: {len(self.execution_result.skipped)}")
        if self.execution_result.errors:
            lines.append(f"  Errors: {len(self.execution_result.errors)}")
        return "\n".join(lines)


logger = logging.getLogger(__name__)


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


def _detect_newline(source_path: str, context: dict[str, Any]) -> str:
    """Detect newline character for a text file.

    Uses configured newline from context if available, otherwise detects from source.

    :param source_path: Path to the source file.
    :param context: Cookiecutter context dictionary.
    :return: Newline character string.
    """
    if context['cookiecutter'].get('_new_lines', False):
        newline = context['cookiecutter']['_new_lines']
        logger.debug('Using configured newline character %s', repr(newline))
        return newline

    with open(source_path, encoding='utf-8') as rd:
        rd.readline()
    newline = rd.newlines[0] if isinstance(rd.newlines, tuple) else rd.newlines
    logger.debug('Using detected newline character %s', repr(newline))
    return newline


class RealExecutor:
    """Executor that actually writes files to disk."""

    def __init__(self) -> None:
        self.result = ExecutorResult()

    def create_dir(self, item: GenerationPlanItem) -> None:
        logger.debug('Creating directory %s', item.target)
        make_sure_path_exists(item.target)
        self.result.executed.append(item)

    def copy_only_dir(self, item: GenerationPlanItem) -> None:
        logger.debug('Copying dir %s to %s without rendering', item.source, item.target)
        if os.path.isdir(item.target):
            shutil.rmtree(item.target)
        shutil.copytree(item.source, item.target)
        self.result.executed.append(item)

    def copy_only_file(self, item: GenerationPlanItem) -> None:
        logger.debug(
            'Copying file %s to %s without rendering', item.source, item.target
        )
        make_sure_path_exists(os.path.dirname(item.target))
        shutil.copyfile(item.source, item.target)
        if item.copy_permissions:
            shutil.copymode(item.source, item.target)
        self.result.executed.append(item)

    def copy_binary(self, item: GenerationPlanItem) -> None:
        logger.debug('Copying binary %s to %s', item.source, item.target)
        make_sure_path_exists(os.path.dirname(item.target))
        shutil.copyfile(item.source, item.target)
        if item.copy_permissions:
            shutil.copymode(item.source, item.target)
        self.result.executed.append(item)

    def render_text(
        self, item: GenerationPlanItem, context: dict[str, Any], env: Environment
    ) -> None:
        logger.debug('Rendering text file %s -> %s', item.source, item.target)
        make_sure_path_exists(os.path.dirname(item.target))

        infile_fwd_slashes = item.source.replace(os.path.sep, '/')
        try:
            tmpl = env.get_template(infile_fwd_slashes)
        except TemplateSyntaxError as exception:
            exception.translated = False
            raise
        rendered_file = tmpl.render(**context)

        logger.debug('Writing rendered file %s with encoding=%s, newline=%r',
                       item.target, item.encoding, item.newline)

        with open(item.target, 'w', encoding=item.encoding, newline=item.newline) as fh:
            fh.write(rendered_file)

        if item.copy_permissions:
            shutil.copymode(item.source, item.target)
        self.result.executed.append(item)

    def skip(self, item: GenerationPlanItem) -> None:
        logger.debug('Skipping %s: %s', item.source, item.skip_reason)
        self.result.skipped.append(item)


class PreviewExecutor:
    """Executor that only records operations without writing to disk."""

    def __init__(self) -> None:
        self.result = ExecutorResult()
        self.operations: list[tuple[str, str, str]] = []

    def create_dir(self, item: GenerationPlanItem) -> None:
        self.operations.append(('CREATE_DIR', item.source, item.target))
        self.result.executed.append(item)
        logger.info('[PREVIEW] Would create directory: %s', item.target)

    def copy_only_dir(self, item: GenerationPlanItem) -> None:
        self.operations.append(('COPY_ONLY_DIR', item.source, item.target))
        self.result.executed.append(item)
        logger.info('[PREVIEW] Would copy directory: %s -> %s', item.source, item.target)

    def copy_only_file(self, item: GenerationPlanItem) -> None:
        self.operations.append(('COPY_ONLY_FILE', item.source, item.target))
        self.result.executed.append(item)
        logger.info('[PREVIEW] Would copy file: %s -> %s', item.source, item.target)

    def copy_binary(self, item: GenerationPlanItem) -> None:
        self.operations.append(('COPY_BINARY', item.source, item.target))
        self.result.executed.append(item)
        logger.info('[PREVIEW] Would copy binary: %s -> %s', item.source, item.target)

    def render_text(
        self, item: GenerationPlanItem, context: dict[str, Any], env: Environment
    ) -> None:
        self.operations.append(('RENDER_TEXT', item.source, item.target))
        self.result.executed.append(item)
        logger.info('[PREVIEW] Would render text: %s -> %s', item.source, item.target)

    def skip(self, item: GenerationPlanItem) -> None:
        self.operations.append(('SKIP', item.source, item.target))
        self.result.skipped.append(item)
        logger.info('[PREVIEW] Would skip: %s (reason: %s)', item.source, item.skip_reason)

    def format_operations(self) -> str:
        """Format all recorded operations as a human-readable string."""
        lines = ['Preview of generation operations:']
        for action, source, target in self.operations:
            if action == 'SKIP':
                lines.append(f'  [SKIP]    {source}')
            elif action == 'CREATE_DIR':
                lines.append(f'  [DIR]     {target}')
            elif action == 'RENDER_TEXT':
                lines.append(f'  [RENDER]  {source} -> {target}')
            else:
                lines.append(f'  [COPY]    {source} -> {target}')
        return '\n'.join(lines)


def build_generation_plan(
    project_dir: str,
    output_dir: str,
    context: dict[str, Any],
    env: Environment,
    skip_if_file_exists: bool = False,
) -> list[GenerationPlanItem]:
    """Build a generation plan by walking the template directory.

    This function traverses the current working directory (which should be the template
    directory) and creates a list of GenerationPlanItem objects describing what
    actions need to be taken. All decisions are made in this phase; the execution
    phase only follows the plan.

    Precondition: Current working directory must be the template directory.

    :param project_dir: Absolute path to the output project directory.
    :param output_dir: Absolute path to the output directory (parent of project_dir).
    :param context: Cookiecutter context dictionary.
    :param env: Jinja2 environment for rendering paths.
    :param skip_if_file_exists: If True, mark existing files to be skipped.
    :return: List of GenerationPlanItem objects in execution order.
    """
    plan: list[GenerationPlanItem] = []

    for root, dirs, files in os.walk('.'):
        copy_dirs = []
        render_dirs = []

        for d in sorted(dirs):
            d_ = os.path.normpath(os.path.join(root, d))
            if is_copy_only_path(d_, context):
                logger.debug('Found copy only path %s', d)
                copy_dirs.append(d)
            else:
                render_dirs.append(d)

        for copy_dir in copy_dirs:
            indir = os.path.normpath(os.path.join(root, copy_dir))
            outdir = os.path.normpath(os.path.join(project_dir, indir))
            outdir = env.from_string(outdir).render(**context)
            plan.append(
                GenerationPlanItem(
                    action=ActionType.COPY_ONLY_DIR,
                    source=indir,
                    target=outdir,
                )
            )

        dirs[:] = render_dirs
        for d in dirs:
            unrendered_dir_path = os.path.join(root, d)
            unrendered_dir_full = os.path.join(project_dir, unrendered_dir_path)
            name_tmpl = env.from_string(unrendered_dir_full)
            try:
                rendered_dirname = name_tmpl.render(**context)
            except UndefinedError as err:
                rel_dir = os.path.relpath(unrendered_dir_full, output_dir)
                raise UndefinedError(
                    f"Unable to create directory '{rel_dir}'"
                ) from err
            plan.append(
                GenerationPlanItem(
                    action=ActionType.CREATE_DIR,
                    source=os.path.normpath(unrendered_dir_path),
                    target=rendered_dirname,
                )
            )

        for f in sorted(files):
            infile = os.path.normpath(os.path.join(root, f))
            outfile_tmpl = env.from_string(infile)
            try:
                outfile_rendered = outfile_tmpl.render(**context)
            except UndefinedError as err:
                file_display = infile[2:] if infile.startswith('./') else infile
                raise UndefinedError(
                    f"Unable to create file '{file_display}'"
                ) from err
            outfile = os.path.join(project_dir, outfile_rendered)

            if is_copy_only_path(infile, context):
                plan.append(
                    GenerationPlanItem(
                        action=ActionType.COPY_ONLY_FILE,
                        source=infile,
                        target=outfile,
                    )
                )
                continue

            file_name_is_empty = os.path.isdir(outfile)
            if file_name_is_empty:
                plan.append(
                    GenerationPlanItem(
                        action=ActionType.SKIP,
                        source=infile,
                        target=outfile,
                        skip_reason='empty_filename',
                    )
                )
                continue

            if skip_if_file_exists and os.path.exists(outfile):
                plan.append(
                    GenerationPlanItem(
                        action=ActionType.SKIP,
                        source=infile,
                        target=outfile,
                        skip_reason='file_exists',
                    )
                )
                continue

            if is_binary(infile):
                plan.append(
                    GenerationPlanItem(
                        action=ActionType.COPY_BINARY,
                        source=infile,
                        target=outfile,
                    )
                )
            else:
                newline = _detect_newline(infile, context)
                plan.append(
                    GenerationPlanItem(
                        action=ActionType.RENDER_TEXT,
                        source=infile,
                        target=outfile,
                        encoding='utf-8',
                        newline=newline,
                    )
                )

    return plan


def execute_generation_plan(
    plan: list[GenerationPlanItem],
    context: dict[str, Any],
    env: Environment,
    executor: GenerationExecutor,
    delete_project_on_failure: bool,
    project_dir: str,
) -> None:
    """Execute a generation plan using the given executor.

    Execution phase strictly follows the plan - no detection or decision making.
    The executor determines what actually happens (write to disk, preview, etc.).

    :param plan: List of GenerationPlanItem objects to execute.
    :param context: Cookiecutter context dictionary.
    :param env: Jinja2 environment for rendering.
    :param executor: The executor to use for executing plan items.
    :param delete_project_on_failure: If True, delete project dir on failure.
    :param project_dir: Path to the project directory for cleanup on failure.
    """
    for item in plan:
        try:
            _dispatch_to_executor(item, context, env, executor)
        except UndefinedError as err:
            if delete_project_on_failure:
                rmtree(project_dir)
            if item.action in (ActionType.CREATE_DIR,):
                _dir = os.path.relpath(item.target, os.path.dirname(project_dir))
                msg = f"Unable to create directory '{_dir}'"
            else:
                msg = f"Unable to create file '{item.source}'"
            raise UndefinedVariableInTemplate(msg, err, context) from err


def _dispatch_to_executor(
    item: GenerationPlanItem,
    context: dict[str, Any],
    env: Environment,
    executor: GenerationExecutor,
) -> None:
    """Dispatch a plan item to the appropriate executor method."""
    if item.action == ActionType.SKIP:
        executor.skip(item)
    elif item.action == ActionType.CREATE_DIR:
        executor.create_dir(item)
    elif item.action == ActionType.COPY_ONLY_DIR:
        executor.copy_only_dir(item)
    elif item.action == ActionType.COPY_ONLY_FILE:
        executor.copy_only_file(item)
    elif item.action == ActionType.COPY_BINARY:
        executor.copy_binary(item)
    elif item.action == ActionType.RENDER_TEXT:
        executor.render_text(item, context, env)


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
    """
    logger.debug('Processing file %s', infile)

    # Render the path to the output file (not including the root project dir)
    outfile_tmpl = env.from_string(infile)

    outfile = os.path.join(project_dir, outfile_tmpl.render(**context))
    file_name_is_empty = os.path.isdir(outfile)
    if file_name_is_empty:
        logger.debug('The resulting file name is empty: %s', outfile)
        return

    if skip_if_file_exists and os.path.exists(outfile):
        logger.debug('The resulting file already exists: %s', outfile)
        return

    logger.debug('Created file at %s', outfile)

    # Just copy over binary files. Don't render.
    logger.debug("Check %s to see if it's a binary", infile)
    if is_binary(infile):
        logger.debug('Copying binary %s to %s without rendering', infile, outfile)
        shutil.copyfile(infile, outfile)
        shutil.copymode(infile, outfile)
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

    with open(outfile, 'w', encoding='utf-8', newline=newline) as fh:
        fh.write(rendered_file)

    # Apply file permissions to output file
    shutil.copymode(infile, outfile)


def render_and_create_dir(
    dirname: str,
    context: dict[str, Any],
    output_dir: Path | str,
    environment: Environment,
    overwrite_if_exists: bool = False,
) -> tuple[Path, bool]:
    """Render name of a directory, create the directory, return its path."""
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
        if overwrite_if_exists:
            logger.debug(
                'Output directory %s already exists, overwriting it', dir_to_create
            )
        else:
            msg = f'Error: "{dir_to_create}" directory already exists'
            raise OutputDirExistsException(msg)
    else:
        make_sure_path_exists(dir_to_create)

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
    executor: GenerationExecutor | None = None,
    return_result: bool = False,
) -> str | GenerationResult:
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
    :param executor: Executor to use for executing the plan. If None, uses RealExecutor.
        Use PreviewExecutor for dry-run mode.
    :param return_result: If True, return GenerationResult. If False (default),
        return project_dir string for backward compatibility.
    :return: project_dir string (default) or GenerationResult if return_result=True.
    """
    context = context or OrderedDict([])

    env = create_env_with_context(context)

    template_dir = find_template(repo_dir, env)
    logger.debug('Generating project from %s...', template_dir)

    unrendered_dir = os.path.split(template_dir)[1]
    try:
        project_dir: Path | str
        project_dir, output_directory_created = render_and_create_dir(
            unrendered_dir, context, output_dir, env, overwrite_if_exists
        )
    except UndefinedError as err:
        msg = f"Unable to create project directory '{unrendered_dir}'"
        raise UndefinedVariableInTemplate(msg, err, context) from err

    project_dir = os.path.abspath(project_dir)
    logger.debug('Project directory is %s', project_dir)

    delete_project_on_failure = output_directory_created and not keep_project_on_failure

    if accept_hooks:
        run_hook_from_repo_dir(
            repo_dir, 'pre_gen_project', project_dir, context, delete_project_on_failure
        )

    if executor is None:
        executor = RealExecutor()
    executor_type = type(executor).__name__

    with work_in(template_dir):
        env.loader = FileSystemLoader(['.', '../templates'])

        try:
            plan = build_generation_plan(
                project_dir=project_dir,
                output_dir=output_dir,
                context=context,
                env=env,
                skip_if_file_exists=skip_if_file_exists,
            )
        except UndefinedError as err:
            if delete_project_on_failure:
                rmtree(project_dir)
            msg = str(err)
            raise UndefinedVariableInTemplate(msg, err.__cause__ or err, context) from err

        plan_summary = GenerationSummary.from_plan(plan)

        execute_generation_plan(
            plan=plan,
            context=context,
            env=env,
            executor=executor,
            delete_project_on_failure=delete_project_on_failure,
            project_dir=project_dir,
        )

    if accept_hooks:
        run_hook_from_repo_dir(
            repo_dir,
            'post_gen_project',
            project_dir,
            context,
            delete_project_on_failure,
        )

    execution_result = getattr(executor, 'result', ExecutorResult())
    result = GenerationResult(
        project_dir=project_dir,
        plan_summary=plan_summary,
        execution_result=execution_result,
        executor_type=executor_type,
    )

    if return_result or isinstance(executor, PreviewExecutor):
        return result
    return project_dir
