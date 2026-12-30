"""project_layer — the project command: the store site, its ignore rules, the onboarding bridge and the hooks.

``python -m lninstaller project`` (and ``python -m lncontextservice.installer project``) runs this layer, once per
project, from that project directory. 프로젝트 층도 걸음마다 제 실패를 가둔다 — 넓은 except 는 두지 않는다.
The global layer's manual is this command's exact line and what it does (:func:`next_layer`).
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from dataclasses import dataclass
from typing import List, Optional, Tuple

from lncontextservice.installer.claude_hook_wiring import WHERE as CLAUDE_HOOKS_WHERE, report_project_hooks
from lninstallbase.install_outcome import InstallOutcome
from lninstallbase.problem_report import Problem
from lninstallbase import progress
from lninstallbase.progress import ProgressStream
from lninstallbase.locations import InstallerLocations
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.project_wiring import STORE_DIRECTORY_STEP, install_project
from lninstallbase.step_failure import (
    step_failure_why,
)
from lncontextservice.installer.wiring_intent import (LAUNCHER_NAME, WiringIntent)
from lninstallbase.host_places import SERVER_KEY
from lncontextservice.installer.use_store import USE_STORE, UseStoreVerdict, judge_use_store
from lncontextservice.installer.worktree_choice import (EXIT_FAILED, WSL_FILE_SYSTEM_ACTION, ChoiceVerdict, Refusal, SiteSituation, examine, judge, role_conflict)
from lninstallbase.installer_names import MAKE_OWN_STORE, USE_MAIN_STORE
from lncontext.store.store_discovery import (
    ABSENT_ON_WSL_FILE_SYSTEM,
    canonical_path,
    discover_store,
    STORE_DIRECTORY_NAME,
    StoreResolution,
)
from lncontext.store.store_qualification import qualify_store_directory
from lncontext.store.wsl_link_path import wsl_share_of
from lncontextservice.installer.branch_diagnosis import diagnose_branch
from lncontextservice.access.profile_selector import (select_profile_home)
from lncontextservice.surface.server_environment import process_environment
from lninstallbase.installer_run import (
    BACKUP_STAMP_FORMAT,
    FOLLOW_UP,
    PROJECT_LAYER,
    contained,
    finish,
    raised_outcome,
    reported,
)

logger = logging.getLogger(__name__)

# 프로젝트 층의 걸음 가운데 cli 가 직접 부르는 것의 이름 — 예외를 내면 [failed] 줄이 이 이름으로 선다.
PROFILE_CHECK_WHERE = "profile home check"


WORKTREE_CHOICE_WHERE = "worktree choice"


BRANCH_DIAGNOSIS_WHERE = "branch diagnosis"


STORE_DISCOVERY_CHECK_WHERE = "store discovery check"


USE_STORE_WHERE = "use-store choice"


STORE_PLACE_CHECK_WHERE = "store place check"


# 프로젝트 자리의 걸음 묶음(:func:`install_project`) — 앞 걸음이 실패해 돌지 않으면 «[skipped]» 줄이 이 이름으로 선다.
PROJECT_SITE_WHERE = "project site"


# 전역 층의 마지막 문단 — 프로젝트 명령의 정확한 문면과 그 뜻(같은 이유로 여기).
NEXT_LAYER = """Next — once per project, from that project directory:

  {project_command}

  What that one line does (all idempotent · existing content is never edited):
    1) creates the .ln_context/ site with its local-store.json marker — the
       marker says a store lives here before the database exists, and the
       server discovers and opens it. Before that first write it checks the
       branch and reports a WARNING when the checkout is not on the default
       branch (or detached): the store belongs to the folder, not to a branch.
    2) creates .ln_context/.gitignore — it ignores everything but tracks
       domain.json, so the project root ignore file is never touched. A .ln_context/ that git carried into a worktree or clone
       with only that file in it is not a store: discovery counts it as none.
    3) appends an onboarding block to CLAUDE.md and AGENTS.md (idempotent via a
       sentinel line · it points at the absolute path of the plugin manual skill
       and at the response boundary for the automatic coordinates).
    4) moves a backup directory left under the previous name (db_export/) to
       ln_context_backup/, with git mv when git tracks it. If both names are
       there it moves nothing and says so — merging them is yours.
    5) writes no hook: the global step just stood the Claude Code hooks in
       ~/.claude/settings.json as `{launcher} --global <module>`, so every
       checkout, worktree and clone runs them. Hook groups an earlier version
       wrote into this project's .claude/settings.json are reported — they do
       nothing now — and that tracked file is left to clean up in a commit;
       our groups left in settings.local.json are moved out (backup first).
    6) writes or updates the store's row in project_registry.json, in this
       machine's runtime area: the project's name and its store directory.

  Away from the main checkout (a worktree, a subdirectory, a submodule's
  subdirectory), add one word to say where that place's record belongs:
    {project_command} {use_main_store}
        almost always this one — reads and writes the main checkout's store,
        and creates nothing here. To keep this work apart, open a new
        generation inside that one store rather than splitting the store.
    {project_command} {make_own_store}
        a separate, empty record here that cannot cite the main checkout's
        nodes. Rarely right for another place in the same project.
    {project_command} {use_store} <path>
        this place's record lives in the store of <path> (a project directory
        or its .ln_context): .ln_context here becomes a redirect file to it.
  Given none of them, the command creates nothing and exits 2. Creating one here
  silently would cut this directory off from the record already standing in
  the main checkout: every tool would keep answering, and only the searches
  would come back empty. Do not copy an existing .ln_context/ by hand either
  — from the moment the copy is made, the two stores hand the same number to
  different content, and nothing merges them back. To share one store from
  several places, anywhere, a redirect file is the recommended way:
  {project_command} {use_store} <path> writes it.

  The interpreter and the source root are absolute in that line, so it calls the
  same thing from any directory. This output is the manual for that command.

""" + "{follow_up}"


PROJECT_TITLE = f"lncontext installer — project command ({PROJECT_VERB})."


def _project(
    stream: ProgressStream,
    locations: InstallerLocations,
    root: Path,
    choice: Optional[str],
    store_given: Optional[str] = None,
    *,
    registry_directory: Optional[Path] = None,
    registry_answer: Optional[str] = None,
    stage_names: Optional[str] = None,
    template: Optional[str] = None,
) -> int:
    """프로젝트 층 — cwd 하나에 자리 넷과 CC 훅 넷.

    본 체크아웃이 따로 있는 자리에서는 저장소의 귀속을 사람이 말해야 한다. 그 판단은
    :mod:`~lncontextservice.installer.worktree_choice` 가 지고, 여기서는 판정대로 세우거나 거절한다.

    ★거절 셋(프로필 자리 충돌·worktree 귀속·본 저장소 발견 불일치)은 원인·조치를 단 [failed] 이고, 그 문단은 아래
    상세 줄이다 — 그래서 끝 줄의 오류 수에 든다. 끝 줄은 그 실행이 실제로 쓴 걸음을 읽어 «아무것도
    쓰기 전»인지 «무엇을 쓴 뒤»인지 말한다. 발견 불일치 판정은 그 값(발견의 답과 본 저장소 자리)이 첫 쓰기 전에 다
    서므로 첫 쓰기 앞에서 한다 — 프로젝트 자리의 걸음은 이 자리의 저장소가 아닌 것(지침 파일·옛 백업 자리)만 쓰거나,
    본 저장소를 쓰는 자리에서는 ``.ln_context/`` 를 세우지 않으므로 발견의 답을 바꾸지 않는다.

    ★훅 배선은 얇은 seam 하나로만 불린다(:func:`~lncontextservice.installer.
    claude_hook_wiring.install_claude_hooks`) — 그 모듈을 통째로 빼도 자리 넷은
    그대로 선다.

    ★걸음마다 제 실패를 가둔다: 한 걸음이 예외를 내면 그 걸음만 «[failed] <걸음> failed — <종류>:
    <문면>»이고, 이미 한 걸음과 남은 걸음의 줄이 모두 나온다. 그 걸음에 기대는 뒤 걸음은 돌지 않고
    «[skipped] <뒤 걸음> — <앞 걸음> failed»로 줄을 낸다. 첫 쓰기 전의 두 판정(프로필 자리·worktree 귀속)이
    실패하면 그 뒤 전부가 기대는 것이라 프로젝트 자리와 훅이 함께 skipped 다. [failed]가 하나라도 있으면 1 이다.
    """
    manual = (PROJECT_FOLLOW_UP,)
    progress.step_began(PROFILE_CHECK_WHERE)
    try:
        conflict = role_conflict(
            root, select_profile_home(process_environment()).home.root()
        )
    except Exception as raised:
        return _project_stopped(stream, PROFILE_CHECK_WHERE, raised)
    if conflict is not None:
        # 프로필 자리에는 프로젝트를 세우지 않는다 — 첫 쓰기 전이다.
        return _refused(stream, PROFILE_CHECK_WHERE, conflict, exit_code=1, results=[])
    choice_where = USE_STORE_WHERE if choice == USE_STORE else WORKTREE_CHOICE_WHERE
    progress.step_began(choice_where)
    use_store: Optional[UseStoreVerdict] = None
    try:
        situation = examine(root)
        if choice == USE_STORE:
            # 사람이 쓸 저장소를 경로로 말했다 — worktree 에서도 그것이 기록의 자리를 말한 것이다.
            use_store = judge_use_store(root, store_given or "")
            verdict = ChoiceVerdict(make_store=False, refusal=use_store.refusal, exit_code=EXIT_FAILED)
        else:
            verdict = judge(
                situation,
                site=qualify_store_directory(root / STORE_DIRECTORY_NAME),
                choice=choice,
            )
    except Exception as raised:
        return _project_stopped(stream, choice_where, raised)
    if verdict.refusal is not None:
        return _refused(stream, choice_where, verdict.refusal, exit_code=verdict.exit_code, results=[])
    problems: List[Problem] = []
    hooks_blocked_by: Optional[str] = None
    if verdict.uses_main_store:
        # 계약의 끝은 문면이 아니라 발견이 실제로 무는 자리다: 본 저장소를 쓴다고 보고하기 전에 이
        # 자리의 발견이 정말 그 저장소를 고르는지 확인한다 — 아니면 첫 쓰기 전에 거절한다.
        progress.step_began(STORE_DISCOVERY_CHECK_WHERE)
        try:
            resolved = discover_store(root)
            expected = situation.main_store
            actual = Path(resolved.directory).resolve() if resolved.directory else None
            agrees = expected is not None and actual == expected.resolve()
        except Exception as raised:
            problems.extend(reported(_project_step_failure(STORE_DISCOVERY_CHECK_WHERE, raised)).problems())
            hooks_blocked_by = STORE_DISCOVERY_CHECK_WHERE
        else:
            if not agrees:
                return _refused(stream, STORE_DISCOVERY_CHECK_WHERE, _discovery_mismatch(root, expected, resolved),
                                exit_code=1, results=[])
    if verdict.make_store and wsl_share_of(str(canonical_path(root))) is not None:
        # Windows 는 WSL 파일 시스템 위의 저장소를 직접 열지 않는다 — 세우기 전에, 아무것도 쓰기 전에 멈춘다.
        progress.step_began(STORE_PLACE_CHECK_WHERE)
        return _refused(stream, STORE_PLACE_CHECK_WHERE, _on_wsl_file_system(root), exit_code=1, results=[])
    if verdict.make_store:
        # 신규 로컬 생성이 확정된 직후, 첫 쓰기 전에 — 브랜치 사정을 말한다.
        # 정보이지 문이 아니라 여기서 멈추지 않는다. 그 WARNING 은 첫 쓰기 전에 진행 줄로
        # 나가고, 끝의 오류 구획에 원인·조치와 함께 다시 선다.
        progress.step_began(BRANCH_DIAGNOSIS_WHERE)
        try:
            branch_problems = diagnose_branch(root).warnings(root / STORE_DIRECTORY_NAME)
        except Exception as raised:
            branch_problems = _project_step_failure(BRANCH_DIAGNOSIS_WHERE, raised).problems()
        progress.step_ended(tuple(problem.lines()[0] for problem in branch_problems))
        problems.extend(branch_problems)
    redirect_to = use_store.target if use_store is not None and use_store.write else None
    report = install_project(root, locations, verdict.make_store, redirect_to,
                             registry_directory=registry_directory, registry_answer=registry_answer,
                             stage_names=stage_names, template=template)
    problems.extend(report.problems())
    if use_store is not None and use_store.target is not None and not report.failed():
        # 쓴 redirect 를 발견이 정말 따라가는지 — 아니면 «이 저장소를 쓴다»고 말하지 않는다.
        # 거둘지의 근거는 판정이 아니라 이 실행의 저장소 자리 걸음이 실제로 쓴 것이다.
        wrote = any(step.what == STORE_DIRECTORY_STEP and step.acted for step in report.steps)
        progress.step_began(STORE_DISCOVERY_CHECK_WHERE)
        try:
            resolved = discover_store(root)
            agrees = resolved.directory is not None and Path(resolved.directory) == use_store.target
        except Exception as raised:
            logger.error("%s layer failed — layer=%s kind=%s why=%s", PROJECT_LAYER, STORE_DISCOVERY_CHECK_WHERE,
                         type(raised).__name__, step_failure_why(raised), exc_info=True)
            problems.append(_redirect_check_raised(root, use_store.target, raised, _withdraw_redirect(root, wrote)))
            progress.step_ended((problems[-1].lines()[0],))
            hooks_blocked_by = STORE_DISCOVERY_CHECK_WHERE
        else:
            if not agrees:
                problems.append(_redirect_not_followed(root, use_store.target, resolved,
                                                       _withdraw_redirect(root, wrote)))
                progress.step_ended((problems[-1].lines()[0],))
                hooks_blocked_by = STORE_DISCOVERY_CHECK_WHERE
    if hooks_blocked_by is not None:
        # 훅은 발견이 본 저장소를 고른다는 확인 뒤에만 선다 — 그 확인이 실패하면 돌지 않는다.
        hooks = reported(InstallOutcome.skipped(CLAUDE_HOOKS_WHERE, f"{hooks_blocked_by} failed"))
    else:
        # 훅은 사용자 설정에 선다 — 이 걸음은 프로젝트 자리를 쓰지 않고 남은 그룹을 알린다.
        hooks = contained(CLAUDE_HOOKS_WHERE, lambda: report_project_hooks(
            root, WiringIntent(locations), time.strftime(BACKUP_STAMP_FORMAT)
        ), layer=PROJECT_LAYER)
    problems.extend(hooks.problems())
    lines: List[str] = [
        *report.lines(),
        "",
        *hooks.result_lines(),
        "",
    ]
    failed = hooks.failed or report.failed() or any(problem.fails_the_run for problem in problems)
    if failed:
        lines.append(
            "The project install is not complete — see the errors section: "
            "the files it names are kept as they are, and the condition it "
            "names is yours to fix before the next run."
        )
    elif not verdict.uses_main_store:
        lines.append(
            (
                "The server discovers this site from now on — with the "
                f"global wiring in place, the {SERVER_KEY} server of the "
                "next session opens this store."
            )
            if report.acted()
            else "Nothing changed — this site is already fully wired "
            "(idempotent)."
        )
    else:
        lines.append(
            "No store stands here. The server asks git for the main "
            f"checkout and opens {situation.main_store} — this directory "
            "and the main checkout share one record."
        )
    lines.extend(_shared_record_notice(situation, root))
    # 걸음이 실은 매뉴얼 줄(설계의 stage 설명 묶음)은 이 층의 매뉴얼 뒤에 선다.
    added = tuple(line for step in report.steps if step.manual_lines for line in ("", *step.manual_lines))
    return finish(stream, results=lines, manual=(*manual, *added), problems=problems, exit_code=1 if failed else 0)


def _refused(stream: ProgressStream, where: str, refusal: Refusal, *, exit_code: int, results: List[str]) -> int:
    """프로젝트 층의 거절 하나 — 원인·조치를 단 [failed] 와 그 문단의 상세 줄, 끝 줄은 쓴 걸음을 말한다."""
    paragraph = refusal.text.splitlines()
    problem = Problem.failed(f"{where} — {paragraph[0]}", cause=refusal.cause, action=refusal.action,
                             detail=tuple(paragraph[1:]))
    # 끝 줄은 이 실행의 걸음이 실제로 쓴 자리의 기록(:attr:`ProgressStream.written`)을 읽는다 — 고정 문구가 아니다.
    written = tuple(stream.written)
    logger.info("project layer refused — step=%s exit=%d written=%s why=project_refused", where, exit_code,
                list(written))
    progress.step_ended((problem.lines()[0],))
    return finish(stream, results=results, manual=(PROJECT_FOLLOW_UP,), problems=[problem], exit_code=exit_code,
                   refused=True, written=written)


@dataclass(frozen=True)
class _Withdrawal:
    """거두기의 결과 — 이 실행이 썼는가, 지웠는가, 지우지 못했으면 그 사유."""

    wrote: bool
    removed: bool = False
    failure: str = ""


def _withdraw_redirect(root: Path, wrote: bool) -> _Withdrawal:
    """이 실행이 실제로 쓴 redirect file 을 거둔다 — 실행 전 상태로 돌려 같은 명령을 다시 돌릴 수 있게).

    이 실행이 쓰지 않은 file(실행 전부터 있던 것, 판정과 쓰기 사이에 놓인 것)은 어느 경우에도 지우지 않는다. 지우기가
    실패하면 예외를 내지 않고 그 사유를 돌려준다 — [failed] 가 «아직 남았다»를 말한다.
    """
    site = root / STORE_DIRECTORY_NAME
    if not wrote or not site.is_file():
        return _Withdrawal(wrote=wrote)
    try:
        site.unlink()
    except OSError as kept:
        logger.error("use-store redirect could not be withdrawn — %s: %s why=use_store_withdraw_failed", site, kept)
        return _Withdrawal(wrote=True, failure=f"{type(kept).__name__}: {kept}")
    logger.error("use-store redirect withdrawn — %s why=use_store_not_followed", site)
    return _Withdrawal(wrote=True, removed=True)


def _withdrawal_words(root: Path, target: Path, withdrawal: _Withdrawal) -> Tuple[str, str]:
    """[failed] 첫 줄의 «무엇을 했나»와 조치 — 거두기의 세 결과가 갈린다."""
    site = root / STORE_DIRECTORY_NAME
    retry = f"then run the project command again with {USE_STORE}"
    if not withdrawal.wrote:
        return (f"the redirect to {target} was not written — something already stood at {site} —",
                f"ask the person what {site} is before touching it; {retry} once it is moved aside")
    if withdrawal.removed:
        return f"the redirect to {target} was written and removed again, because", f"fix what stops discovery, {retry}"
    return (f"the redirect to {target} was written and is still there (removing it failed: {withdrawal.failure}), "
            "because", f"remove {site} by hand, fix what stops discovery, {retry}")


def _redirect_not_followed(root: Path, target: Path, resolved: StoreResolution, withdrawal: _Withdrawal) -> Problem:
    """--use-store 의 redirect 를 썼는데 이 자리의 발견이 그 저장소를 고르지 않는다."""
    answer = resolved.directory or "no store"
    logger.error("use-store redirect not followed — root=%s target=%s answer=%s why=use_store_not_followed",
                 root, target, answer)
    state, action = _withdrawal_words(root, target, withdrawal)
    return Problem.failed(
        f"{STORE_DISCOVERY_CHECK_WHERE} — {state} store discovery from {root} resolves to {answer}",
        cause=f"discovery from {root} does not follow {root / STORE_DIRECTORY_NAME} to {target} — "
              f"{resolved.statement()}",
        action=action,
    )


def _redirect_check_raised(
    root: Path, target: Path, raised: Exception, withdrawal: _Withdrawal
) -> Problem:
    """--use-store 의 redirect 를 쓴 뒤 발견이 예외를 냈다 — 거둔 결과를 함께 말한다."""
    state, action = _withdrawal_words(root, target, withdrawal)
    return Problem.failed(
        f"{STORE_DISCOVERY_CHECK_WHERE} — {state} store discovery from {root} raised "
        f"{type(raised).__name__}: {raised}",
        cause=f"store discovery from {root} raised {type(raised).__name__}: {raised}",
        action=action,
    )


def _discovery_mismatch(root: Path, expected: Optional[Path], resolved: StoreResolution) -> Refusal:
    """--use-main-store 를 받았는데 이 자리의 발견이 본 저장소를 고르지 않는다.

    발견이 WSL 공유 사유로 멈췄으면 조치는 새 저장소 거절과 같은 WSL 갈 길이다.
    """
    answer = resolved.directory or "no store"
    if resolved.absence_reason == ABSENT_ON_WSL_FILE_SYSTEM:
        action = WSL_FILE_SYSTEM_ACTION
    else:
        action = (f"find what makes discovery from {root} stop at {answer} (a .ln_context/ of its own between here "
                  "and the main checkout, or a store variable in this environment), fix it, then run the project "
                  f"command again with {USE_MAIN_STORE}")
    return Refusal(
        "refused — --use-main-store was accepted but store "
        f"discovery from {root} does not pick the main checkout's store "
        f"({expected}); it resolves to {answer} "
        f"({resolved.statement()}). Nothing here claims to share the main "
        "record until discovery agrees.",
        cause=f"store discovery from {root} resolves to {answer} ({resolved.statement()}), not the main checkout's "
              f"store {expected}",
        action=action)


def _on_wsl_file_system(root: Path) -> Refusal:
    """새 로컬 저장소의 자리가 WSL 파일 시스템 위다 — Windows 는 그것을 직접 열지 않는다."""
    return Refusal(
        f"refused — {root} is on WSL's file system, and Windows does not open a store there directly, so none is "
        "created here.",
        cause=f"{root} is on WSL's file system; Windows does not open a store there directly",
        action=WSL_FILE_SYSTEM_ACTION)


# 프로젝트 층의 매뉴얼 구획 — 이 실행 뒤에 에이전트가 할 일. 오류가 있어도 생략하지 않는다.
PROJECT_FOLLOW_UP = FOLLOW_UP


def _project_step_failure(where: str, raised: Exception) -> InstallOutcome:
    """cli 가 직접 부르는 프로젝트 층 걸음 하나가 낸 예외 — 그 걸음의 [failed] 결과와 error 로그."""
    logger.error("%s layer failed — layer=%s kind=%s why=%s", PROJECT_LAYER, where, type(raised).__name__,
                 step_failure_why(raised), exc_info=True)
    return raised_outcome(where, raised)


def _project_stopped(stream: ProgressStream, where: str, raised: Exception) -> int:
    """첫 쓰기 전의 판정이 예외를 냈다 — 그 걸음은 [failed], 그것에 기대는 프로젝트 자리와 훅은 skipped.

    프로필 자리인지·저장소를 어디에 둘지를 모르고는 아무것도 쓰지 않는다.
    """
    failure = reported(_project_step_failure(where, raised))
    results = [
        *InstallOutcome.skipped(PROJECT_SITE_WHERE, f"{where} failed").lines(),
        *InstallOutcome.skipped(CLAUDE_HOOKS_WHERE, f"{where} failed").lines(),
        "",
        "The project install is not complete — see the errors section: nothing was written.",
    ]
    return finish(stream, results=results, manual=(PROJECT_FOLLOW_UP,), problems=list(failure.problems()),
                   exit_code=1)


def _shared_record_notice(
    situation: SiteSituation, root: Path
) -> Tuple[str, ...]:
    """이미 제 저장소를 가진 자리에게 «본체에도 있다»를 말한다.

    이 자리의 귀속은 이미 정해져 있어 다시 묻지 않지만, 두 기록이 나란히 서
    있다는 사실까지 조용히 두면 «검색만 비는» 상태를 증상으로만 만나게 된다.
    """
    if not situation.record_belongs_to_main():
        return ()
    site = qualify_store_directory(root / STORE_DIRECTORY_NAME)
    if not site.is_store():
        return ()
    if not situation.main_carries_store():
        return ()
    if site.redirected_from is not None:
        # redirect 가 가리키는 저장소가 본 저장소면 한 기록이다 — 말할 것이 없다.
        main_store = situation.main_store
        if main_store is not None and canonical_path(site.directory) == canonical_path(main_store):
            return ()
        return (
            "",
            f"Note — this directory's {STORE_DIRECTORY_NAME} redirects to {canonical_path(site.directory)}, and the main "
            f"checkout ({situation.main_checkout}) has a store of its own. They are separate records: nothing "
            "written here is visible there. That is only a problem if you meant to share the main checkout's "
            f"record — in that case point the redirect at {main_store}.",
        )
    return (
        "",
        f"Note — this directory has its own store, and the main checkout "
        f"({situation.main_checkout}) has one too. They are separate "
        "records: nothing written here is visible there. That is only a "
        f"problem if you meant to share one — in that case remove "
        f"{root / STORE_DIRECTORY_NAME} and run this command again with "
        f"{USE_MAIN_STORE}.",
    )


def _next_layer(locations: InstallerLocations) -> Tuple[str, ...]:
    """전역 층의 마지막 문단 — **프로젝트 명령의 정확한 문면과 그 뜻**."""
    return (
        NEXT_LAYER.format(
            follow_up=FOLLOW_UP,
            project_command=locations.project_command(),
            launcher=LAUNCHER_NAME,
            use_main_store=USE_MAIN_STORE,
            make_own_store=MAKE_OWN_STORE,
            use_store=USE_STORE,
        ),
    )


def run_project(stream: ProgressStream, locations: InstallerLocations, root: Path, choice: Optional[str],
                store_given: Optional[str], *, registry_directory: Optional[Path],
                registry_answer: Optional[str], stage_names: Optional[str] = None,
                template: Optional[str] = None) -> int:
    """The project layer — the plan's :class:`~lninstallbase.installer_run.ProjectLayer`."""
    return _project(stream, locations, root, choice, store_given, registry_directory=registry_directory,
                    registry_answer=registry_answer, stage_names=stage_names, template=template)


def next_layer(locations: InstallerLocations) -> Tuple[str, ...]:
    """전역 층의 마지막 문단 — **프로젝트 명령의 정확한 문면과 그 뜻**(plan 의 manual)."""
    return _next_layer(locations)
