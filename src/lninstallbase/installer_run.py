"""installer_run — the entry every installer runs through: arguments, the run log, the steps, the sections.

인자 없음 = 전역 층 · ``project`` = 프로젝트 층. The whole installation (``python -m lninstaller``) and each module
installer (``python -m lncontextservice.installer``) are one :class:`InstallerPlan` each — its titles, the arguments it
accepts, its global steps in their order, its project layer if it has one, its usage and its manual — and they all run
through :func:`run_installer`, so the output has one form wherever it comes from.

★**출력이 곧 매뉴얼이다**: 전역 층은 마지막에 프로젝트 명령의 **정확한 문면**을 찍는다(plan 의 manual). 인터프리터와
소스 뿌리가 절대경로로 박혀 있어 그 줄은 어느 경로에서든 복사-실행 가능하다.

★**재실행은 언제나 안전하다**: 두 층 다 «부재일 때만 쓴다»라, 몇 번을 쳐도 두 번째부터는 전부 무동작 보고다.

★**종료 코드의 뜻**: 0 = 돌았다(무엇을 했는지·왜 안 했는지는 보고가 말한다) · 1 = 실패했다(권한·깨진 설정·CLI
오류) · 2 = 사용법이 틀렸다. «이미 있는데 다름»은 실패가 아니라 **상태**라 0으로 끝나되, 보고가 차이를 전부 실어
크게 말한다.

★**에이전트가 혼자 끝까지 돌린다**: 어느 갈래도 표준 입력을 읽지 않는다. 사람의 답이 필요한
걸음은 그 답을 나르는 명시 인자의 이름을 조치 줄에 적고 끝난다.

★**출력의 꼴**: 첫 줄은 실행 로그 자리, 그다음 결과·매뉴얼·오류 세 구획, 끝 줄은 오류·경고
수와 종료 코드와 로그 자리다(:mod:`~lninstallbase.output_sections`). 같은 문면이 실행 로그 파일에 바이트로 같게
남는다(:mod:`~lninstallbase.installer_log`).

★**걸음마다 그 자리에서 쓴다**: 제목 아래의 진행 줄은 걸음이 끝날 때마다 터미널과 실행 로그에 바로 쓰이고,
긴 대기 앞에는 waiting 줄이 선다(:mod:`~lninstallbase.progress`). 실행이 KeyboardInterrupt 나 아무도 가두지 않은
예외로 끊기면 «interrupted at <걸음>» 줄과 조치 줄을 쓴 뒤 그 예외를 다시 올린다.

★**걸음마다 제 실패를 가둔다**: 한 걸음의 예외는 그 걸음의 [failed] 줄이 되고 다음 걸음이 돈다
(:func:`contained`).

Module boundary: lnportableio and this package only. A module installer gives its steps and its seams (the stand-ins a
test passes for the outside a step reaches) by name; this module knows no module's step.
"""

from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol, Sequence, TextIO, Tuple

from lninstallbase import progress
from lninstallbase.install_outcome import STATE_WROTE, InstallOutcome
from lninstallbase.installer_environment import process_environment
from lninstallbase.installer_log import RunLog, installer_log_directory, no_run_log, open_run_log
from lninstallbase.installer_names import (
    CHOICE_ARGUMENTS,
    CODEX_EXECUTABLE_ARGUMENT,
    HELP_VERB,
    PROJECT_VERB,
    REGISTRY_ANSWERS,
    REWIRE_ARGUMENT,
    STAGE_NAMES,
    STAGE_NAMES_ANSWERS,
    TEMPLATE_ARGUMENT,
    USE_STORE,
)
from lninstallbase.launcher_files import default_launcher_directory
from lninstallbase.locations import InstallerLocations
from lninstallbase.output_sections import render_sections
from lninstallbase.problem_report import Problem
from lninstallbase.progress import ProgressStream
from lninstallbase.step_failure import step_failure_action, step_failure_cause, step_failure_detail, step_failure_why
from lnportableio.file_lock import reconfigure_stdio_utf8

logger = logging.getLogger(__name__)

BACKUP_STAMP_FORMAT = "%Y%m%dT%H%M%S"

# 로그 줄이 실패한 자리가 어느 층인지 말하는 이름 — «<층> layer failed».
GLOBAL_LAYER = "global"
PROJECT_LAYER = "project"

# 두 층의 매뉴얼 끝 문단 — 실행 뒤에 에이전트가 할 일. 오류가 있어도 생략하지 않는다.
FOLLOW_UP = """After the run — the agent that ran this command:
  - acts on each action line of the errors section below (the run log named
    on the first line holds the same text); the person is never asked to run
    the installer or to copy its output;
  - asks the person only for what an agent cannot do itself: an answer an
    action line names (then runs the command again with that argument), and
    starting the agent again;
  - ends by asking the person to quit the agent, open a new terminal and start
    it from there — restarting inside the same terminal keeps the old PATH (an
    agent started from a menu needs one sign-out and sign-in instead)."""


# ------------------------------------------------------------------ the outcome of one step


class StepResult(Protocol):
    """What a global step answers, one per line group — an :class:`InstallOutcome` or a :class:`LinesOutcome`."""

    @property
    def failed(self) -> bool: ...

    def result_lines(self) -> Sequence[str]: ...

    def problems(self) -> Sequence[Problem]: ...

    @property
    def manual_lines(self) -> Sequence[str]: ...


@dataclass(frozen=True)
class LinesOutcome:
    """A step that answers lines and problems of its own (the profile layer) rather than one :class:`InstallOutcome`."""

    lines: Tuple[str, ...]
    problem_list: Tuple[Problem, ...] = ()
    failed: bool = False
    manual_lines: Tuple[str, ...] = ()

    def result_lines(self) -> Tuple[str, ...]:
        return self.lines

    def problems(self) -> Tuple[Problem, ...]:
        return self.problem_list


def progress_lines(outcome: InstallOutcome) -> Tuple[str, ...]:
    """An outcome's progress lines — its result line, or the mark line of its error, and its WARNINGs."""
    return (*outcome.result_lines()[:1], *(problem.lines()[0] for problem in outcome.problems()))


def reported(outcome: InstallOutcome) -> InstallOutcome:
    """Write *outcome*'s progress lines now and answer it; a step that wrote is recorded."""
    progress.step_ended(progress_lines(outcome))
    if outcome.state == STATE_WROTE:
        progress.wrote(outcome.where)
    return outcome


def contained(where: str, produce: Callable[[], InstallOutcome], *, layer: str = GLOBAL_LAYER) -> InstallOutcome:
    """한 층(또는 프로젝트 층의 한 걸음)의 결과 — 그것이 낸 예외는 그 자리의 [failed] 한 줄이 된다.

    설정 파일을 풀지 못한 것(:class:`~lninstallbase.config_reading.ConfigUnreadable`)만 «the config could not be
    read»로 말하고, 그 밖의 예외는 종류와 문면을 싣는다(문면은 :func:`step_failure_detail` 한 자리가 정한다). 어느
    쪽이든 traceback 은 error 로그에 남고 다음 자리가 돈다. KeyboardInterrupt 같은 Exception 밖의 것은 가두지 않는다.
    결과는 끝나는 그 자리에서 진행 줄로 나간다.
    """
    progress.step_began(where)
    try:
        outcome = produce()
    except Exception as raised:
        logger.error("%s layer failed — layer=%s kind=%s why=%s", layer, where, type(raised).__name__,
                     step_failure_why(raised), exc_info=True)
        outcome = raised_outcome(where, raised)
    return reported(outcome)


def raised_outcome(where: str, raised: Exception) -> InstallOutcome:
    """한 자리가 낸 예외의 [failed] 결과 — 원인은 예외의 종류와 문면, 조치는 실행 로그의 traceback."""
    return InstallOutcome.failure(
        f"{where} failed", step_failure_detail(raised),
        cause=step_failure_cause(where, raised),
        action=step_failure_action(raised, "read the traceback in the run log (named on the first line) and fix what "
                                           "it names, then run the same installer command again"))


def finish(stream: ProgressStream, *, results: List[str], manual: Tuple[str, ...],
           problems: List[Problem], exit_code: int, refused: bool = False, written: Tuple[str, ...] = ()) -> int:
    """The sections and the last line after the progress lines — to the terminal and the log;
    answers *exit_code*."""
    run_log = stream.run_log
    if run_log.problem is not None:
        problems = [*problems, run_log.problem]
    problems = [*problems, *stream.log_problems]
    stream.finish(render_sections(log_place=run_log.place(), results=results, manual=manual, problems=problems,
                                  exit_code=exit_code, refused=refused, written=written))
    return exit_code


# ------------------------------------------------------------------ the arguments


@dataclass(frozen=True)
class InstallerArguments:
    """What one run was asked — the layer and the arguments of the plan's vocabulary that came."""

    layer: str = GLOBAL_LAYER
    rewire: bool = False
    choice: Optional[str] = None
    store_given: Optional[str] = None
    explicit_codex: Optional[str] = None
    registry_answer: Optional[str] = None
    # 제품과 모양이 같은 chain 의 이름에 사람이 준 답.
    stage_names: Optional[str] = None
    # 새 저장소가 고른 정의의 template.
    template: Optional[str] = None


class UsageError(Exception):
    """A usage the plan does not accept — its text is written as it is and the run ends with exit code 2."""


def parse_arguments(arguments: Sequence[str], *, accepted: frozenset[str], project_layer: bool,
                    usage: Callable[[], str]) -> InstallerArguments:
    """The run's arguments — a name the plan does not accept is not taken out, so it ends as an unknown usage."""
    arguments = list(arguments)
    rewire = REWIRE_ARGUMENT in accepted and REWIRE_ARGUMENT in arguments
    if rewire:
        if arguments.count(REWIRE_ARGUMENT) != 1 or PROJECT_VERB in arguments:
            raise UsageError(f"{REWIRE_ARGUMENT} is only for global installation\n")
        arguments = [argument for argument in arguments if argument != REWIRE_ARGUMENT]
    choice: Optional[str] = None
    store_given: Optional[str] = None
    explicit_codex: Optional[str] = None
    registry_answer: Optional[str] = None
    answers = [argument for argument in arguments if argument in REGISTRY_ANSWERS] if project_layer else []
    if answers:
        # 등록부의 [different] 에 사람이 준 답 — 프로젝트 층에만 오고, 둘 가운데 하나만 온다.
        if len(answers) != 1 or arguments[:1] != [PROJECT_VERB]:
            raise UsageError(f"{' and '.join(REGISTRY_ANSWERS)} are for the project command, and only one of them\n")
        registry_answer = answers[0]
        arguments = [argument for argument in arguments if argument not in REGISTRY_ANSWERS]
    stage_names: Optional[str] = None
    if project_layer and STAGE_NAMES in arguments:
        at = arguments.index(STAGE_NAMES)
        given = arguments[at + 1] if at + 1 < len(arguments) else ""
        if arguments.count(STAGE_NAMES) != 1 or arguments[:1] != [PROJECT_VERB] or given not in STAGE_NAMES_ANSWERS:
            raise UsageError(f"{STAGE_NAMES} is for the project command and takes one of {', '.join(STAGE_NAMES_ANSWERS)}\n")
        stage_names = given
        arguments = arguments[:at] + arguments[at + 2:]
    template: Optional[str] = None
    if project_layer and TEMPLATE_ARGUMENT in arguments:
        at = arguments.index(TEMPLATE_ARGUMENT)
        named = arguments[at + 1] if at + 1 < len(arguments) else ""
        if arguments.count(TEMPLATE_ARGUMENT) != 1 or arguments[:1] != [PROJECT_VERB] or not named or named.startswith("-"):
            raise UsageError(f"{TEMPLATE_ARGUMENT} is for the project command and takes the name of a template\n")
        template = named
        arguments = arguments[:at] + arguments[at + 2:]
    if project_layer and arguments[:1] == [PROJECT_VERB]:
        rest = arguments[1:]
        # --use-store 는 경로 하나를 데리고 혼자 온다 — 다른 말하기와 함께면 사용법 오류다.
        names_store = len(rest) == 2 and rest[0] == USE_STORE
        if not names_store and (len(rest) > 1 or (rest and rest[0] not in CHOICE_ARGUMENTS)):
            raise UsageError(f"unknown usage: {' '.join(arguments)}\n\n" + usage())
        choice = rest[0] if rest else None
        store_given = rest[1] if names_store else None
    elif (CODEX_EXECUTABLE_ARGUMENT in accepted and len(arguments) == 2
          and arguments[0] == CODEX_EXECUTABLE_ARGUMENT):
        explicit_codex = arguments[1]
    elif arguments:
        raise UsageError(f"unknown usage: {' '.join(arguments)}\n\n" + usage())
    return InstallerArguments(
        layer=PROJECT_LAYER if project_layer and arguments[:1] == [PROJECT_VERB] else GLOBAL_LAYER,
        rewire=rewire, choice=choice, store_given=store_given,
        explicit_codex=explicit_codex, registry_answer=registry_answer, stage_names=stage_names, template=template)


# ------------------------------------------------------------------ the global layer


@dataclass(frozen=True)
class GlobalRun:
    """One global layer run — the places, the arguments and the outside a step reaches, shared by every step."""

    stream: ProgressStream
    locations: InstallerLocations
    home: Path
    scripts: Path
    environ: Mapping[str, str]
    arguments: InstallerArguments
    stamp: str
    platform: str
    # A caller with its own sink (a test) never reaches the real outside unless it passes its own stand-ins.
    under_test: bool
    registry_directory: Optional[Path]
    # The stand-ins a test passed, by seam name.
    seams: Mapping[str, Any] = field(default_factory=dict)
    # The seams the steps declared, built once before the first step (:func:`run_global_steps`).
    built: Dict[str, Any] = field(default_factory=dict)

    def seam(self, name: str) -> Any:
        """The seam *name* a step declared, as :func:`run_global_steps` built it before the first step.

        A step that asks for a seam no step declared fails loudly with the name: the run builds the outside before
        any step reaches it, so an undeclared seam would be built in the middle of the run.
        """
        if name not in self.built:
            raise LookupError(f"the seam {name!r} was not declared by any global step — declare it on the step")
        return self.built[name]


@dataclass(frozen=True)
class SeamDeclaration:
    """One outside a step reaches — the product's (a real run) and the refusing one (a test without stand-ins)."""

    name: str
    product: Callable[[GlobalRun], Any]
    refusing: Callable[[], Any]


@dataclass(frozen=True)
class GlobalStep:
    """One step of the global layer — it reports its own progress lines and answers its line groups.

    A *separated* step's groups stand after an empty line in the results section, and only when it answers any.
    *seams* are the outsides the step reaches; the run builds them before its first step.
    """

    name: str
    run: Callable[[GlobalRun], Sequence[StepResult]]
    separated: bool = False
    seams: Tuple[SeamDeclaration, ...] = ()


def build_seams(run: GlobalRun, steps: Sequence[GlobalStep]) -> None:
    """Build every seam the steps declare, once each and in step order, before any step runs.

    What building a seam writes (a warning about this machine) stands ahead of every step's line.
    """
    for step in steps:
        for declared in step.seams:
            if declared.name in run.built:
                continue
            given = run.seams.get(declared.name)
            if given is not None:
                run.built[declared.name] = given
            else:
                run.built[declared.name] = declared.refusing() if run.under_test else declared.product(run)


def run_global_steps(run: GlobalRun, steps: Sequence[GlobalStep], manual: Tuple[str, ...]) -> int:
    """The global layer — every step in order, then the sections; exit 1 when a step failed or a problem fails the run."""
    results: List[str] = [
        f"  interpreter  {run.locations.interpreter}",
        f"  source root  {run.locations.source_root}",
        "",
    ]
    problems: List[Problem] = []
    # 걸음의 결과가 더하는 매뉴얼 줄 — plan 의 매뉴얼 뒤에, 걸음 차례로 한 묶음씩.
    added_manual: List[str] = []
    failed = False
    build_seams(run, steps)
    for step in steps:
        produced = tuple(step.run(run))
        if step.separated and produced:
            results.append("")
        for outcome in produced:
            results.extend(outcome.result_lines())
            problems.extend(outcome.problems())
            if outcome.manual_lines:
                added_manual.extend(("", *outcome.manual_lines))
            failed = failed or outcome.failed
    failed = failed or any(problem.fails_the_run for problem in problems)
    return finish(run.stream, results=results, manual=(*manual, *added_manual), problems=problems,
                  exit_code=1 if failed else 0)


# ------------------------------------------------------------------ the plan and the entry


class ProjectLayer(Protocol):
    """A plan's project layer — writes into *stream* and answers the exit code."""

    def __call__(self, stream: ProgressStream, locations: InstallerLocations, root: Path, choice: Optional[str],
                 store_given: Optional[str], *, registry_directory: Optional[Path],
                 registry_answer: Optional[str], stage_names: Optional[str], template: Optional[str]) -> int: ...


@dataclass(frozen=True)
class InstallerPlan:
    """One installer — the whole installation or one module's part of it."""

    global_title: str
    global_steps: Tuple[GlobalStep, ...]
    accepted: frozenset[str]
    usage: Callable[[], str]
    manual: Callable[[InstallerLocations], Tuple[str, ...]]
    project_title: str = ""
    project_layer: Optional[ProjectLayer] = None
    # 대행 동사 — 첫 인자가 이 표의 동사면 걸음도 로그도 없이 그 CLI 의 main(argv, sink)에
    # 나머지 인자를 넘기고 그 반환값으로 끝난다. 표는 맨 위 설치(lninstaller)가 짓는다: 이 뼈대는 대상 모듈을 모른다.
    delegates: Mapping[str, Callable[[Sequence[str], TextIO], int]] = field(default_factory=dict)
    # help <주제>의 세부 글 — 없으면 help 동사를 받지 않는다.
    topic_details: Optional[Callable[[str], str]] = None


def _help(plan: InstallerPlan, topics: Sequence[str], out: TextIO, sink: Optional[TextIO]) -> int:
    """help 동사 — 주제가 없으면 1단계 글, 표의 주제면 그 세부, 아니면 주제 목록과 종료 코드 2.

    걸음을 돌리지 않고 실행 로그를 쓰지 않는다. 없는 주제의 문면은 제 sink 를 가진 부르는 쪽(시험)이면 그 sink 에,
    실 콘솔이면 표준 오류에 쓴다.
    """
    assert plan.topic_details is not None
    if not topics:
        out.write(plan.usage())
        return 0
    if len(topics) == 1:
        try:
            out.write(plan.topic_details(topics[0]))
            return 0
        except ValueError as unknown:
            (sink or sys.stderr).write(f"{unknown}\n")
            logger.info("help refused — topic=%s why=unknown_topic", topics[0])
            return 2
    (sink or sys.stderr).write("help takes one topic: python -m lninstaller help <topic>\n")
    return 2


def run_installer(
    plan: InstallerPlan,
    argv: Optional[Sequence[str]] = None,
    sink: Optional[TextIO] = None,
    home: Optional[Path] = None,
    cwd: Optional[Path] = None,
    scripts: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
    platform: Optional[str] = None,
    seams: Optional[Mapping[str, Any]] = None,
    run_log_directory: Optional[Path] = None,
) -> int:
    """엔트리 — 성공 0, 실패 1, 사용법 2.

    ``run_log_directory`` 는 실행 로그의 자리다 — 주지 않으면 실행 영역의 ``logs/installer`` 이고, 제
    sink 를 가진 부르는 쪽은 ``home`` 을 줄 때만 그 home 의 실행 영역을 쓰고 아니면 로그를 두지 않는다(첫 줄과 끝
    줄이 그렇게 말한다). ``seams`` 는 걸음이 닿는 바깥의 대역(이름 → 대역)이다 — 제 sink 를 가진 부르는 쪽(시험)이
    대역을 주지 않으면 그 걸음은 거절하는 대역을 쓴다.

    ``home``·``cwd``·``scripts``·``environ`` 은 시험이 실 환경을 오염시키지 않도록 열어 둔 자리다(기본은 프로세스가
    서 있는 실제 자리 — ``scripts`` 는 이 인터프리터의 스크립트 디렉터리로, launcher 들이 거기 선다). ``environ`` 은
    이 경계가 환경을 읽는 한 번이다.
    """
    arguments = sys.argv[1:] if argv is None else list(argv)
    if sink is None:
        reconfigure_stdio_utf8()  # 실 콘솔만 — 시험의 sink 는 건드리지 않는다.
    out = sink or sys.stdout
    if arguments and arguments[0] in plan.delegates:
        # 대행은 그 CLI 의 출력과 종료 코드를 그대로 낸다 — 구획도 실행 로그도 두르지 않는다.
        logger.info("delegated — verb=%s argc=%d", arguments[0], len(arguments) - 1)
        return plan.delegates[arguments[0]](arguments[1:], out)
    if plan.topic_details is not None and arguments[:1] == [HELP_VERB]:
        return _help(plan, arguments[1:], out, sink)
    if "--help" in arguments or "-h" in arguments:
        out.write(plan.usage())
        return 0
    try:
        parsed = parse_arguments(arguments, accepted=plan.accepted, project_layer=plan.project_layer is not None,
                                 usage=plan.usage)
    except UsageError as wrong:
        out.write(str(wrong))
        return 2
    locations = InstallerLocations.from_runtime()
    run_log = _run_log(parsed.layer, sink=sink, home=home, environ=environ, directory=run_log_directory)
    stream = ProgressStream(out, run_log)
    stream.open(plan.global_title if parsed.layer == GLOBAL_LAYER else plan.project_title)
    with stream.active():
        try:
            registry_directory = _registry_directory(sink=sink, home=home, environ=environ)
            if parsed.layer == GLOBAL_LAYER:
                run = GlobalRun(
                    stream=stream, locations=locations, home=home or Path.home(),
                    scripts=scripts or default_launcher_directory(),
                    environ=process_environment() if environ is None else environ, arguments=parsed,
                    stamp=time.strftime(BACKUP_STAMP_FORMAT), platform=sys.platform if platform is None else platform,
                    under_test=sink is not None, registry_directory=registry_directory, seams=dict(seams or {}))
                return run_global_steps(run, plan.global_steps, plan.manual(locations))
            assert plan.project_layer is not None
            # 프로젝트 층도 걸음마다 제 실패를 가둔다 — 넓은 except 는 두지 않는다.
            return plan.project_layer(stream, locations, cwd or Path.cwd(), parsed.choice, parsed.store_given,
                                      registry_directory=registry_directory, registry_answer=parsed.registry_answer,
                                      stage_names=parsed.stage_names, template=parsed.template)
        except (KeyboardInterrupt, Exception) as raised:
            # 끊긴 실행도 그때까지의 줄과 중단 한 줄을 남긴다 — 예외는 삼키지 않는다.
            stream.interrupted(raised)
            raise


def _registry_directory(
    *, sink: Optional[TextIO], home: Optional[Path], environ: Optional[Mapping[str, str]]
) -> Optional[Path]:
    """등록부의 자리 — 실행 영역의 뿌리. 제 sink 를 가진 부르는 쪽(시험)이 home 을 주지 않으면 None.

    실행 영역을 풀 수 없으면 None 이고 그 사유를 error 로그에 남긴다 — 걸음은 «등록하지 않음»을 줄에 적는다.
    """
    from lnportableio.local_paths import runtime_area

    if sink is not None and home is None:
        return None
    source = environ if environ is not None else ({} if sink is not None else process_environment())
    try:
        return runtime_area(source, home or Path.home()).root
    except ValueError as refused:
        logger.error("project registry has no place — %s why=registry_place_refused", refused)
        return None


def _run_log(layer: str, *, sink: Optional[TextIO], home: Optional[Path], environ: Optional[Mapping[str, str]],
             directory: Optional[Path]) -> RunLog:
    """이 실행의 로그 파일 — 자리는 *directory*, 아니면 실행 영역의 ``logs/installer``.

    제 sink 를 가진 부르는 쪽(시험)이 *directory* 도 *home* 도 주지 않으면 로그를 두지 않고 그 사실을 첫 줄과 끝 줄이
    말한다 — 시험이 실제 실행 영역에 쓰지 않게. *home* 만 주면 그 home 의 실행 영역(*environ*, 없으면 빈 환경)을 쓴다.
    """
    from lnportableio.local_paths import runtime_area

    if directory is None:
        if sink is not None and home is None:
            return no_run_log()
        source = environ if environ is not None else ({} if sink is not None else process_environment())
        try:
            directory = installer_log_directory(runtime_area(source, home or Path.home()).root)
        except ValueError as refused:
            logger.error("installer run log has no place — %s why=log_place_refused", refused)
            return RunLog(None, None, Problem.warning(
                "installer run log — this run was not written to a file",
                cause=f"the runtime area could not be resolved — {refused}",
                action="this terminal output is the only record of this run; fix the variable the cause names, "
                       "then run the installer again"))
    return open_run_log(directory, layer)


def module_usage(module: str, title: str, accepted: Sequence[str], whole: str) -> Callable[[], str]:
    """The usage of one module's installer — what it does, the arguments it takes, and the whole installation."""
    def text() -> str:
        names = "".join(f" [{name}]" for name in accepted)
        return (f"{title}\n\nusage: python -m {module}{names}\n\n"
                f"This runs only this module's part of the global tools. The whole installation, every module's part "
                f"in its order, is: python -m {whole}\n")
    return text


__all__ = [
    "BACKUP_STAMP_FORMAT",
    "FOLLOW_UP",
    "GLOBAL_LAYER",
    "GlobalRun",
    "GlobalStep",
    "InstallerArguments",
    "InstallerPlan",
    "LinesOutcome",
    "PROJECT_LAYER",
    "ProjectLayer",
    "StepResult",
    "UsageError",
    "contained",
    "finish",
    "module_usage",
    "parse_arguments",
    "progress_lines",
    "raised_outcome",
    "reported",
    "run_global_steps",
    "run_installer",
]
