"""branch_diagnosis — 새 저장소를 세우기 **직전**, 이 자리의 git 브랜치를 말한다.

★**저장소는 브랜치의 것이 아니다.** ``.ln_context/`` 는 git 이 추적하지 않는
디렉터리라 checkout 을 바꿔도 그 자리에 그대로 남는다 — 기능 브랜치나 detached
HEAD 에서 «이 브랜치의 기록»이라 여기고 세운 저장소는 브랜치가 사라진 뒤에도
그 폴더에 남아 다음 사람의 기본 브랜치 작업을 먹는다. 그래서 신규 생성의 순간에
현재 브랜치와 기본 브랜치, 세우는 절대경로, 그리고 «브랜치 전용이 아니다»는
뜻을 한 번 알린다.

★**정보이지 문이 아니다.** 경고는 추가 인자·대화형 승인·실패 종료를 만들지
않는다 — 브랜치 밖에서 세우는 것이 틀린 일은 아니고, 모르고 세우는 것이 틀린
일이다. 재설치·본 저장소 공유에는 새로 세우는 것이 없으므로 말하지 않는다.

★**설치기에만 산다.** git 은 설치기의 자식 실행 함수(:func:`~lninstallbase.child_process.run_child`)로 돌고 저장소 발견·일반 도구
호출은 이 모듈을 부르지 않는다 — 발견에 PATH 와 네트워크가
끼어드는 자리를 만들지 않는다. 읽기 전용 명령 셋(``symbolic-ref``·``rev-parse``·
``for-each-ref``)을 argv 배열·cwd·짧은 timeout 으로 돌리고, fetch 도 네트워크
조회도 ``init.defaultBranch`` 추정도 하지 않으며 main·master 라는 이름만으로
기본 브랜치를 단정하지 않는다. 명령 실패는 «미확정»이지 «기본 브랜치»가 아니다.
git 조회가 시한을 넘겨도 같다 — 자식은 끝나고, 그 결과는 실패 종료가
아니라 원인(«git <인자> did not finish in <N> s»)과 조치(그 명령을 손으로 돌려
보기)를 단 «미확정» WARNING 이다.

★기능 ⊥ 진단: 이 모듈은 값 하나(:class:`BranchDiagnosis`)를 답하고
문장을 짓는다. 언제 부르는지는 설치기 CLI 가 정하고, 이 모듈을 통째로 빼도
설치는 그대로 선다.
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence, Tuple

from lninstallbase.child_process import ChildTimedOut, run_child, timed_out_action
from lnportableio.git_checkout import GIT_TIMEOUT_SECONDS as GIT_QUERY_TIMEOUT_SECONDS
from lninstallbase.problem_report import Problem
from lncontext.store.store_discovery import main_checkout_for

logger = logging.getLogger(__name__)

# git 명령 하나에 주는 시간 — 읽기 전용 참조 조회의 시한이고, 수는 git 질의의 소유 자리가 쥔다.
GIT_TIMEOUT_SECONDS = GIT_QUERY_TIMEOUT_SECONDS

# HEAD 의 상태 셋 — 브랜치 이름이 있다 · 떨어져 있다 · 알 수 없다.
HEAD_BRANCH = "branch"
HEAD_DETACHED = "detached"
HEAD_UNKNOWN = "unknown"

# 기본 브랜치의 출처 — 어디서 알아냈는가를 경고가 함께 말한다.
DEFAULT_FROM_ORIGIN_HEAD = "refs/remotes/origin/HEAD"
DEFAULT_FROM_REMOTE_HEADS = "the HEAD of every remote agrees"
DEFAULT_UNDETERMINED = "undetermined"

REMOTES_PREFIX = "refs/remotes/"
HEADS_PREFIX = "refs/heads/"


@dataclass(frozen=True)
class BranchDiagnosis:
    """세우는 자리의 브랜치 사정 — 판단하지 않고 사실만 든다."""

    inside_git: bool
    head_state: str = HEAD_UNKNOWN
    current_branch: Optional[str] = None
    default_branch: Optional[str] = None
    default_source: str = DEFAULT_UNDETERMINED
    # git 을 못 돌린 사정 — 없으면 빈 문자열.
    unavailable: str = ""
    # git 조회가 시한을 넘겼을 때의 조치 줄 — 그때만 선다. 서면 ``unavailable`` 이 원인 줄 그대로다.
    unavailable_action: str = ""

    def off_default(self) -> bool:
        """현재가 확인된 기본 브랜치와 다르거나 detached 인가."""
        if self.head_state == HEAD_DETACHED:
            return True
        if self.default_branch is None or self.current_branch is None:
            return False
        return self.current_branch != self.default_branch

    def warning_lines(self, store_directory: Path) -> Tuple[str, ...]:
        """세우기 직전에 낼 줄들 — :meth:`warnings` 의 줄을 이어 붙인 것. git 밖이면 없다."""
        return tuple(line for warning in self.warnings(store_directory) for line in warning.lines())

    def warnings(self, store_directory: Path) -> Tuple[Problem, ...]:
        """세우기 직전의 경고 — git 밖이거나 기본 브랜치 위면 없다(원인과 조치를 함께 싣는다).

        경고에 실리는 것은 넷이다: 현재 상태 · 기본 브랜치와 그 출처 · 세우는
        절대경로 · 저장소가 브랜치 전용이 아니라는 뜻. 기본 브랜치나 git 조회가
        미확정이면 그 사실 자체가 경고다.
        """
        if not self.inside_git:
            return ()
        where = str(Path(store_directory).resolve())
        belongs = "it belongs to that folder, not to a branch, and stays there after any checkout"
        action = ("nothing to undo if this folder is where the record belongs; if the person meant the record for "
                  "another branch's checkout, run the project command there instead")
        if self.unavailable_action:
            return (Problem.warning(
                f"the branch the store at {where} is created on could not be checked",
                cause=self.unavailable, action=self.unavailable_action),)
        if self.unavailable:
            return (Problem.warning(
                f"the branch the store at {where} is created on could not be checked",
                cause=f"git could not answer — {self.unavailable}; {belongs}", action=action),)
        if self.head_state == HEAD_DETACHED:
            current = "a detached HEAD (no branch)"
        elif self.current_branch is not None:
            current = f"branch {self.current_branch!r}"
        else:
            current = "an unknown HEAD"
        if self.default_branch is None:
            return (Problem.warning(
                f"the store at {where} is created on {current}, and the repository's default branch is "
                f"{DEFAULT_UNDETERMINED}",
                cause=f"no refs/remotes/<remote>/HEAD, or the remotes disagree; {belongs}", action=action),)
        if not self.off_default():
            return ()
        return (Problem.warning(
            f"the store at {where} is created on {current}, not on the default branch {self.default_branch!r} "
            f"(from {self.default_source})",
            cause=f"{belongs} — a later checkout of the default branch finds it already there", action=action),)


def diagnose_branch(root: Path) -> BranchDiagnosis:
    """*root* 의 브랜치 사정 — git 밖이면 ``inside_git=False`` 하나로 끝난다.

    현재 브랜치는 ``symbolic-ref -q HEAD`` 로 읽는다(아직 커밋이 없는 unborn
    브랜치도 이름이 나온다). 그것이 없고 ``rev-parse --verify HEAD`` 가 서면
    detached HEAD 다. 기본 브랜치는 ``refs/remotes/origin/HEAD`` 를 먼저 보고,
    없으면 다른 remote 들의 HEAD 가 가리키는 브랜치 이름이 전부 같을 때 그 값을
    쓰며, 충돌·부재는 미확정이다.
    """
    # git 안인가는 발견과 같은 부품이 답한다 — git 이 없거나 멈춘 기계에서도
    # «git 안인데 못 물었다»를 «git 밖»과 가른다(그 경우는 ``inside_git`` 이
    # 참이고 아래의 물음이 ``unavailable`` 로 접힌다).
    if main_checkout_for(root).outside_git():
        return BranchDiagnosis(inside_git=False)
    try:
        return _diagnose_inside_git(root)
    except ChildTimedOut as timed_out:
        # 시한 초과는 «미확정»이지 실패가 아니다 — 남은 조회는 돌리지 않는다.
        logger.warning("branch diagnosis git query timed out — %s; reported as undetermined, no failure exit "
                       "why=branch_git_timed_out", timed_out)
        return BranchDiagnosis(
            inside_git=True,
            unavailable=str(timed_out),
            unavailable_action=timed_out_action(timed_out),
        )
    except UnicodeDecodeError as undecodable:
        # git 의 답(stdout, 또는 실패 종료의 stderr)이 UTF-8 이 아니면 그 답으로 판정하지 않는다 — 시작 실패와 같은
        # «미확정» WARNING 이고 실패 종료를 만들지 않는다.
        logger.warning("branch diagnosis git answer is not UTF-8 — %s; reported as undetermined, no failure exit "
                       "why=branch_git_undecodable", undecodable)
        return BranchDiagnosis(
            inside_git=True,
            unavailable=f"git answered with output that is not UTF-8 ({undecodable.reason} at byte "
                        f"{undecodable.start})",
        )


def _diagnose_inside_git(root: Path) -> BranchDiagnosis:
    """git 안이라는 것이 선 *root* 의 조회 — 시한 초과는 :class:`ChildTimedOut` 으로 올린다."""
    inside = _run(root, "rev-parse", "--is-inside-work-tree")
    if inside is None:
        return BranchDiagnosis(
            inside_git=True,
            unavailable="git could not be started",
        )
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return BranchDiagnosis(
            inside_git=True,
            unavailable="git does not recognise this directory as a work tree: "
            + (inside.stderr.strip() or "(no stderr)"),
        )

    head_state, current = _current_branch(root)
    default, source = _default_branch(root)
    return BranchDiagnosis(
        inside_git=True,
        head_state=head_state,
        current_branch=current,
        default_branch=default,
        default_source=source,
    )


def _current_branch(root: Path) -> Tuple[str, Optional[str]]:
    symbolic = _run(root, "symbolic-ref", "-q", "HEAD")
    if symbolic is not None and symbolic.returncode == 0:
        ref = symbolic.stdout.strip()
        return HEAD_BRANCH, _strip_prefix(ref, HEADS_PREFIX)
    verified = _run(root, "rev-parse", "-q", "--verify", "HEAD")
    if verified is not None and verified.returncode == 0:
        return HEAD_DETACHED, None
    return HEAD_UNKNOWN, None


def _default_branch(root: Path) -> Tuple[Optional[str], str]:
    origin = _run(root, "symbolic-ref", "-q", DEFAULT_FROM_ORIGIN_HEAD)
    if origin is not None and origin.returncode == 0:
        ref = origin.stdout.strip()
        name = _remote_branch_name(ref)
        if name is not None:
            return name, DEFAULT_FROM_ORIGIN_HEAD
    listed = _run(
        root,
        "for-each-ref",
        "--format=%(refname) %(symref)",
        f"{REMOTES_PREFIX}*/HEAD",
    )
    if listed is None or listed.returncode != 0:
        return None, DEFAULT_UNDETERMINED
    names = set()
    for line in listed.stdout.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        name = _remote_branch_name(parts[1])
        if name is not None:
            names.add(name)
    if len(names) == 1:
        return names.pop(), DEFAULT_FROM_REMOTE_HEADS
    return None, DEFAULT_UNDETERMINED


def _remote_branch_name(ref: str) -> Optional[str]:
    """``refs/remotes/<remote>/<branch>`` → ``<branch>``; 그 꼴이 아니면 ``None``."""
    if not ref.startswith(REMOTES_PREFIX):
        return None
    rest = ref[len(REMOTES_PREFIX):]
    if "/" not in rest:
        return None
    _, branch = rest.split("/", 1)
    return branch or None


def _strip_prefix(ref: str, prefix: str) -> str:
    return ref[len(prefix):] if ref.startswith(prefix) else ref


def _run(root: Path, *arguments: str) -> Optional[subprocess.CompletedProcess[str]]:
    """git 한 번 — argv 배열 · cwd · timeout · 닫힌 stdin. 실행 자체가 안 되면 ``None``.

    시한을 넘기면 :class:`~lninstallbase.child_process.ChildTimedOut` 을 올린다 — :func:`diagnose_branch` 가
    그것을 원인·조치를 단 «미확정» WARNING 으로 받는다. 실패 종료를 만들지 않는다.
    """
    try:
        return run_child(_command(arguments), cwd=root, timeout_seconds=GIT_TIMEOUT_SECONDS)
    except OSError:
        return None


def _command(arguments: Sequence[str]) -> Tuple[str, ...]:
    return ("git", *arguments)


__all__ = [
    "BranchDiagnosis",
    "DEFAULT_FROM_ORIGIN_HEAD",
    "DEFAULT_FROM_REMOTE_HEADS",
    "DEFAULT_UNDETERMINED",
    "GIT_TIMEOUT_SECONDS",
    "HEAD_BRANCH",
    "HEAD_DETACHED",
    "HEAD_UNKNOWN",
    "diagnose_branch",
]
