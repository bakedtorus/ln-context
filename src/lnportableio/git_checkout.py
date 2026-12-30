"""git_checkout — 「이 자리의 본 체크아웃은 어디인가」를 git 클라이언트에게 묻는다.

★**표식을 손으로 해석하지 않는다**. ``.git`` 파일과 ``commondir``
를 직접 읽어 배치를 재구성하던 규칙은 여섯 번 틀렸다 — 없는 commondir 의 부모를
본 체크아웃으로 삼았고, 분리된 git 디렉터리를 깨진 워크트리로 읽었고,
실제 워크트리의 commondir 결손을 분리 체크아웃으로 읽었고,
사람이 고른 폴더 이름 ``worktrees`` 로 정상 저장소를 거절했으며, 서브모듈
과 그 워크트리에서는 본 체크아웃을 ``.git/modules`` 라는 **git 내부 경로**로
계산했다. git 은 그 배치를 스스로 안다.

★**답은 셋이고 서로 섞이지 않는다**: 본 체크아웃 하나 · git 밖 · 물어보지 못함.
마지막 것을 «git 밖»으로 접으면 git 을 실행하지 못한 자리가 초기화되지 않은
자리처럼 보이고, 그 순간 발견은 있는 저장소를 못 본 채 «세워라»를 권한다.

★**Git이 입증한 작업 폴더만 답한다**. 현재 최상위와
Git/common 디렉터리의 정체를 묻고, linked worktree의 main 후보는 다시 Git으로
검증한다. 메타데이터의 부모를 작업 폴더라고 추측하지 않는다. 모든 물음은 읽기
전용이며 인자 배열과 짧은 제한 시간을 쓴다.

★**Git의 메시지 로캘은 C로 고정한다**. «git 밖» 판정은 실패 종료
stderr의 영어 문면에 기댄다. 번역 카탈로그가 깔린 Git이 사용자 로캘로 답하면 같은
«git 밖»이 «못 물었다»로 읽힌다. 그래서 Git을 띄울 때마다 그 순간의 프로세스 환경
사본을 만들어 ``LC_ALL=C``를 세우고 ``LANGUAGE``를 지운 뒤 ``env=``로 넘긴다. 이
모듈이 tests/test_environment_reads.py의 허용 목록에 서는 이유가 이것이다: 이
프로세스의 동작을 환경으로 가르는 읽기가 아니라, Git 자식 프로세스에 메시지 로캘을
고정한 환경 사본을 넘기는 자리다 — codex_wiring·managed_embedding_runtime과
같은 축이다. 사본은 부를 때 뜨므로 프로세스가 도중에
바꾼 값(PATH 등)도 Git에 닿는다. server_environment는 부르지 않는다: 훅이
지나는 이 자리에 numpy와 검색 색인 계층을 끌어오기 때문이다. 경로 출력은
로캘이 아니라 Git의 인용 규칙이 정하므로 stdout 판정은 바뀌지 않는다.

★기능 ⊥ 사실: 이 모듈은 값 하나를 답할 뿐 저장소를 고르지도 열지도
않는다. 고르는 일은 :mod:`~lncontext.store.store_discovery`, 세우는 판단은
설치기가 진다 — 둘이 같은 이 부품을 읽으므로 경계 판정이 갈리지 않는다.

:func:`worktree_of`가 경로의 worktree 뿌리와 공통 git 디렉터리를 답한다.
"""

from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

from lnportableio.child_output import UNDECODABLE_CONTEXT_BYTES, decode_child_output

logger = logging.getLogger(__name__)

# git 한 물음에 주는 시간 — 로컬 파일 몇 개를 읽는 일이라 이보다 오래 걸리면
# 그 환경이 이상한 것이고, 훅은 도구 호출마다 이 자리를 지난다.
GIT_TIMEOUT_SECONDS = 5.0

# 답 셋.
CHECKOUT_FOUND = "found"
CHECKOUT_OUTSIDE_GIT = "outside_git"
CHECKOUT_UNASKED = "unasked"


@dataclass(frozen=True)
class GitCheckout:
    """이 자리의 git 사실 — 본 체크아웃 하나, 또는 그것이 없는 두 가지 이유."""

    kind: str
    main_checkout: Optional[Path] = None
    # 왜 못 물었나(``unasked`` 일 때만) — 거절 문면이 그대로 나른다.
    detail: str = ""

    def found(self) -> bool:
        return self.kind == CHECKOUT_FOUND

    def outside_git(self) -> bool:
        return self.kind == CHECKOUT_OUTSIDE_GIT

    def unasked(self) -> bool:
        """git 에게 묻지 못했다 — «git 밖»이 아니다."""
        return self.kind == CHECKOUT_UNASKED

    @classmethod
    def at(cls, main_checkout: Path) -> "GitCheckout":
        return cls(CHECKOUT_FOUND, main_checkout)

    @classmethod
    def outside(cls) -> "GitCheckout":
        return cls(CHECKOUT_OUTSIDE_GIT)

    @classmethod
    def could_not_ask(cls, detail: str) -> "GitCheckout":
        return cls(CHECKOUT_UNASKED, detail=detail)


def main_checkout_of(cwd: Path) -> GitCheckout:
    """*cwd* 의 본 체크아웃 — 보통의 저장소·하위 디렉터리·연결된 워크트리·서브모듈·
    서브모듈의 워크트리·분리된 git 디렉터리가 한 규칙에서 풀린다.

    «저장소가 아니다»(git 이 그렇게 답함)는 git 밖이고, 실행하지 못하거나 시간이
    넘거나 다른 실패로 끝난 것은 물어보지 못한 것이다 — 둘을 섞지 않는다.
    """
    common = _run(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common.kind != CHECKOUT_FOUND:
        return GitCheckout(common.kind, detail=common.detail)
    directory = _path(cwd, common.text)
    facts = _worktree_facts(cwd)
    if facts is None:
        return GitCheckout.could_not_ask("Git could not establish the current worktree")
    top, git_directory, actual_common = facts
    if actual_common != directory:
        return GitCheckout.could_not_ask("Git common directory changed during discovery")
    if git_directory == directory:
        return GitCheckout.at(top)

    listed = _run(cwd, "worktree", "list", "--porcelain", "-z")
    declared = _run(directory, "config", "--null", "--get", "core.worktree")
    if listed.kind != CHECKOUT_FOUND or declared.kind != CHECKOUT_FOUND:
        return GitCheckout.could_not_ask(listed.detail or declared.detail)
    fields = listed.text.split("\0\0", 1)[0].split("\0")
    if not fields or not fields[0].startswith("worktree ") or "bare" in fields:
        return GitCheckout.could_not_ask("Git did not report a non-bare main worktree")
    candidate = _path(cwd, fields[0][len("worktree "):])
    # Git's list may report the metadata parent for submodules/separate-git-dir.
    # A declared worktree is another Git-provided candidate, not a path heuristic.
    candidates = [candidate]
    if declared.text:
        candidates.append(_path(directory, declared.text.removesuffix("\0")))
    verified = set()
    for candidate in candidates:
        if _worktree_facts(candidate) == (candidate, directory, directory):
            verified.add(candidate)
    if len(verified) == 1:
        return GitCheckout.at(verified.pop())
    return GitCheckout.could_not_ask("Git main worktree candidates could not be verified uniquely")


@dataclass(frozen=True)
class GitWorktree:
    """The worktree a path belongs to — its root and its repository's common Git directory, or why
    there is none: outside Git, or Git could not be asked. The two failures stay apart as in :class:`GitCheckout`."""

    kind: str
    root: Optional[Path] = None
    common_directory: Optional[Path] = None
    detail: str = ""

    def found(self) -> bool:
        return self.kind == CHECKOUT_FOUND

    def outside_git(self) -> bool:
        return self.kind == CHECKOUT_OUTSIDE_GIT

    def unasked(self) -> bool:
        return self.kind == CHECKOUT_UNASKED


def worktree_of(cwd: Path) -> GitWorktree:
    """The worktree *cwd* is in: Git's current toplevel and common directory. The main checkout is one
    worktree like the others, and a subfolder answers its own worktree's root. Nothing is inferred from metadata."""
    common = _run(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common.kind != CHECKOUT_FOUND:
        return GitWorktree(common.kind, detail=common.detail)
    facts = _worktree_facts(cwd)
    if facts is None:
        return GitWorktree(CHECKOUT_UNASKED, detail="Git could not establish the current worktree")
    top, _git_directory, actual_common = facts
    if actual_common != _path(cwd, common.text):
        return GitWorktree(CHECKOUT_UNASKED, detail="Git common directory changed during discovery")
    return GitWorktree(CHECKOUT_FOUND, root=top, common_directory=actual_common)


def _path(base: Path, value: str) -> Path:
    return (base / value).resolve()


def _worktree_facts(cwd: Path) -> Optional[Tuple[Path, Path, Path]]:
    values = []
    for flag in ("--show-toplevel", "--absolute-git-dir", "--git-common-dir"):
        answer = _run(cwd, "rev-parse", "--path-format=absolute", flag)
        if answer.kind != CHECKOUT_FOUND or not answer.text:
            return None
        values.append(_path(cwd, answer.text))
    return values[0], values[1], values[2]


# ------------------------------------------------------------------ 잔손


@dataclass(frozen=True)
class _Answer:
    """git 한 번의 답 — 성공한 stdout, 또는 두 실패 가운데 하나."""

    kind: str
    text: str = ""
    detail: str = ""

    def unasked(self) -> bool:
        return self.kind == CHECKOUT_UNASKED

    def outside_git(self) -> bool:
        return self.kind == CHECKOUT_OUTSIDE_GIT


# git 이 «여기는 저장소가 아니다»라고 말하는 문면 — 그 밖의 실패는 «못 물었다»다.
# 둘째는 GIT_DISCOVERY_ACROSS_FILESYSTEM 없이 파일 시스템 경계(컨테이너의 bind
# mount 등)에서 찾기를 멈춘 답이다: git 이 본 범위에서 저장소가 아니라는
# 판정이고, 경계 너머는 git 도 발견도 보지 않는다.
_OUTSIDE_MARKERS: Tuple[str, ...] = (
    "not a git repository (or any of the parent directories)",
    "not a git repository (or any parent up to mount point",
)




def _run(cwd: Path, *arguments: str) -> _Answer:
    try:
        done = subprocess.run(
            _command(arguments), cwd=str(cwd), env=_git_environment(),
            capture_output=True, check=False, timeout=GIT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return _Answer(
            CHECKOUT_UNASKED,
            detail=f"git did not answer within {GIT_TIMEOUT_SECONDS:g}s",
        )
    except OSError as failed:
        return _Answer(CHECKOUT_UNASKED, detail=_launch_failure(cwd, failed))
    # ★Git의 출력은 UTF-8 strict로 푼다. 풀 수 없는 바이트는 예외로
    # 새지 않는다. errors="replace"로 바뀐 글자는 다른 체크아웃을
    # 고르게 할 수 있으므로 어느 스트림에서도 쓰지 않는다. 스트림은 그 쓰임으로
    # 가른다: stdout은 판정의 재료라 종료 코드와 무관하게 해독 실패가
    # «못 물었다»이고, 실패 종료의 stderr는 실패 사유라 같다. 성공 종료의 stderr는
    # 판정에 쓰이지 않으므로 해독 실패가 답을 바꾸지 않고 warning만 남긴다.
    try:
        stdout = decode_child_output(done.stdout)
    except UnicodeDecodeError as undecodable:
        return _undecodable_output(arguments, "stdout", undecodable)
    if done.returncode == 0:
        _warn_if_stderr_undecodable(arguments, done.stderr)
        return _Answer(CHECKOUT_FOUND, text=stdout.removesuffix("\n"))
    try:
        stderr = decode_child_output(done.stderr).strip()
    except UnicodeDecodeError as undecodable:
        return _undecodable_output(arguments, "stderr", undecodable)
    lowered = stderr.lower()
    if any(marker in lowered for marker in _OUTSIDE_MARKERS):
        return _Answer(CHECKOUT_OUTSIDE_GIT)
    if done.returncode == 1 and not stderr and arguments[:1] == ("config",):
        # ``config <name>`` 은 그 이름이 없을 때 1 로 끝난다 — 실패가 아니라 «없다».
        return _Answer(CHECKOUT_FOUND, text="")
    detail = (
        f"git {' '.join(arguments)} ended with {done.returncode}: "
        + (stderr or "(no stderr)")
    )
    logger.warning("%s", detail)
    return _Answer(CHECKOUT_UNASKED, detail=detail)


def init_repository(folder: Path) -> Optional[str]:
    """``git init -q`` in *folder*: ``None`` when it stood, else why not, in one line."""
    answer = _run(folder, "init", "-q")
    if answer.kind == CHECKOUT_FOUND:
        return None
    return answer.detail or "git init did not stand"


def tracked_paths(folder: Path) -> Optional[Tuple[str, ...]]:
    """The files the repository *folder* is the top of tracks, its checked out submodules' included, as ``/`` paths
    below *folder*; ``None`` when Git could not say, which is logged."""
    answer = _run(folder, "ls-files", "--recurse-submodules", "-z")
    if answer.kind != CHECKOUT_FOUND:
        logger.warning("the tracked files of %s are unknown — %s why=tracked_files_unknown", folder,
                       answer.detail or answer.kind)
        return None
    return tuple(path for path in answer.text.split("\0") if path)


def _launch_failure(cwd: Path, failed: OSError) -> str:
    """git 을 띄우지 못한 사유 — 작업 디렉터리가 없는 것을 git 이 없는 것으로 적지 않는다.

    POSIX 의 Python 은 없는 cwd 에도 git 이 없을 때와 같은 FileNotFoundError 를 올리고, Windows 는
    WinError 267 을 올린다. 플랫폼마다 다른 예외 칸에 기대지 않고 그 자리를 다시 묻는다.
    """
    if not os.path.isdir(cwd):
        return (
            f"git could not be run: the working directory {cwd} does not exist "
            f"or is not a directory — {failed}"
        )
    if isinstance(failed, FileNotFoundError):
        return "git could not be run: it is not on this process's PATH"
    return f"git could not be run — {failed}"


def _undecodable_output(
    arguments: Sequence[str], stream: str, undecodable: UnicodeDecodeError,
) -> _Answer:
    """판정에 쓰는 Git 출력을 UTF-8 로 풀 수 없다 — error 로 띄우고 «못 물었다»."""
    detail = _undecodable_description(arguments, stream, undecodable)
    logger.error("%s", detail)
    return _Answer(CHECKOUT_UNASKED, detail=detail)


def _warn_if_stderr_undecodable(arguments: Sequence[str], stderr: bytes) -> None:
    """성공 종료의 stderr — 판정에 쓰지 않으므로 해독 실패는 warning 한 줄뿐.

    해독한 글자는 어디에도 쓰지 않는다. 로그는 16진 바이트만 싣는다.
    """
    try:
        stderr.decode("utf-8")
    except UnicodeDecodeError as undecodable:
        logger.warning(
            "%s; the exit succeeded, so stderr is not used and the answer stands",
            _undecodable_description(arguments, "stderr", undecodable),
        )


def _undecodable_description(
    arguments: Sequence[str], stream: str, undecodable: UnicodeDecodeError,
) -> str:
    """명령·스트림·처음 깨진 바이트 위치·그 근처 바이트의 16진 표기 — 해독한 글자는 싣지 않는다."""
    raw = bytes(undecodable.object)
    offset = undecodable.start
    window_start = max(0, offset - UNDECODABLE_CONTEXT_BYTES)
    window_end = min(len(raw), offset + UNDECODABLE_CONTEXT_BYTES)
    return (
        f"git {' '.join(arguments)} wrote {stream} that is not UTF-8: "
        f"first undecodable byte at offset {offset} of {len(raw)}; "
        f"bytes {window_start}..{window_end}: {raw[window_start:window_end].hex(' ')}"
    )


# Git 자식의 메시지 로캘. LANGUAGE 는 gettext 가 LC_ALL 보다 먼저 볼 수
# 있어 지운다.
_MESSAGE_LOCALE = "C"
_DROPPED_LOCALE_KEYS: Tuple[str, ...] = ("LANGUAGE",)


def _git_environment() -> Dict[str, str]:
    """Git을 띄우는 이 순간의 프로세스 환경 사본 — ``LC_ALL=C``를 세우고 ``LANGUAGE``를 지운다.

    읽기가 아니라 자식에게 넘기는 사본이다. 나머지 키는 그대로 물려준다.
    """
    environment = dict(os.environ)
    for key in _DROPPED_LOCALE_KEYS:
        environment.pop(key, None)
    environment["LC_ALL"] = _MESSAGE_LOCALE
    return environment


def _command(arguments: Sequence[str]) -> Tuple[str, ...]:
    return ("git", *arguments)


__all__ = [
    "init_repository",
    "CHECKOUT_FOUND",
    "CHECKOUT_OUTSIDE_GIT",
    "CHECKOUT_UNASKED",
    "GIT_TIMEOUT_SECONDS",
    "GitCheckout",
    "GitWorktree",
    "main_checkout_of",
    "tracked_paths",
    "worktree_of",
]
