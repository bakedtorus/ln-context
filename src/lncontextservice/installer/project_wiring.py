"""project_wiring — 프로젝트 하나의 자리 셋: 저장소 · 무시 규칙 · 온보딩 다리.

★**전역 배선에는 저장소를 가리키는 칸이 없다**(:meth:`~lncontextservice.installer.
wiring_intent.WiringIntent.environment`) — 그래서 프로젝트 층이 하는 일은 서버가
**발견할 수 있는 자리**를 만드는 것이 전부다. 그 자리가 생기는 순간 이미 선 전역 배선이 그대로
이 프로젝트를 먹인다.

★**무시 규칙은 저장소 안에 산다**: ``.ln_context/.gitignore`` 가 «전부 무시하되
도메인 정의는 추적»을 스스로 말하면, 프로젝트 루트의 ``.gitignore``
에 줄을 더할 일이 아예 없다 — 남의 파일에 손대지 않는 것이 이 층의 규율이다
(설치기가 프로젝트마다 루트 무시 파일을 고치면 그 diff의 주인이 사라진다).
**자기 자신은 추적하지 않는다**: 옛 정본은 ``.gitignore`` 를
추적하게 두어 git 이 워크트리·clone 마다 ``.ln_context/`` 껍데기를 실어 날랐고,
디렉터리 존재만 보던 발견이 그 껍데기를 저장소로 열었다. 이미 선
``.gitignore`` 는 사람의 것이라 고치지 않는다 — 껍데기는 이제 발견이 지나친다.

★**«여기에 저장소를 둔다»는 파일 하나가 말한다**: DB 는 첫
세션이 열 때 생기므로 그 전의 ``.ln_context/`` 는 비어 있고, 빈 디렉터리는 git 이
실어 나른 껍데기와 구별되지 않는다. 신규 로컬 초기화는 정확한 형식의
``local-store.json`` 을 원자적으로 두어 그 의사를 남긴다 — 절대경로도 정체성도
아니라 «지연 생성 전의 초기화 의사»라 경로를 옮겨도 유효하고, 무시 규칙이 git
에서 뺀다. 표식이 추적되거나 추적 가능하면 이 층은 완료를 보고하지 않는다:
추적된 표식은 다음 워크트리에서 다시 껍데기를 저장소로 만든다.

★**옛 이름의 백업 디렉터리는 이관한다**: 산출 자리의 이름이
``db_export`` 에서 :data:`~lncontextservice.surface.archive_surface.
EXPORT_DIRECTORY_NAME` 로 갈렸고, 옛 코드로 도는 서버가 아직 그 이름으로 쓰는
자리가 있다. 새 코드는 그것을 알아보지 않으므로 남겨 두면 **갱신되지 않는 사본**이
git에 남는다 — 프로젝트 명령이 그 자리를 옮긴다. 추적 중이면 ``git mv`` 로 옮겨
이력이 이어지고, 아니면 그냥 이름을 바꾼다. **둘 다 있으면 손대지 않는다**: 어느
쪽이 최신인지 아는 것은 사람뿐이라, 합치는 판단을 설치기가 대신하면 백업 하나가
조용히 사라진다.

★**온보딩 다리는 표지로 멱등이다**: ``CLAUDE.md``·``AGENTS.md`` 는 사람과 다른
도구의 것이라 **한 글자도 안 고친다.** 예외는 설치기가 쓴 정확한 옛 블록 하나뿐이고,
그것만 새 정본 다리로 이행한다. 정형구 표지 한 줄이 있으면 그 밖에는 무동작,
없으면 말미에 블록 하나를 붙인다. 내용을 통째로 싣지 않고 정본의 절대경로를
가리키는 이유도 같다 — 사본은 낡고, 낡은 사본은 정본과 다른 것을 시킨다.
"""

from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Callable, List, Optional, Tuple, TypeVar

from lninstallbase.locations import (
    ONBOARDING_SKILL_RELATIVE,
    SOURCE_ROOT_NAME,
    InstallerLocations,
)
from lninstallbase import progress
from lninstallbase.child_process import ChildTimedOut, run_child
from lninstallbase.problem_report import Problem
from lninstallbase.installer_names import INSTALLER_MODULE, PROJECT_VERB
from lncontextservice.installer.project_registry_step import REGISTRY_STEP, project_registry_step
from lncontextservice.installer.stage_definition_step import (
    STAGE_DEFINITION_STEP_NAME,
    answer_of,
    stage_definition_outcome,
)
from lncontextservice.installer.store_label_step import STORE_LABEL_STEP, store_label_step
from lninstallbase.install_outcome import STATE_DIFFERENT, STATE_WROTE
from lninstallbase.step_failure import (
    step_failure_action,
    step_failure_cause,
    step_failure_detail,
    step_failure_why,
)
from lncontextservice.installer.wiring_intent import LAUNCHER_NAME
from lncontext.body.corpus_assembly import MEASURED_MODEL
from lncontextservice.surface.archive_surface import (
    EXPORT_DIRECTORY_NAME,
    LEGACY_EXPORT_DIRECTORY_NAME,
)
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, canonical_path, discover_store
from lncontext.store.store_qualification import (
    LOCAL_STORE_MARKER_NAME,
    marker_document_text,
    qualify_store_directory,
)
from lncontext.store.store_redirect import redirect_document_text, redirect_path_text
from lnportableio.exclusive_file import create_text_exclusively
from lnportableio.git_checkout import GIT_TIMEOUT_SECONDS
from lnportableio.preserved_text import CRLF, LF, line_ending_of, read_exact, write_exact
from lnportableio.replacing_file import DURABILITY_NONE, MODE_FROM_UMASK, replace_text
from lnportableio.text_file import read_text, write_text

logger = logging.getLogger(__name__)

_Produced = TypeVar("_Produced")

GITIGNORE_NAME = ".gitignore"

# git 한 번의 시한 — 읽기 전용 질의는 짧게, 백업 디렉터리의 git mv 는 큰 디렉터리를 옮기므로 길게.
GIT_QUERY_TIMEOUT_SECONDS = GIT_TIMEOUT_SECONDS
GIT_MOVE_TIMEOUT_SECONDS = 120.0

# 저장소 안의 무시 규칙 — 셋뿐이다: 전부 무시 · 도메인 정의는 추적 · 나도 추적.
# 도메인 정의가 추적되는 이유는 그것이 그 저장소의 **층 어휘 정본**이라 코드와
# 함께 이력이 남아야 하기 때문이다(DB 본체는 텍스트 반출로 따로 남는다).
# 정본 무시 규칙 — 자기 자신과 로컬 표식은 «전부 무시»에 남는다.
GITIGNORE_BODY = "*\n!domain.json\n"

# 이관 걸음의 이름과 문장들 — 출력·보고의 note·시험이 같은 값을 읽는다.
# 프로젝트 자리의 걸음 이름 — 줄의 머리이자, 걸음이 예외를 내면 «<이름> failed», 앞 걸음 실패로 돌지 않으면
# «[skipped] <이름> — <앞 걸음> failed»의 자리다.
STORE_DIRECTORY_STEP = f"{STORE_DIRECTORY_NAME}/"
GITIGNORE_STEP = f"{STORE_DIRECTORY_NAME}/{GITIGNORE_NAME}"
LOCAL_STORE_MARKER_STEP = f"{STORE_DIRECTORY_NAME}/{LOCAL_STORE_MARKER_NAME}"
MARKER_UNTRACKED_STEP = f"{LOCAL_STORE_MARKER_STEP} untracked"
CHECKOUT_JUDGEMENT_STEP = "ln-context checkout judgement"
BRIDGE_TARGETS_STEP = "bridge targets check"

LEGACY_BACKUP_STEP = (
    f"{LEGACY_EXPORT_DIRECTORY_NAME}/ -> {EXPORT_DIRECTORY_NAME}/"
)
LEGACY_BACKUP_ABSENT = "no legacy backup directory"
LEGACY_BACKUP_CONFLICT = (
    f"both {LEGACY_EXPORT_DIRECTORY_NAME}/ and {EXPORT_DIRECTORY_NAME}/ "
    f"exist — delete or merge {LEGACY_EXPORT_DIRECTORY_NAME}/ by hand; the "
    f"export tool writes only {EXPORT_DIRECTORY_NAME}/"
)

# 온보딩 다리의 정형구 표지 — 멱등의 유일한 기준이다.
ONBOARDING_SENTINEL = "<!-- ln-context-onboarding -->"

# 다리를 놓을 자리들 — CC와 Codex가 각각 세션 시작에 읽는 파일.
ONBOARDING_TARGETS: Tuple[str, ...] = ("CLAUDE.md", "AGENTS.md")

# ★**이 문면은 디스크에 적히는 파일의 내용이지 인터페이스 응답이 아니다** —
# 문면 카탈로그(:mod:`lncontext.interface_text`)가 지는 것은 도구 설명·세션 주입
# 산문·접기 표식뿐이라, 설치기가 **생성하는** 이 블록은 그것을 쓰는 자리에 그대로
# 산다. 재실행이 이미 쓴 블록을 글자 단위로 대조하는 원본이기도 하다.
INSTALL_COMMANDS = "Set `PYTHONPATH` to `{source_root}` for both commands. Run `<python> -m {installer_module}` (global layer: server registration, the `{launcher}` launcher, in-place upgrade of its own older entries), then run `<python> -m {installer_module} {project_verb}` from this project directory with the same Python and PYTHONPATH."

# Where the block says the embedding address stands.
EMBED_ADDRESS = ("`embed_host` address the global layer wrote into `search_settings.json` in this machine's profile home "
                 "(default `http://localhost:11434`)")

ONBOARDING_BLOCK = """{sentinel}
## ln-context operating onboarding

The progress record of this project lives primarily in the `{store_directory}/` store, and the only way to read and write it is the ln-context surface the host provides. Document files and memories are indexes only, so never imagine the progress state from them alone.

- **The automatically supplied coordinates are not the current request** — consult them only when a request relates to them, and never mention them or start work on them in response to a greeting or small talk.
- **Canonical plugin manual skill**: `{skill_path}` — read it first in every session. Reading is unconditional; calling the record tools depends on the current request.
- **What belongs in each stage**: `{references_path}` — the skill carries how to call the tools; these topic files carry what goes in a node, in which stage, and how to change one. Open the one you need before writing.
- **The stage vocabulary and the transition table are carried by the tool descriptions** — read them and follow them.
- **When the user asks to wire ln-context (in any language), or a hook fails with `{launcher}` "not recognized" / "not found", you do the wiring — the user makes no technical decision.** **You run the installer yourself.** ln-context source: `{source_root}` (if that path does not exist on this machine, ask the user where the ln-context folder is). Pick a real Python 3.11+ (on Windows not the Store stub). {install_commands} Read the errors section at the end of its output (the run log named on its first line holds the same text): each `[different]`, `[failed]` and `WARNING` line with its `cause:` and `action:` lines, and do what the action says; `[different]` is a value the user set — leave it and say what differs. **Never ask the user to run the installer or to copy its output** — if the user ran it, read the run log it names yourself. Search needs ollama with `{embed_model}` at the {embed_address}: check `GET <address>/api/tags`, and when the address is this machine and nothing answers, install ollama (ask the user once before installing software), start it and `ollama pull {embed_model}`; when it is another machine, say that machine must run it. Finish by asking the user to quit the agent, open a new terminal and start it from there — restarting inside the same terminal keeps the old PATH (an agent launched from a menu needs one sign-out and sign-in instead). If hooks still cannot find `{launcher}` in that new session, its PATH lacks the launcher directory the global layer printed: repeat that step; do not move the launcher or edit the project.
"""


@dataclass(frozen=True)
class ProjectStep:
    """프로젝트 층의 한 걸음 — 무엇을 · 했나 안 했나."""

    what: str
    acted: bool
    detail: str = ""
    # 한 일이 완료로 서지 못했다 — 파일은 보존한 채 사람이 바로잡을 조건을 말한다.
    failed: bool = False
    # 기대는 앞 걸음이 실패해 돌지 않았다 — detail 이 그 앞 걸음을 말한다.
    skipped: bool = False
    # 실패한 걸음의 원인과 조치 — 실패면 둘 다 있어야 한다.
    cause: str = ""
    action: str = ""
    # 실패가 아니라 사람이 정할 갈림이다 — 오류 구획에 [different] 로 선다.
    differs: bool = False
    # 실행 끝 매뉴얼 구획에 실을 줄 — 저장소의 stage 설명 묶음 같은 것.
    manual_lines: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.failed:
            self.problem()  # 원인·조치가 비면 여기서 거절된다

    def problem(self) -> Problem:
        """실패한 걸음의 [failed](갈림이면 [different]) — 설치기의 오류 구획에 선다."""
        subject = f"{self.what} — {self.detail}" if self.detail else self.what
        if self.differs:
            return Problem.different(subject, cause=self.cause, action=self.action)
        return Problem.failed(subject, cause=self.cause, action=self.action)

    def progress_line(self) -> str:
        """The step's one progress line — its result line, or the mark line of its [failed]."""
        return self.problem().lines()[0] if self.failed else self.line()

    def line(self) -> str:
        head = (
            "[skipped]" if self.skipped
            else "[created]" if self.acted
            else "[no change]"
        )
        if not self.detail:
            return f"{head} {self.what}"
        return f"{head} {self.what} — {self.detail}"


@dataclass(frozen=True)
class ProjectReport:
    """프로젝트 하나의 결과 — 한 일과 안 한 일이 갈려 있다."""

    root: str
    steps: Tuple[ProjectStep, ...]
    notes: Tuple[str, ...] = ()

    def acted(self) -> bool:
        return any(step.acted for step in self.steps)

    def failed(self) -> bool:
        return any(step.failed for step in self.steps)

    def lines(self) -> Tuple[str, ...]:
        """결과 구획의 줄 — 실패한 걸음은 여기 없고 :meth:`problems` 가 오류 구획에 싣는다."""
        return (
            (f"project site — {self.root}",)
            + tuple(f"  {step.line()}" for step in self.steps if not step.failed)
            + tuple(f"  ★{note}" for note in self.notes)
        )

    def problems(self) -> Tuple[Problem, ...]:
        return tuple(step.problem() for step in self.steps if step.failed)


def onboarding_block(
    skill_path: str, references_path: str, source_root: str = "",
) -> str:
    """말미에 붙는 블록 — 표지 한 줄 + 정본 둘로 가는 다리.

    담는 것은 넷뿐이다: 기록의 1차 자리가 어디인가 · 자동 좌표의 화행 경계 ·
    정본 스킬이 어디 있는가 · 층별 규격이 어디 있는가. 그 이상을 적으면 여기가
    두 번째 설명서가 되고, 둘 중 하나는 반드시 낡는다.

    ★**다리가 둘인 이유**: 스킬은 «어떻게 부르나»를 지고 사용 매뉴얼은 «어느
    stage 에 무엇을 담나»를 진다. 하나만 걸려 있던 동안 프로젝트의 에이전트는
    뒤엣것을 받을 길이 없었다.
    """
    source_root = source_root or _source_root_of_skill(skill_path)
    return ONBOARDING_BLOCK.format(
        embed_model=MEASURED_MODEL,
        embed_address=EMBED_ADDRESS,
        install_commands=INSTALL_COMMANDS.format(source_root=source_root, installer_module=INSTALLER_MODULE,
                                                 project_verb=PROJECT_VERB, launcher=LAUNCHER_NAME),
        sentinel=ONBOARDING_SENTINEL,
        store_directory=STORE_DIRECTORY_NAME,
        skill_path=skill_path,
        references_path=references_path,
        launcher=LAUNCHER_NAME,
        source_root=source_root,
    )


def _recorded_path(value: str) -> PurePath:
    # The previous writer can be on the other side of a Windows/POSIX checkout.
    return PureWindowsPath(value) if "\\" in value else PurePosixPath(value)


def _source_root_of_skill(skill_path: str) -> str:
    """The source root a skill path stands in — the skill's relative place taken off its end."""
    return str(_recorded_path(skill_path).parents[len(ONBOARDING_SKILL_RELATIVE.parts) - 1])



def install_project(
    root: Path, locations: InstallerLocations, make_store: bool, redirect_to: Optional[Path] = None,
    *, registry_directory: Optional[Path] = None, registry_answer: Optional[str] = None,
    stage_names: Optional[str] = None, template: Optional[str] = None,
) -> ProjectReport:
    """프로젝트 자리를 멱등으로 세운다 — 두 번째 실행은 전부 무동작이다.

    *make_store* 가 거짓이면 저장소 자리와 그 안의 무시 규칙을 세우지 않는다.
    워크트리가 본 체크아웃의 저장소를 쓰기로 한 경우이고, 그 판단은 이 모듈이
    아니라 :mod:`~lncontextservice.installer.worktree_choice` 가 진다. 온보딩 다리는
    그때도 선다 — 세션이 열리는 자리는 여기이기 때문이다.

    *redirect_to* 가 있으면 저장소 자리 걸음이 그 저장소를 가리키는 redirect file 을 쓴다
    (``--use-store``) — 쓸지 말지는 :mod:`~lncontextservice.installer.use_store` 가 이미 판정했다.

    걸음마다 제 실패를 가둔다: 한 걸음의 예외는 그 걸음의 [failed] 줄이 되고 다음 걸음이 돈다.
    저장소 자리가 서지 않으면 그 안의 무시 규칙·표식·비추적 확인은 돌지 않고 skipped 이고, 표식을 두다 예외가
    나면 비추적 확인이 skipped 이며, 체크아웃 판별이 예외를 내면 두 지침 파일의 다리가 skipped 다.
    """
    steps: List[ProjectStep] = []

    def add(*added: ProjectStep) -> None:
        # 걸음이 끝나는 그 자리에서 그 줄을 진행 줄로 낸다.
        for step in added:
            steps.append(step)
            progress.step_ended((step.progress_line(),))
            if step.acted:
                progress.wrote(step.what)  # 쓴 걸음의 기록 — 거절의 끝 줄이 읽는다

    store, store_raised = _contained_step(
        STORE_DIRECTORY_STEP, lambda: _store_directory(root, make_store, redirect_to)
    )
    add(store)
    if store_raised:
        add(_skipped(GITIGNORE_STEP, STORE_DIRECTORY_STEP))
        if make_store:
            add(_skipped(LOCAL_STORE_MARKER_STEP, STORE_DIRECTORY_STEP))
            add(_skipped(MARKER_UNTRACKED_STEP, STORE_DIRECTORY_STEP))
    else:
        # 무시 규칙은 «만들었는가»가 아니라 «자리가 있는가»를 따른다 — 이미 서 있는
        # 자리의 재실행에서도 그 규칙을 보고해야 멱등이 온전하다.
        if (root / STORE_DIRECTORY_NAME).is_dir():
            add(_contained_step(GITIGNORE_STEP, lambda: _gitignore(root))[0])
        elif (root / STORE_DIRECTORY_NAME).is_file():
            # redirect file 에는 그 안이 없다 — 무시 규칙은 대상 저장소의 자리가 진다.
            add(ProjectStep(GITIGNORE_STEP, False, f"not written — {STORE_DIRECTORY_NAME} is a redirect file"))
        marker_raised = False
        if make_store:
            # 신규 로컬 초기화만 표식을 둔다 — 기존 DB의 재설치는 표식을
            # 요구하지도 더하지도 않는다.
            marker, marker_raised = _contained_step(LOCAL_STORE_MARKER_STEP, lambda: _local_store_marker(root))
            add(marker)
        if marker_raised:
            add(_skipped(MARKER_UNTRACKED_STEP, LOCAL_STORE_MARKER_STEP))
        elif (root / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME).exists():
            # 표식이 서 있는 한 재실행마다 비추적 조건을 다시 본다 — 사람의 규칙이
            # 뒤에 바뀌어 표식이 추적되기 시작한 것도 완료가 아니다.
            add(_contained_step(MARKER_UNTRACKED_STEP, lambda: _marker_untracked(root))[0])
        # 이름 걸음은 발견이 이 자리의 저장소를 찾을 때 돈다 — ``.ln_context`` 가 디렉터리인가가 아니라,
        # redirect file 자리와 본체의 저장소를 쓰는 워크트리도 그 저장소에 닿는다. 이름이 없을 때만 굳힌다.
        store_found, discovery_failure = _attempt(STORE_LABEL_STEP, lambda: discover_store(root).found())
        if discovery_failure is not None:
            add(discovery_failure)
        elif store_found:
            # 이름으로 stage 를 적던 저장소를 먼저 옮긴다 — 옮기기 전에는 이름 걸음도 그 저장소를 열지 못한다.
            stages, stages_raised = _contained_step(STAGE_DEFINITION_STEP_NAME, lambda: _stage_definition(root, stage_names, template))
            add(stages)
            if stages_raised or stages.failed:
                add(_skipped(STORE_LABEL_STEP, STAGE_DEFINITION_STEP_NAME))
            else:
                add(_contained_step(STORE_LABEL_STEP, lambda: _store_label(root))[0])
        # 이름 뒤에 등록부 — 걸음이 발견을 스스로 다시 부르고, 저장소를 찾지 못한 자리에서도 판 1
        # 등록부를 먼저 옮겨 쓴 뒤 «등록하지 않음»을 줄에 적는다. 자리가 없는 부르는 쪽(시험)은 등록하지 않음을 적는다.
        add(_contained_step(REGISTRY_STEP, lambda: _registry(root, registry_directory, registry_answer))[0])
    migration = _contained_step(LEGACY_BACKUP_STEP, lambda: _legacy_backup_directory(root))[0]
    add(migration)
    is_checkout, judgement_failure = _attempt(
        CHECKOUT_JUDGEMENT_STEP, lambda: _is_the_lncontext_checkout(root, locations)
    )
    if judgement_failure is not None:
        add(judgement_failure)
        add(*(_skipped(name, CHECKOUT_JUDGEMENT_STEP) for name in ONBOARDING_TARGETS))
    elif is_checkout:
        # ln-context 체크아웃 자신의 지침 파일이 곧 매뉴얼이다 — 거기에 다리를
        # 붙이면 사람이 매번 되돌린다.
        add(*(
            ProjectStep(
                name, False,
                "not touched — this is the ln-context checkout itself, whose "
                "own instructions file is the manual",
            )
            for name in ONBOARDING_TARGETS
        ))
    else:
        for name in ONBOARDING_TARGETS:
            add(_contained_step(name, _bridge_step(root / name, locations))[0])
    notes, notes_failure = _attempt(BRIDGE_TARGETS_STEP, lambda: _notes(locations))
    if notes_failure is not None:
        add(notes_failure)
    return ProjectReport(
        root=str(root),
        steps=tuple(steps),
        notes=(notes or ()) + _migration_notes(migration),
    )


def _attempt(what: str, produce: Callable[[], _Produced]) -> Tuple[Optional[_Produced], Optional[ProjectStep]]:
    """걸음 하나를 가둔다 — (만든 값, None), 예외를 냈으면 (None, 그 걸음의 [failed]).

    설정 파일을 풀지 못한 것만 «the config could not be read»를 싣고, 그 밖은 종류와 문면이다
    (:func:`~lninstallbase.step_failure.step_failure_detail`). traceback 은 error 로그에 남는다.
    KeyboardInterrupt 같은 Exception 밖의 것은 가두지 않는다.
    """
    progress.step_began(what)
    try:
        return produce(), None
    except Exception as raised:
        logger.error("project layer failed — layer=%s kind=%s why=%s", what, type(raised).__name__,
                     step_failure_why(raised), exc_info=True)
        return None, ProjectStep(
            f"{what} failed", False, step_failure_detail(raised), failed=True,
            cause=step_failure_cause(what, raised),
            action=step_failure_action(raised, "read the traceback in the run log and fix what it names, then run "
                                               "the project command again"))


def _contained_step(what: str, produce: Callable[[], ProjectStep]) -> Tuple[ProjectStep, bool]:
    """걸음 하나의 줄과 «예외를 냈는가» — 뒤 걸음이 그것에 기대는지 고르는 자리가 둘째 칸을 읽는다."""
    step, failure = _attempt(what, produce)
    if failure is not None:
        return failure, True
    assert step is not None  # _attempt 는 값과 실패 가운데 정확히 하나를 돌려준다.
    return step, False


def _bridge_step(path: Path, locations: InstallerLocations) -> Callable[[], ProjectStep]:
    """지침 파일 하나에 다리를 세우는 걸음 — 블록을 짓는 것까지 그 걸음 안이다."""
    return lambda: _onboarding(path, onboarding_block(locations.onboarding_skill(), locations.skill_references()))


def _skipped(what: str, earlier: str) -> ProjectStep:
    """앞 걸음 *earlier* 가 실패해 돌지 않은 걸음 — «[skipped] <걸음> — <앞 걸음> failed»."""
    return ProjectStep(what, False, f"{earlier} failed", skipped=True)


# ------------------------------------------------------------------ 걸음


def _is_the_lncontext_checkout(root: Path, locations: InstallerLocations) -> bool:
    """이 프로젝트가 ln-context 체크아웃인가 — root 의 src 옆 선언이 이 패키지를 이름한다.

    설치기를 돌린 체크아웃과 같은 자리인지는 묻지 않는다. 지침 파일이 곧
    매뉴얼이라는 이유는 배포 체크아웃의 설치기로 개발 worktree 에
    프로젝트 층을 돌린 경우에도 그대로 서기 때문이다. 판별 기준은
    :meth:`InstallerLocations.is_source_checkout` 한 벌을 root 에 적용한 것이다.
    """
    candidate = replace(locations, source_root=str(root / SOURCE_ROOT_NAME))
    return candidate.is_source_checkout()


def _store_directory(root: Path, make: bool, redirect_to: Optional[Path] = None) -> ProjectStep:
    directory = root / STORE_DIRECTORY_NAME
    what = STORE_DIRECTORY_STEP
    if redirect_to is not None and not directory.exists():
        return _write_redirect(directory, redirect_to)
    if directory.is_file():
        # redirect file — 그것이 가리키는 저장소를 정규 경로로 말할 뿐 손대지 않는다.
        return _standing_redirect(directory)
    if directory.is_dir():
        return ProjectStep(what, False, "already there")
    if not make:
        return ProjectStep(
            what,
            False,
            "not created — this worktree uses the main checkout's store",
        )
    directory.mkdir(parents=True)
    return ProjectStep(what, True, str(directory))


def _write_redirect(site: Path, target: Path) -> ProjectStep:
    """*site* 에 *target* 을 가리키는 redirect file 하나 — 상대 경로로, 그 자리에 배타적으로 신규 생성한다.

    상대 경로의 기준은 발견이 읽는 기준과 같은 정규 경로다 — 링크·junction 을 지나 들어온 자리에서도 쓴 경로와
    읽는 경로가 같은 대상으로 풀린다).

    배타 생성은 lnportableio 가 진다: 생성 전 인코딩, O_EXCL 생성·쓰기·닫기, descriptor 를
    쥔 뒤 실패의 거두기. 신호는 막지 않는다 — 생성 호출 언저리에서 끊겨 남는 빈 file 은 SIGKILL 과 같은 대가이고,
    발견이 크게 멈춘다. 여기는 그 자리가 이미 차 있을 때의 정책만 진다 — 무엇이든 서 있으면 덮지
    않고, 이 걸음은 쓰지 않았다(acted 가 거짓)는 것이 거두기의 근거다.
    """
    body = redirect_document_text(redirect_path_text(canonical_path(site.parent), target))
    if not create_text_exclusively(site, body):
        logger.warning("redirect not written — %s already stands why=redirect_site_taken", site)
        return (_standing_redirect(site) if site.is_file()
                else ProjectStep(STORE_DIRECTORY_STEP, False, "already there"))
    return ProjectStep(STORE_DIRECTORY_STEP, True, f"a redirect file — to {target}")


def _standing_redirect(site: Path) -> ProjectStep:
    """이미 선 redirect file 의 걸음 줄 — 대상은 정규 경로로 말한다."""
    reached = qualify_store_directory(site)
    return ProjectStep(STORE_DIRECTORY_STEP, False, f"a redirect file — to {canonical_path(reached.directory)}")


def _stage_definition(root: Path, stage_names: Optional[str], template: Optional[str] = None) -> ProjectStep:
    """«stage definition» 걸음 — 본문은 :mod:`~lncontextservice.installer.stage_definition_step` 이 진다."""
    resolution = discover_store(root)
    if resolution.directory is None:
        return ProjectStep(STAGE_DEFINITION_STEP_NAME, False, "no store directory here")
    outcome = stage_definition_outcome(Path(resolution.directory), answer_of(stage_names), template)
    stopped = outcome.failed or outcome.state == STATE_DIFFERENT
    return ProjectStep(
        STAGE_DEFINITION_STEP_NAME, outcome.state == STATE_WROTE, outcome.why, failed=stopped, cause=outcome.cause,
        action=outcome.action, differs=outcome.state == STATE_DIFFERENT, manual_lines=outcome.manual_lines,
    )


def _store_label(root: Path) -> ProjectStep:
    """«store label» 걸음 — 본문은 :mod:`~lncontextservice.installer.store_label_step` 이 지고 여기는 줄로 옮긴다."""
    result = store_label_step(root)
    return ProjectStep(STORE_LABEL_STEP, result.acted, result.detail)


def _registry(root: Path, directory: Optional[Path], answer: Optional[str]) -> ProjectStep:
    """«project registry» 걸음 — 본문은 :mod:`~lncontextservice.installer.project_registry_step` 이 진다."""
    if directory is None:
        return ProjectStep(REGISTRY_STEP, False, "not registered — this run has no runtime home to hold the registry")
    result = project_registry_step(root, directory, answer)
    return ProjectStep(REGISTRY_STEP, result.acted, result.detail, failed=result.failed, cause=result.cause,
                       action=result.action, differs=result.differs)


def _gitignore(root: Path) -> ProjectStep:
    path = root / STORE_DIRECTORY_NAME / GITIGNORE_NAME
    what = GITIGNORE_STEP
    if path.exists():
        # 내용이 달라도 안 고친다 — 사람이 조정해 둔 무시 규칙의 주인은 사람이다.
        return ProjectStep(
            what, False, "already there (its content is not touched)"
        )
    write_text(path, GITIGNORE_BODY)
    return ProjectStep(
        what, True, "ignore everything · track domain.json"
    )


def _local_store_marker(root: Path) -> ProjectStep:
    """로컬 표식 하나 — 없으면 원자적으로 신규 생성, 같은 정상 표식이면 무동작.

    다른 내용이 서 있으면 덮지 않는다: 그 파일이 무엇을 뜻하는지는 발견의 자격
    판정이 답하고(형식이 틀리면 거기서 멈춘다), 설치기가 고쳐 쓰면 그 멈춤이
    조용히 사라진다.
    """
    path = root / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME
    what = LOCAL_STORE_MARKER_STEP
    body = marker_document_text()
    if path.exists():
        try:
            same = read_text(path) == body
        except OSError:
            same = False
        if same:
            return ProjectStep(what, False, "already there")
        return ProjectStep(
            what, False,
            "already there with different content — not overwritten; store "
            "discovery says what it makes of it",
            failed=True,
            cause=f"{path} holds content other than the marker this installer writes",
            action=f"ask the person what {path} is before touching it; if it is a stale marker, they remove it and "
                   "the project command runs again",
        )
    replace_text(path, body, durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)
    return ProjectStep(what, True, "marks this directory as a local store")


def _marker_untracked(root: Path) -> ProjectStep:
    """표식이 git 밖에 남는가 — 추적되거나 추적 가능하면 완료가 아니다.

    git 밖의 디렉터리나 git 을 못 돌리는 기계에서는 볼 것이 없다(무동작). 파일은
    어느 경우에도 보존한다 — 고칠 것은 표식이 아니라 그것을 추적하게 만든 규칙이다.
    """
    relative = LOCAL_STORE_MARKER_STEP
    what = MARKER_UNTRACKED_STEP
    inside = _git(root, "rev-parse", "--is-inside-work-tree")
    if inside is None or inside.returncode != 0 or inside.stdout.strip() != "true":
        return ProjectStep(what, False, "not a git work tree — nothing to check")
    if _is_tracked(root, relative):
        return ProjectStep(
            what, False,
            "git already tracks the marker — untrack it (git rm --cached "
            f"{relative}) and make sure {STORE_DIRECTORY_NAME}/{GITIGNORE_NAME} "
            "ignores it; a tracked marker makes every worktree and clone "
            "look like a store of its own",
            failed=True,
            cause=f"git ls-files lists {relative}",
            action=f"run git rm --cached {relative}, make {STORE_DIRECTORY_NAME}/{GITIGNORE_NAME} ignore it, then "
                   "run the project command again",
        )
    ignored = _git(root, "check-ignore", "-q", "--", relative)
    if ignored is None or ignored.returncode not in (0, 1):
        return ProjectStep(
            what, False,
            "git check-ignore could not answer — verify by hand that "
            f"{relative} is ignored",
        )
    if ignored.returncode == 1:
        return ProjectStep(
            what, False,
            f"git would track the marker — {STORE_DIRECTORY_NAME}/"
            f"{GITIGNORE_NAME} (or a rule above it) lets {LOCAL_STORE_MARKER_NAME} "
            "through; add it to the ignore rules before committing, or every "
            "worktree and clone looks like a store of its own",
            failed=True,
            cause=f"git check-ignore exits 1 for {relative}: no rule ignores it",
            action=f"add {LOCAL_STORE_MARKER_NAME} to {STORE_DIRECTORY_NAME}/{GITIGNORE_NAME} (or remove the rule "
                   "that lets it through), then run the project command again",
        )
    return ProjectStep(what, False, "ignored by git")


def _legacy_backup_directory(root: Path) -> ProjectStep:
    """옛 이름의 백업 디렉터리 하나를 지금 이름으로 옮긴다(멱등).

    옮긴 뒤에는 옛 이름이 없으므로 두 번째 실행은 «없다»로 무동작이다. 추적 중인
    디렉터리를 ``git mv`` 로 옮기는 이유는 이력이다 — 그냥 이름을 바꾸면 git이
    «전부 지우고 전부 새로 만들었다»로 읽어, 다음 커밋의 diff가 백업 전량이 된다.
    """
    legacy = root / LEGACY_EXPORT_DIRECTORY_NAME
    current = root / EXPORT_DIRECTORY_NAME
    what = LEGACY_BACKUP_STEP
    if not legacy.is_dir():
        return ProjectStep(what, False, LEGACY_BACKUP_ABSENT)
    if current.exists():
        # 합치는 판단은 사람의 것이다 — 어느 쪽이 최신인지는 여기서 모른다.
        return ProjectStep(what, False, LEGACY_BACKUP_CONFLICT)
    if not _is_tracked(root, LEGACY_EXPORT_DIRECTORY_NAME):
        legacy.rename(current)
        return ProjectStep(what, True, _moved_detail("rename"))
    failure = _git_move_failure(root)
    if failure is not None:
        # 조용한 폴백을 두지 않는다: 여기서 ``rename`` 으로 넘어가면 git이 아는
        # 사실과 디스크가 갈린 채로 «옮겼다»가 보고된다.
        return ProjectStep(what, False, failure)
    return ProjectStep(what, True, _moved_detail("git mv"))


def _moved_detail(way: str) -> str:
    """무엇을 어디로 · 어떤 방법으로 — 한 문장."""
    return (
        f"moved {LEGACY_EXPORT_DIRECTORY_NAME}/ -> "
        f"{EXPORT_DIRECTORY_NAME}/ ({way})"
    )


def _is_tracked(root: Path, name: str) -> bool:
    """그 디렉터리가 git이 아는 것인가 — git이 없거나 저장소가 아니면 아니다."""
    listed = _git(root, "ls-files", "--", name)
    if listed is None or listed.returncode != 0:
        return False
    return bool(listed.stdout.strip())


def _git_move_failure(root: Path) -> Optional[str]:
    """``git mv`` 한 번 — 성공이면 ``None``, 실패면 stderr를 담은 문장."""
    moved = _git(
        root,
        "mv",
        "--",
        LEGACY_EXPORT_DIRECTORY_NAME,
        EXPORT_DIRECTORY_NAME,
        timeout_seconds=GIT_MOVE_TIMEOUT_SECONDS,
    )
    if moved is None:
        return "git mv failed: git could not be run at all"
    if moved.returncode != 0:
        return (
            f"git mv failed (exit {moved.returncode}): "
            f"{moved.stderr.strip() or '(no stderr)'}"
        )
    return None


def _git(
    root: Path, *arguments: str, timeout_seconds: float = GIT_QUERY_TIMEOUT_SECONDS,
) -> Optional[subprocess.CompletedProcess[str]]:
    """그 프로젝트에서 git 한 번 — 실행 자체가 안 되면 ``None``.

    stdin 을 닫고 시한을 두고 돈다 — 시한을 넘기면
    :class:`~lninstallbase.child_process.ChildTimedOut` 이 그 걸음의 [failed] 가 된다.
    """
    try:
        return run_child(("git", "-C", str(root), *arguments), timeout_seconds=timeout_seconds)
    except ChildTimedOut:
        raise
    except OSError:
        return None


def _onboarding_sections(body: str) -> List[str]:
    """Partition only at active marker lines, leaving Markdown examples intact."""
    sections = []
    start = offset = 0
    fence = ""
    for line in body.splitlines(keepends=True):
        text = line.rstrip("\r\n")
        bom = 1 if offset == 0 and text.startswith("\ufeff") else 0
        text = text[bom:]
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", text)
        if match:
            delimiter, info = match.groups()
            if not fence:
                fence = delimiter
            elif delimiter.startswith(fence) and not info.strip():
                fence = ""
        elif not fence and text == ONBOARDING_SENTINEL:
            sections.append(body[start:offset + bom])
            start = offset + bom
        offset += len(line)
    sections.append(body[start:])
    return sections


def _onboarding(path: Path, block: str) -> ProjectStep:
    """표지가 있으면 보존하되, 정확한 옛 생성 블록만 새 정본으로 이행한다."""
    what = path.name
    if not path.exists():
        write_text(path, block)
        return ProjectStep(what, True, "created it (one block)")
    body = read_exact(path)
    ending = line_ending_of(body.encode("utf-8"))
    segments = _onboarding_sections(body)
    if len(segments) == 1:
        separator = ending if body.endswith(LF) else ending * 2
        write_exact(path, body + separator + block.replace(LF, ending))
        return ProjectStep(what, True, "appended the onboarding block at the end")

    # Each segment starts at an exact marker line. Only consume the lines of
    # the matched template, so the person's preceding and following text keeps
    # its original bytes (including mixed line endings).
    found = False
    detail = "the onboarding marker is present; unrecognised text was preserved"
    for index in range(1, len(segments)):
        segment = segments[index]
        normalized = segment.replace(CRLF, LF)
        length = _generated_length(normalized)
        if length:
            lines = normalized[:length].count(LF)
            suffix = segment.split(LF, lines)[-1] if normalized[:length].endswith(LF) else ""
            block_ending = CRLF if segment.startswith(ONBOARDING_SENTINEL + CRLF) else LF
            replacement = "" if found else block.replace(LF, block_ending)
            segments[index] = replacement + suffix
            found = True
            detail = MIGRATED_DETAIL
    updated = "".join(segments)
    if updated == body:
        return ProjectStep(what, False, "onboarding is current" if found else detail)
    write_exact(path, updated)
    return ProjectStep(what, True, detail)


# The generated block carries the absolute path of the plugin manual skill between these two texts.
_SKILL_PATH_HEAD = "- **Canonical plugin manual skill**: `"
_SKILL_PATH_TAIL = "` — read it first in every session."
MIGRATED_DETAIL = "updated the onboarding block to the current installer location"


def _generated_length(tail: str) -> int:
    """Length of a verbatim generated block at the marker — 0 when a person edited it.

    The block names the installation it was written from. The path it carries is read back and the same builder builds
    the block again, so only a block equal letter for letter to a generated one is replaced.
    """
    path_start = tail.find(_SKILL_PATH_HEAD)
    if path_start < 0:
        return 0
    path_start += len(_SKILL_PATH_HEAD)
    path_end = tail.find(_SKILL_PATH_TAIL, path_start)
    if path_end < 0:
        return 0
    skill = tail[path_start:path_end]
    if not skill.replace("\\", "/").endswith(f"/{ONBOARDING_SKILL_RELATIVE.as_posix()}"):
        return 0
    expected = onboarding_block(skill, str(_recorded_path(skill).parent / "references"))
    if tail == expected.rstrip(LF):
        return len(tail)
    return len(expected) if tail.startswith(expected) else 0



def _notes(locations: InstallerLocations) -> Tuple[str, ...]:
    """정본이 실제로 그 자리에 있는가 — 없으면 **크게 말한다**.

    다리가 가리키는 자리가 비어 있으면 그 다리는 아무 데도 안 닿는다. 여기서
    조용히 넘어가면 그 사실은 «에이전트가 매뉴얼을 못 찾더라»로만 드러난다.
    """
    # 다리가 가리키는 정본은 셋이다 — 스킬, 배선 매뉴얼(README), 스킬 옆의 주제 파일들. 하나만 검사하면 나머지의 부재는
    # «에이전트가 매뉴얼을 못 찾더라»로만 드러난다. 자리는 InstallerLocations 가 형태로 계산하고,
    # 비었는지는 여기서 판정한다.
    expected = (
        ("plugin manual skill", Path(locations.onboarding_skill())),
        ("wiring manual", Path(locations.manual())),
    )
    missing = [(what, path) for what, path in expected if not path.is_file()]
    # 셋째 다리는 스킬 옆의 주제 파일들이다 — 하나라도 없으면 그 다리는 반쯤만 닿는다.
    missing.extend(("skill topic file", path) for path in locations.skill_topic_files() if not path.is_file())
    return tuple(
        f"warning: the {what} is not at {path}. The bridge is in place but "
        "what it points at is empty (check whether the source root moved, "
        "or whether the distribution shipped its manuals)."
        for what, path in missing
    )


def _migration_notes(step: ProjectStep) -> Tuple[str, ...]:
    """이관이 사람을 기다리는 자리는 걸음 줄 하나로 안 끝난다 — 크게 말한다.

    걸음 목록은 «했다/안 했다»의 열이라 안 한 것 하나가 그 안에 묻힌다. 사람이
    직접 합쳐야 하는 충돌은 보고의 note로 한 번 더 선다.
    """
    if step.detail == LEGACY_BACKUP_CONFLICT:
        return (LEGACY_BACKUP_CONFLICT,)
    return ()
