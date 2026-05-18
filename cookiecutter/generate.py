"""Functions for generating a project from a project template."""

from __future__ import annotations

import fnmatch
import json
import logging
import os
import shutil
import warnings
from collections import OrderedDict
from dataclasses import dataclass
from enum import Enum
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
from cookiecutter.hooks import run_hook_from_repo_dir
from cookiecutter.prompt import YesNoPrompt
from cookiecutter.utils import (
    create_env_with_context,
    make_sure_path_exists,
    rmtree,
    work_in,
)

logger = logging.getLogger(__name__)


class SourceKind(str, Enum):
    BINARY = "binary"
    COPY_ONLY = "copy_only"
    TEXT_TEMPLATE = "text_template"


class NewlinePolicy(str, Enum):
    PRESERVE = "preserve"
    FORCE = "force"


class FileEncoding(str, Enum):
    UTF8 = "utf-8"
    UTF8_SIG = "utf-8-sig"


class BomPolicy(str, Enum):
    PRESERVE = "preserve"
    REMOVE = "remove"


@dataclass(frozen=True)
class FileGenerationPlan:
    infile: str
    outfile: str
    source_kind: SourceKind
    newline_policy: NewlinePolicy
    newline: str
    encoding: FileEncoding
    bom_policy: BomPolicy
    template_name: str

    @property
    def should_skip(self) -> bool:
        return False

    @property
    def should_copy(self) -> bool:
        return self.source_kind in (SourceKind.BINARY, SourceKind.COPY_ONLY)

    @property
    def should_render(self) -> bool:
        return self.source_kind == SourceKind.TEXT_TEMPLATE


@dataclass(frozen=True)
class SkipFilePlan:
    infile: str
    outfile: str

    @property
    def should_skip(self) -> bool:
        return True


GenerationPlan = FileGenerationPlan | SkipFilePlan | None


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


def _render_outfile_path(
    project_dir: str,
    infile: str,
    context: dict[str, Any],
    env: Environment,
) -> str | None:
    """Render the output file path and return it.

    Returns None if the rendered path is a directory (empty filename case).
    """
    outfile_tmpl = env.from_string(infile)
    outfile = os.path.join(project_dir, outfile_tmpl.render(**context))
    if os.path.isdir(outfile):
        logger.debug('The resulting file name is empty: %s', outfile)
        return None
    return outfile


UTF8_BOM = '\ufeff'


def _read_text_file(infile: str) -> tuple[str, bool]:
    """Read a text file, detecting UTF-8 BOM if present.

    Returns (content_without_bom, has_bom).
    """
    with open(infile, encoding='utf-8') as rd:
        content = rd.read()

    has_bom = content.startswith(UTF8_BOM)
    if has_bom:
        content = content[len(UTF8_BOM):]

    return content, has_bom


def _detect_newline(infile: str) -> str:
    """Detect newline character from a file.

    Reads just enough to detect newlines, returns '\n' for empty files.
    """
    with open(infile, encoding='utf-8') as rd:
        rd.readline()

    if rd.newlines is None:
        newline = '\n'
    elif isinstance(rd.newlines, tuple):
        newline = rd.newlines[0]
    else:
        newline = rd.newlines

    logger.debug('Using detected newline character %s', repr(newline))
    return newline


def _determine_newline_policy(
    infile: str,
    context: dict[str, Any],
) -> tuple[NewlinePolicy, str]:
    """Determine newline policy and value from context or file.

    Returns (policy, newline).
    """
    if 'cookiecutter' in context and context['cookiecutter'].get('_new_lines', False):
        newline = context['cookiecutter']['_new_lines']
        logger.debug('Using configured newline character %s', repr(newline))
        return NewlinePolicy.FORCE, newline

    newline = _detect_newline(infile)
    return NewlinePolicy.PRESERVE, newline


def _build_generation_plan(
    project_dir: str,
    infile: str,
    context: dict[str, Any],
    env: Environment,
    skip_if_file_exists: bool,
    is_copy_only: bool,
) -> GenerationPlan:
    """Build a GenerationPlan with ALL decisions made.

    Returns:
        - None if the file should not be processed (empty filename)
        - SkipFilePlan if the file should be skipped
        - FileGenerationPlan with all fields populated for execution
    """
    outfile = _render_outfile_path(project_dir, infile, context, env)
    if outfile is None:
        return None

    if skip_if_file_exists and os.path.isfile(outfile):
        logger.debug('The resulting file already exists: %s', outfile)
        return SkipFilePlan(infile=infile, outfile=outfile)

    if is_copy_only:
        return FileGenerationPlan(
            infile=infile,
            outfile=outfile,
            source_kind=SourceKind.COPY_ONLY,
            newline_policy=NewlinePolicy.PRESERVE,
            newline='\n',
            encoding=FileEncoding.UTF8,
            bom_policy=BomPolicy.PRESERVE,
            template_name=infile.replace(os.path.sep, '/'),
        )

    if is_binary(infile):
        return FileGenerationPlan(
            infile=infile,
            outfile=outfile,
            source_kind=SourceKind.BINARY,
            newline_policy=NewlinePolicy.PRESERVE,
            newline='\n',
            encoding=FileEncoding.UTF8,
            bom_policy=BomPolicy.PRESERVE,
            template_name=infile.replace(os.path.sep, '/'),
        )

    _, has_bom = _read_text_file(infile)
    newline_policy, newline = _determine_newline_policy(infile, context)
    bom_policy = BomPolicy.PRESERVE if has_bom else BomPolicy.REMOVE
    template_name = infile.replace(os.path.sep, '/')

    return FileGenerationPlan(
        infile=infile,
        outfile=outfile,
        source_kind=SourceKind.TEXT_TEMPLATE,
        newline_policy=newline_policy,
        newline=newline,
        encoding=FileEncoding.UTF8,
        bom_policy=bom_policy,
        template_name=template_name,
    )


def _render_text_file(
    plan: FileGenerationPlan,
    context: dict[str, Any],
    env: Environment,
) -> str:
    """Render a text file template using only plan fields.

    Reads the file, strips BOM if present, uses template_name for errors.
    """
    template_content, _ = _read_text_file(plan.infile)

    try:
        tmpl = env.from_string(template_content)
        tmpl.name = plan.template_name
    except TemplateSyntaxError as exception:
        exception.translated = False
        exception.filename = plan.template_name
        raise

    return tmpl.render(**context)


def _execute_generation_plan(
    plan: GenerationPlan,
    context: dict[str, Any],
    env: Environment,
) -> None:
    """Execute a GenerationPlan. Only consumes the plan, makes NO decisions.

    All decisions (skip, copy, render, encoding, newlines, BOM) are in the plan.
    """
    if plan is None:
        return

    if plan.should_skip:
        return

    logger.debug('Created file at %s', plan.outfile)

    if plan.should_copy:
        logger.debug('Copying %s to %s without rendering', plan.infile, plan.outfile)
        shutil.copyfile(plan.infile, plan.outfile)
        shutil.copymode(plan.infile, plan.outfile)
        return

    if plan.should_render:
        logger.debug("Rendering text file %s", plan.infile)
        rendered_file = _render_text_file(plan, context, env)

        if plan.bom_policy == BomPolicy.PRESERVE:
            rendered_file = UTF8_BOM + rendered_file

        logger.debug('Writing contents to file %s', plan.outfile)
        with open(plan.outfile, 'w', encoding='utf-8', newline=plan.newline) as fh:
            fh.write(rendered_file)

        shutil.copymode(plan.infile, plan.outfile)


def _process_file(
    project_dir: str,
    infile: str,
    context: dict[str, Any],
    env: Environment,
    skip_if_file_exists: bool,
    is_copy_only: bool,
) -> None:
    """Process a single file with unified flow for both copy-only and rendered files."""
    logger.debug('Processing file %s', infile)

    plan = _build_generation_plan(
        project_dir=project_dir,
        infile=infile,
        context=context,
        env=env,
        skip_if_file_exists=skip_if_file_exists,
        is_copy_only=is_copy_only,
    )
    if plan is None:
        return

    _execute_generation_plan(plan, context, env)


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
    _process_file(
        project_dir=project_dir,
        infile=infile,
        context=context,
        env=env,
        skip_if_file_exists=skip_if_file_exists,
        is_copy_only=False,
    )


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
) -> str:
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

    if accept_hooks:
        run_hook_from_repo_dir(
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

                # The outdir is not the root dir, it is the dir which marked as copy
                # only in the config file. If the program hits this line, which means
                # the overwrite_if_exists = True, and root dir exists
                if os.path.isdir(outdir):
                    shutil.rmtree(outdir)
                shutil.copytree(indir, outdir)

            # We mutate ``dirs``, because we only want to go through these dirs
            # recursively
            dirs[:] = render_dirs
            for d in dirs:
                unrendered_dir = os.path.join(project_dir, root, d)
                try:
                    render_and_create_dir(
                        unrendered_dir, context, output_dir, env, overwrite_if_exists
                    )
                except UndefinedError as err:
                    if delete_project_on_failure:
                        rmtree(project_dir)
                    _dir = os.path.relpath(unrendered_dir, output_dir)
                    msg = f"Unable to create directory '{_dir}'"
                    raise UndefinedVariableInTemplate(msg, err, context) from err

            for f in sorted(files):
                infile = os.path.normpath(os.path.join(root, f))
                try:
                    _process_file(
                        project_dir,
                        infile,
                        context,
                        env,
                        skip_if_file_exists,
                        is_copy_only=is_copy_only_path(infile, context),
                    )
                except UndefinedError as err:
                    if delete_project_on_failure:
                        rmtree(project_dir)
                    msg = f"Unable to create file '{infile}'"
                    raise UndefinedVariableInTemplate(msg, err, context) from err

    if accept_hooks:
        run_hook_from_repo_dir(
            repo_dir,
            'post_gen_project',
            project_dir,
            context,
            delete_project_on_failure,
        )

    return project_dir
