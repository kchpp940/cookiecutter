"""Functions for discovering and executing various cookiecutter hooks."""

from __future__ import annotations

import errno
import logging
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from jinja2.exceptions import UndefinedError

from cookiecutter import utils
from cookiecutter.exceptions import FailedHookException
from cookiecutter.utils import (
    create_env_with_context,
    create_tmp_repo_dir,
    rmtree,
    work_in,
)

logger = logging.getLogger(__name__)

_HOOKS = [
    'pre_prompt',
    'pre_gen_project',
    'post_gen_project',
]
EXIT_SUCCESS = 0


class HookStatus(str, Enum):
    """Hook execution status enumeration."""

    SKIPPED = 'skipped'
    EXECUTED = 'executed'
    FAILED = 'failed'


class CleanupStatus(str, Enum):
    """Cleanup status after hook execution."""

    NOT_REQUIRED = 'not_required'
    SKIPPED = 'skipped'
    PERFORMED = 'performed'


class HookFailurePolicy(str, Enum):
    """Policy for handling hook failures.

    Determines what action to take when a hook fails.
    """

    RAISE = 'raise'
    DELETE_PROJECT = 'delete_project'
    KEEP_PROJECT = 'keep_project'


class HookStage(str, Enum):
    """Hook execution stage identifier.

    Pure enumeration, no configuration logic. Configuration is stored
    in HookStageConfig and looked up via HOOK_STAGE_REGISTRY.
    """

    PRE_PROMPT = 'pre_prompt'
    PRE_GEN_PROJECT = 'pre_gen_project'
    POST_GEN_PROJECT = 'post_gen_project'


@dataclass
class HookStageConfig:
    """Configuration for a hook execution stage.

    Defines how a hook type should be executed, separate from the
    stage identifier itself.
    """

    hook_name: str
    render_context: bool
    use_tmp_repo: bool
    requires_project_dir: bool


HOOK_STAGE_REGISTRY: dict[HookStage, HookStageConfig] = {
    HookStage.PRE_PROMPT: HookStageConfig(
        hook_name='pre_prompt',
        render_context=False,
        use_tmp_repo=True,
        requires_project_dir=False,
    ),
    HookStage.PRE_GEN_PROJECT: HookStageConfig(
        hook_name='pre_gen_project',
        render_context=True,
        use_tmp_repo=False,
        requires_project_dir=True,
    ),
    HookStage.POST_GEN_PROJECT: HookStageConfig(
        hook_name='post_gen_project',
        render_context=True,
        use_tmp_repo=False,
        requires_project_dir=True,
    ),
}


def get_stage_config(stage: HookStage) -> HookStageConfig:
    """Get the configuration for a hook stage.

    :param stage: The hook stage to look up.
    :return: The configuration for the stage.
    :raises ValueError: If the stage is not registered.
    """
    config = HOOK_STAGE_REGISTRY.get(stage)
    if config is None:
        msg = f"No configuration registered for stage: {stage}"
        raise ValueError(msg)
    return config


@dataclass
class HookExecutionResult:
    """Result of a hook execution.

    Encapsulates the full state of a hook run including status,
    paths involved, and any errors that occurred.
    """

    hook_name: str
    status: HookStatus
    stage: HookStage | None = None
    script_path: str | None = None
    rendered_path: str | None = None
    error: Exception | None = None
    error_message: str | None = None
    working_dir: Path | str | None = None
    repo_dir: Path | str | None = None

    @property
    def succeeded(self) -> bool:
        """Return True if the hook was executed successfully or skipped."""
        return self.status in (HookStatus.SKIPPED, HookStatus.EXECUTED)

    @property
    def failed(self) -> bool:
        """Return True if the hook execution failed."""
        return self.status == HookStatus.FAILED

    def to_summary(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of the result.

        Useful for logging, debugging, and storing in context.
        """
        return {
            'hook_name': self.hook_name,
            'stage': self.stage.value if self.stage else None,
            'status': self.status.value,
            'script_path': self.script_path,
            'rendered_path': self.rendered_path,
            'working_dir': str(self.working_dir) if self.working_dir else None,
            'repo_dir': str(self.repo_dir) if self.repo_dir else None,
            'error_message': self.error_message,
        }


@dataclass
class HookExecutionSummary:
    """Summary of all hook executions in a generation run.

    Tracks skipped, executed, and failed hooks for logging and
    post-generation analysis.
    """

    results: list[HookExecutionResult] = field(default_factory=list)

    def add(self, result: HookExecutionResult) -> None:
        """Add a hook execution result to the summary."""
        self.results.append(result)
        self._log_result(result)

    def _log_result(self, result: HookExecutionResult) -> None:
        """Log a hook execution result at the appropriate level."""
        if result.status == HookStatus.SKIPPED:
            logger.info('Hook %s: skipped (no scripts found)', result.hook_name)
        elif result.status == HookStatus.EXECUTED:
            logger.info(
                'Hook %s: executed successfully (script: %s)',
                result.hook_name,
                result.script_path,
            )
        elif result.status == HookStatus.FAILED:
            logger.error(
                'Hook %s: failed with error: %s',
                result.hook_name,
                result.error_message,
            )

    @property
    def skipped(self) -> list[HookExecutionResult]:
        """Return all skipped hook results."""
        return [r for r in self.results if r.status == HookStatus.SKIPPED]

    @property
    def executed(self) -> list[HookExecutionResult]:
        """Return all successfully executed hook results."""
        return [r for r in self.results if r.status == HookStatus.EXECUTED]

    @property
    def failed(self) -> list[HookExecutionResult]:
        """Return all failed hook results."""
        return [r for r in self.results if r.status == HookStatus.FAILED]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of all results."""
        return {
            'total': len(self.results),
            'skipped': len(self.skipped),
            'executed': len(self.executed),
            'failed': len(self.failed),
            'results': [r.to_summary() for r in self.results],
        }


def valid_hook(hook_file: str, hook_name: str) -> bool:
    """Determine if a hook file is valid.

    :param hook_file: The hook file to consider for validity
    :param hook_name: The hook to find
    :return: The hook file validity
    """
    filename = os.path.basename(hook_file)
    basename = os.path.splitext(filename)[0]
    matching_hook = basename == hook_name
    supported_hook = basename in _HOOKS
    backup_file = filename.endswith('~')

    return matching_hook and supported_hook and not backup_file


def find_hook(hook_name: str, hooks_dir: str = 'hooks') -> list[str] | None:
    """Return a list of all hook scripts matching the given hook name.

    Must be called with the project template as the current working directory.

    :param hook_name: The hook to find
    :param hooks_dir: The hook directory in the template
    :return: List of absolute paths to the hook scripts or None
    """
    logger.debug('hooks_dir is %s', os.path.abspath(hooks_dir))

    if not os.path.isdir(hooks_dir):
        logger.debug('No hooks/dir in template_dir')
        return None

    scripts = [
        os.path.abspath(os.path.join(hooks_dir, hook_file))
        for hook_file in os.listdir(hooks_dir)
        if valid_hook(hook_file, hook_name)
    ]

    if len(scripts) == 0:
        return None
    return scripts


def run_script(script_path: str, cwd: Path | str = '.') -> None:
    """Execute a script from a working directory.

    :param script_path: Absolute path to the script to run.
    :param cwd: The directory to run the script from.
    """
    run_thru_shell = sys.platform.startswith('win')
    if script_path.endswith('.py'):
        script_command = [sys.executable, script_path]
    else:
        script_command = [script_path]

    utils.make_executable(script_path)

    try:
        proc = subprocess.Popen(script_command, shell=run_thru_shell, cwd=cwd)  # nosec
        exit_status = proc.wait()
        if exit_status != EXIT_SUCCESS:
            msg = f'Hook script failed (exit status: {exit_status})'
            raise FailedHookException(msg)
    except OSError as err:
        if err.errno == errno.ENOEXEC:
            msg = 'Hook script failed, might be an empty file or missing a shebang'
            raise FailedHookException(msg) from err
        msg = f'Hook script failed (error: {err})'
        raise FailedHookException(msg) from err


def render_script(script_path: Path | str, context: dict[str, Any]) -> str:
    """Render a script with Jinja and write to a temporary file.

    :param script_path: Absolute path to the script to render.
    :param context: Cookiecutter project template context.
    :return: Path to the rendered temporary script.
    """
    _, extension = os.path.splitext(script_path)
    contents = Path(script_path).read_text(encoding='utf-8')

    with tempfile.NamedTemporaryFile(delete=False, mode='wb', suffix=extension) as temp:
        env = create_env_with_context(context)
        template = env.from_string(contents)
        output = template.render(**context)
        temp.write(output.encode('utf-8'))

    return temp.name


def run_script_with_context(
    script_path: Path | str, cwd: Path | str, context: dict[str, Any]
) -> str:
    """Execute a script after rendering it with Jinja.

    :param script_path: Absolute path to the script to run.
    :param cwd: The directory to run the script from.
    :param context: Cookiecutter project template context.
    :return: Path to the rendered temporary script.
    """
    rendered_script = render_script(script_path, context)
    run_script(rendered_script, cwd)
    return rendered_script


def execute_hook(
    stage: HookStage,
    repo_dir: Path | str,
    project_dir: Path | str | None = None,
    context: dict[str, Any] | None = None,
) -> HookExecutionResult:
    """Execute a hook for the given stage.

    This is the unified entry point for all hook types. Behavior is
    determined by the stage configuration from HOOK_STAGE_REGISTRY.

    This function only reports the execution result. It does NOT:
    - Clean up project directories
    - Raise exceptions
    - Make flow control decisions

    Use `apply_hook_failure_policy()` to handle failed results according
    to your desired failure handling strategy.

    :param stage: The hook stage to execute.
    :param repo_dir: Project template input directory.
    :param project_dir: The directory to execute the script from. Required for
        PRE_GEN_PROJECT and POST_GEN_PROJECT stages.
    :param context: Cookiecutter project context. Required for stages with
        render_context enabled.
    :return: HookExecutionResult with detailed execution status.
    """
    config = get_stage_config(stage)
    hook_name = config.hook_name

    if config.requires_project_dir and project_dir is None:
        msg = f'project_dir is required for {hook_name} hook'
        raise ValueError(msg)

    with work_in(repo_dir):
        scripts = find_hook(hook_name)
        if not scripts:
            logger.debug('No %s hook found', hook_name)
            return HookExecutionResult(
                hook_name=hook_name,
                stage=stage,
                status=HookStatus.SKIPPED,
                repo_dir=repo_dir,
            )

    working_repo_dir = repo_dir
    if config.use_tmp_repo:
        working_repo_dir = create_tmp_repo_dir(repo_dir)

    logger.debug('Running hook %s', hook_name)

    execution_dir = project_dir if project_dir is not None else working_repo_dir
    render_context = config.render_context and context is not None

    with work_in(working_repo_dir):
        scripts = find_hook(hook_name) or []

        for script in scripts:
            rendered_path: str | None = None
            try:
                if render_context and context is not None:
                    rendered_path = run_script_with_context(script, execution_dir, context)
                else:
                    run_script(script, execution_dir)
            except (FailedHookException, UndefinedError) as exc:
                logger.debug(
                    'Hook %s failed with error: %s',
                    hook_name,
                    exc,
                )
                return HookExecutionResult(
                    hook_name=hook_name,
                    stage=stage,
                    status=HookStatus.FAILED,
                    script_path=script,
                    rendered_path=rendered_path,
                    error=exc,
                    error_message=str(exc),
                    working_dir=execution_dir,
                    repo_dir=working_repo_dir,
                )

    return HookExecutionResult(
        hook_name=hook_name,
        stage=stage,
        status=HookStatus.EXECUTED,
        script_path=scripts[-1] if scripts else None,
        working_dir=execution_dir,
        repo_dir=working_repo_dir,
    )


def apply_hook_failure_policy(
    result: HookExecutionResult,
    policy: HookFailurePolicy,
    project_dir: Path | str | None = None,
) -> CleanupStatus:
    """Apply a failure policy to a hook execution result.

    This function implements the flow control decisions based on
    the hook result and the specified policy.

    :param result: The hook execution result to process.
    :param policy: The failure policy to apply.
    :param project_dir: The project directory to potentially clean up.
    :return: The cleanup status after applying the policy.
    """
    if result.succeeded:
        return CleanupStatus.NOT_REQUIRED

    assert result.error is not None

    cleanup_status = CleanupStatus.NOT_REQUIRED

    if policy == HookFailurePolicy.DELETE_PROJECT and project_dir is not None:
        rmtree(project_dir)
        cleanup_status = CleanupStatus.PERFORMED
    elif policy == HookFailurePolicy.KEEP_PROJECT:
        cleanup_status = CleanupStatus.SKIPPED

    logger.exception(
        "Stopping generation because %s hook "
        "script didn't exit successfully",
        result.hook_name,
    )

    raise result.error


def run_hook(hook_name: str, project_dir: Path | str, context: dict[str, Any]) -> None:
    """
    Try to find and execute a hook from the specified project directory.

    .. deprecated::
        Use `execute_hook` and `apply_hook_failure_policy` instead.

    :param hook_name: The hook to execute.
    :param project_dir: The directory to execute the script from.
    :param context: Cookiecutter project context.
    """
    stage_map = {
        'pre_prompt': HookStage.PRE_PROMPT,
        'pre_gen_project': HookStage.PRE_GEN_PROJECT,
        'post_gen_project': HookStage.POST_GEN_PROJECT,
    }
    stage = stage_map.get(hook_name)
    if stage is None:
        msg = f"Unknown hook name: {hook_name}"
        raise ValueError(msg)

    result = execute_hook(
        stage=stage,
        repo_dir='.',
        project_dir=project_dir,
        context=context,
    )
    apply_hook_failure_policy(
        result=result,
        policy=HookFailurePolicy.RAISE,
        project_dir=None,
    )


def run_hook_from_repo_dir(
    repo_dir: Path | str,
    hook_name: str,
    project_dir: Path | str,
    context: dict[str, Any],
    delete_project_on_failure: bool,
) -> None:
    """Run hook from repo directory, clean project directory if hook fails.

    .. deprecated::
        Use `execute_hook` and `apply_hook_failure_policy` instead.

    :param repo_dir: Project template input directory.
    :param hook_name: The hook to execute.
    :param project_dir: The directory to execute the script from.
    :param context: Cookiecutter project context.
    :param delete_project_on_failure: Delete the project directory on hook
        failure?
    """
    stage_map = {
        'pre_prompt': HookStage.PRE_PROMPT,
        'pre_gen_project': HookStage.PRE_GEN_PROJECT,
        'post_gen_project': HookStage.POST_GEN_PROJECT,
    }
    stage = stage_map.get(hook_name)
    if stage is None:
        msg = f"Unknown hook name: {hook_name}"
        raise ValueError(msg)

    result = execute_hook(
        stage=stage,
        repo_dir=repo_dir,
        project_dir=project_dir,
        context=context,
    )
    policy = (
        HookFailurePolicy.DELETE_PROJECT
        if delete_project_on_failure
        else HookFailurePolicy.KEEP_PROJECT
    )
    apply_hook_failure_policy(
        result=result,
        policy=policy,
        project_dir=project_dir,
    )


def run_pre_prompt_hook(repo_dir: Path | str) -> Path | str:
    """Run pre_prompt hook from repo directory.

    .. deprecated::
        Use `execute_hook` with HookStage.PRE_PROMPT instead.

    :param repo_dir: Project template input directory.
    """
    result = execute_hook(
        stage=HookStage.PRE_PROMPT,
        repo_dir=repo_dir,
    )
    if result.failed and result.error is not None:
        msg = 'Pre-Prompt Hook script failed'
        wrapped_exc = FailedHookException(msg)
        wrapped_exc.__cause__ = result.error
        raise wrapped_exc
    return result.repo_dir or repo_dir
