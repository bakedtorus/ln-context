"""global_steps — the ln-context service's part of the global layer.

Claude Code·Codex·Antigravity 의 서버 항목과 설정(:func:`_host_wiring`), CC 훅의 ``ln-context-hook`` launcher, 프로필
홈의 자리(:func:`_profile_layer`), 저장소마다의 stage 정의와 색인 꼴(:mod:`~lncontextservice.installer.index_form_step`)이다.
걸음마다 제 실패를 가둔다 — 한 걸음의 예외는 그 걸음의 [failed] 줄이 되고 다음 걸음이 돈다. 전체 설치(:mod:`lninstaller.cli`)가 이 걸음들을 다른
모듈의 걸음 사이 제자리에 놓고, ``python -m lncontextservice.installer`` 는 이 걸음들만 돈다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence, Tuple

from lncontextservice.installer.claude_settings_env import (WHERE as CLAUDE_SETTINGS_WHERE, install_claude_settings_env)
from lncontextservice.installer.claude_hook_wiring import (USER_WHERE as CLAUDE_USER_HOOKS_WHERE, install_claude_user_hooks)
from lninstallbase.host_places import default_claude_settings
from lncontextservice.installer.claude_wiring import (
    WHERE as CLAUDE_CONFIG_WHERE,
    default_claude_config,
    install_claude,
)
from lncontextservice.installer import (agy_wiring, codex_hook_wiring, codex_wiring, index_form_step, server_start_check,
                                         search_settings_step, stage_definition_step)
from lncontextservice.installer.codex_wiring import (install_codex)
from lninstallbase.host_places import CODEX_CONFIG_NAME
from lncontextservice.installer.codex_hook_wiring import (install_codex_hooks)
from lninstallbase.host_places import CODEX_HOOKS_NAME
from lncontextservice.installer.codex_host import find_executable
from lninstallbase.host_places import configuration_home
from lninstallbase.install_outcome import InstallOutcome
from lncontextservice.installer.launcher_wiring import (WHERE as LAUNCHER_WHERE, install_launcher)
from lninstallbase.problem_report import Problem
from lninstallbase import progress
from lninstallbase.step_failure import (
    step_failure_why,
)
from lncontextservice.installer.wiring_intent import (WiringIntent)
from lncontextservice.access.profile_home import ProfileHome
from lncontextservice.installer.project_registry_step import prune_registry
from lncontextservice.access.profile_selector import select_profile_home
from lnprofilehome.profile_place import role_marker_fault, write_role_marker
from lncontextservice import designer_asking_policy
from lnsettings.layered_policy import LAYER_GLOBAL, read_layer
from lncontextservice.hooks.reminder_policy import POLICY_KEYS, ReminderPolicy, global_policy_path
from lncontextservice.surface.server_environment import process_environment
from lninstallbase.installer_run import (
    GLOBAL_LAYER,
    GlobalRun,
    GlobalStep,
    LinesOutcome,
    SeamDeclaration,
    contained,
    raised_outcome,
    reported,
)

logger = logging.getLogger(__name__)

# 프로필 층의 이름 — 그 층이 예외를 내면 [failed] 줄이 이 이름으로 선다.
PROFILE_WHERE = "profile home"
# 저장소가 사라진 등록부 줄을 걷는 걸음 — 걷은 것이 있을 때만 줄이 선다.
REGISTRY_WHERE = "project registry"


def _codex_outcomes(
    home: Path, environ: Mapping[str, str], executable: Optional[str],
    intent: WiringIntent, stamp: str, *, rewire: bool = False,
) -> Tuple[InstallOutcome, InstallOutcome]:
    """Codex 전역 설정과 훅 — (설정 결과, 훅 결과). 입력이 틀렸으면 둘 다 실패다."""
    try:
        codex_home = configuration_home(home, environ)
        codex_executable = find_executable(executable)
    except ValueError as refused:
        why = f"{refused} — nothing was written to the Codex configuration"
        cause = str(refused)
        action = ("fix CODEX_HOME or the --codex-executable path the cause names (an absolute directory, the native "
                  "codex executable), then run the global installer again")
        return (
            reported(InstallOutcome.failure(codex_wiring.WHERE, why, cause=cause, action=action)),
            reported(InstallOutcome.failure(codex_hook_wiring.WHERE, why, cause=cause, action=action)),
        )
    codex_config = codex_home / CODEX_CONFIG_NAME
    # 전문 공급을 MCP에서 빼기 전에 훅 배선이 서 있어야 한다.
    hook_outcome = contained(codex_hook_wiring.WHERE, lambda: install_codex_hooks(
        codex_home / CODEX_HOOKS_NAME, codex_config, intent, stamp, codex_executable,
    ))
    if hook_outcome.loud():
        config_outcome = reported(InstallOutcome.failure(
            codex_wiring.WHERE, "manual transport unchanged: resolve the hook wiring first",
            cause=f"the {codex_hook_wiring.WHERE} line failed or differs, and the MCP entry stops carrying the "
                  "manual only once the hooks stand",
            action=f"act on the {codex_hook_wiring.WHERE} line first; this entry follows on the next run",
        ))
    elif rewire:
        config_outcome = contained(codex_wiring.WHERE,
                                    lambda: install_codex(codex_config, intent, codex_executable, rewire=True))
    else:
        config_outcome = contained(codex_wiring.WHERE, lambda: install_codex(codex_config, intent, codex_executable))
    return config_outcome, hook_outcome


def _project_registry(run: GlobalRun) -> Tuple[InstallOutcome, ...]:
    """등록부에서 저장소가 사라진 줄을 걷는다. 실행 영역을 풀지 못한 실행(등록부 자리가 None)에는 줄이 없다."""
    directory = run.registry_directory
    if directory is None:
        return ()
    progress.step_began(REGISTRY_WHERE)
    try:
        result = prune_registry(directory)
    except Exception as raised:
        logger.error("%s layer failed — layer=%s kind=%s why=%s", GLOBAL_LAYER, REGISTRY_WHERE,
                     type(raised).__name__, step_failure_why(raised), exc_info=True)
        return (reported(raised_outcome(REGISTRY_WHERE, raised)),)
    if result is None:
        progress.step_ended(())
        return ()
    if result.failed:
        return (reported(InstallOutcome.failure(REGISTRY_WHERE, result.detail, cause=result.cause,
                                                action=result.action)),)
    return (reported(InstallOutcome.wrote(REGISTRY_WHERE, result.detail)),)


def _global_policy_line(
    label: str, path: Path, keys: Sequence[str], checked: Callable[..., object], readers: str,
) -> Tuple[Tuple[str, ...], Tuple[Problem, ...]]:
    """프로필 홈의 전역 정책 파일 하나 — 자리와 값, 없으면 «none».

    설치기는 이 파일을 만들지 않는다 — 사람이 둔 값을 보여 줄 뿐이다. 읽을 수 없거나
    꼴·값이 틀리면 WARNING 줄로 그 사유를 말한다(*readers* 가 같은 사유로 멈춘다).
    """
    try:
        if not path.exists():
            return (f"  global {label} — {path}: none",), ()
        values = read_layer(LAYER_GLOBAL, path, frozenset(keys))
        checked(**values)
    except ValueError as broken:
        return (), (Problem.warning(
            f"global {label} — {path} is not usable",
            cause=str(broken),
            action=f"ask the person to fix or remove {path} (it is theirs; the installer does not write it) — the "
                   f"{readers} with the same reason until then"),)
    return (f"  global {label} — {path}: {json.dumps(values, sort_keys=True)}",), ()


def _global_policy_lines(profile_home: ProfileHome) -> Tuple[Tuple[str, ...], Tuple[Problem, ...]]:
    """프로필 홈의 전역 정책 파일들 — 상기 정책, 설계자가 사람에게 올리는 법의 차례다."""
    reminder = _global_policy_line(
        "reminder policy", global_policy_path(profile_home), POLICY_KEYS, ReminderPolicy,
        "hooks and servers that read it stop")
    asking = _global_policy_line(
        "designer asking policy", designer_asking_policy.global_policy_path(profile_home),
        designer_asking_policy.POLICY_KEYS, designer_asking_policy.DesignerAskingPolicy,
        "declaration of a designer's role fails")
    return (*reminder[0], *asking[0]), (*reminder[1], *asking[1])


def _profile_layer(home: Path) -> Tuple[Tuple[str, ...], Tuple[Problem, ...]]:
    """프로필 홈의 자리와 근거, 전역 정책 파일들 — (결과 줄들, 오류·경고들).

    설정이 선 자동 선택 자리에는 역할 표식을 둔다. 빈 자리는 만들지 않는다. 다른 판의 프로필 홈은 읽지도 옮기지도
    않는다.
    """
    selection = select_profile_home(process_environment(), home_directory=home)
    root = selection.home.root()
    lines = ["profile home — " + str(root), *(f"  {line}" for line in selection.diagnostic_lines()[1:])]
    policy_lines, problems = _global_policy_lines(selection.home)
    if not selection.explicit and root.is_dir() and role_marker_fault(root) is not None:
        write_role_marker(root)
    return (*lines, *policy_lines), problems


# ------------------------------------------------------------------ the steps


def _host_wiring(run: GlobalRun) -> Tuple[InstallOutcome, ...]:
    """Claude Code's global config and settings, then Codex's config and hooks.

    Codex 의 두 자리가 먼저 돈다 — 그 걸음의 진행 줄이 Claude Code 의 둘보다 앞에 서고, 결과 구획에서는 Claude Code
    의 둘이 앞에 선다. ``CODEX_HOME`` 이나 ``--codex-executable`` 이 틀렸으면 Codex 의 두 결과만 실패로 말하고 Claude
    Code 쪽은 그대로 세운다 — Codex 설정에는 아무것도 쓰지 않는다.
    """
    intent = WiringIntent(run.locations)
    rewire = run.arguments.rewire
    codex_outcomes = _codex_outcomes(run.home, run.environ, run.arguments.explicit_codex, intent, run.stamp,
                                     rewire=rewire)
    return (
        contained(CLAUDE_CONFIG_WHERE,
                  lambda: install_claude(default_claude_config(run.home), intent, run.stamp, rewire=rewire)),
        # 다음 두 걸음은 같은 ~/.claude/settings.json 을 고친다 — 백업 이름을 갈라 뒤 걸음이 앞 걸음의 사본에 막히지 않는다.
        contained(CLAUDE_SETTINGS_WHERE,
                  lambda: install_claude_settings_env(default_claude_settings(run.home), f"{run.stamp}-env")),
        # Claude Code 의 훅은 Codex 처럼 사용자 전역 설정에 선다.
        contained(CLAUDE_USER_HOOKS_WHERE, lambda: install_claude_user_hooks(run.home, intent, f"{run.stamp}-hooks")),
        *codex_outcomes,
        contained(agy_wiring.HOOK_WHERE, lambda: agy_wiring.install(run.home, intent, run.stamp, mcp=False)),
        contained(agy_wiring.MCP_WHERE, lambda: agy_wiring.install(run.home, intent, run.stamp, mcp=True, rewire=rewire)),
    )


# 서버 기동 확인의 바깥 — 실 실행은 배선한 인터프리터를 띄우고, 대역 없는 시험은 띄우지 않는다.
SERVER_START_SEAM = "server_start_check"


def _server_start_check(run: GlobalRun) -> Tuple[InstallOutcome, ...]:
    """The MCP entries just written name an interpreter and arguments; start them once with --self-check."""
    runner = run.seam(SERVER_START_SEAM)
    if runner is None:
        return (InstallOutcome.skipped(server_start_check.WHERE,
                                       "this caller passed no runner, so no interpreter was started"),)
    return (contained(server_start_check.WHERE,
                      lambda: server_start_check.check_server_start(WiringIntent(run.locations), run.environ,
                                                                    runner)),)


def _hook_launcher(run: GlobalRun) -> Tuple[InstallOutcome, ...]:
    """The ``ln-context-hook`` launcher the project hook commands name."""
    return (contained(LAUNCHER_WHERE, lambda: install_launcher(run.scripts, WiringIntent(run.locations), run.stamp)),)


def _profile_home(run: GlobalRun) -> Tuple[LinesOutcome, ...]:
    """프로필 홈의 자리 — 그 예외는 이 층의 [failed] 줄이 되고 나머지 줄은 나온다."""
    progress.step_began(PROFILE_WHERE)
    try:
        profile_lines, profile_problems = _profile_layer(run.home)
        profile_failed = False
    except Exception as raised:
        logger.error("%s layer failed — layer=%s kind=%s why=%s", GLOBAL_LAYER, PROFILE_WHERE,
                     type(raised).__name__, step_failure_why(raised), exc_info=True)
        profile_lines, profile_problems, profile_failed = (), raised_outcome(PROFILE_WHERE, raised).problems(), True
    progress.step_ended((*profile_lines[:1], *(problem.lines()[0] for problem in profile_problems)))
    return (LinesOutcome(tuple(profile_lines), tuple(profile_problems), profile_failed),)


# The service's global steps, each in the place the whole installation gives it (:mod:`lninstaller.cli`).
# 검색 설정이 없으면 로컬 Ollama 주소를 적는다 — 배선한 서버가 그 값을 읽는다.
SEARCH_SETTINGS_STEP = search_settings_step.SEARCH_SETTINGS_STEP
HOST_WIRING_STEP = GlobalStep("agent host wiring", _host_wiring)
HOOK_LAUNCHER_STEP = GlobalStep(LAUNCHER_WHERE, _hook_launcher)
# 배선한 서버가 설 수 있는지 그 배선 바로 뒤에 본다.
SERVER_START_CHECK_STEP = GlobalStep(
    server_start_check.WHERE, _server_start_check,
    seams=(SeamDeclaration(SERVER_START_SEAM, lambda run: server_start_check.run_start_check, lambda: None),))
PROFILE_STEP = GlobalStep(PROFILE_WHERE, _profile_home, separated=True)
# 등록부의 줄들이 가리키는 저장소마다 stage 를 식별자로 옮긴다 — 색인 걸음이 그 저장소를 연다.
REGISTRY_STEP = GlobalStep(REGISTRY_WHERE, _project_registry, separated=True)
STAGE_DEFINITION_STEP = stage_definition_step.STAGE_DEFINITION_STEP
# 등록부의 줄들이 가리키는 저장소마다 색인 꼴을 옮긴다.
INDEX_FORM_STEP = index_form_step.INDEX_FORM_STEP
GLOBAL_STEPS: Tuple[GlobalStep, ...] = (SEARCH_SETTINGS_STEP, HOST_WIRING_STEP, SERVER_START_CHECK_STEP, HOOK_LAUNCHER_STEP, PROFILE_STEP,
                                        REGISTRY_STEP, STAGE_DEFINITION_STEP, INDEX_FORM_STEP)
