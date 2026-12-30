"""시험 트리 전체의 선행 조건 — **호스트 스텁은 어느 부분집합을 돌려도 먼저 선다.**

pytest는 실행 디렉터리(저장소 루트)를 수집 트리의 뿌리로 삼는데, 그 자리에는
hermes 디렉토리-플러그인 로더 계약 shim인 ``__init__.py`` 가 있다. pytest가 그
디렉터리를 패키지로 보고 첫 시험 setup에서 그 파일을 import 하면 :mod:`lnhermes`
가 따라오고, :mod:`lnhermes` 는 모듈 최상단에서 호스트 기반 클래스
(``agent.context_engine.ContextEngine``)를 문다. 실물 호스트가 없는 이 자리에서
그 import 가 서려면 가짜 ``agent`` 가 ``sys.modules`` 에 먼저 꽂혀 있어야 한다.

종전에는 그 «먼저»가 ``tests/lnhermes/conftest.py`` 에만 있어서, ``pytest tests``
전체는 서고 ``pytest tests/body`` 같은 부분집합은 수백 건의 수집 오류로 시작조차
못 했다(정리 패스에서 두 에이전트가 각자 이 벽에 부딪혔다). 선행조건은 기억을
요구하지 않아야 하므로 스텁 설치를 트리의 뿌리로 올린다 — 무대는 다시 짓지 않고
``tests/lnhermes/host_stage`` 의 그 한 벌을 그대로 쓴다(설치는 멱등이라
``tests/lnhermes/conftest.py`` 가 다시 불러도 두 번 꽂히지 않는다).
"""

from __future__ import annotations

import builtins
import functools
import io
import os
import sys
import sysconfig
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, Tuple

import pytest

try:
    import fcntl
except ImportError:  # Windows has no fcntl, and its os functions take no dir_fd.
    fcntl = None  # type: ignore[assignment]

_HOST_STAGE = Path(__file__).resolve().parent / "lnhermes"

if str(_HOST_STAGE) not in sys.path:
    sys.path.insert(0, str(_HOST_STAGE))

from host_stage import install_agent_stub  # noqa: E402  — 위 경로가 선 뒤라야 한다.

install_agent_stub()

# 환경별 시험 분리 — 표식 environment(…)를 skip 으로 바꾸고 요약에 이름별 수를 싣는다.
pytest_plugins = ["environment_plugin"]


# ── 시험은 이 기계의 실 설정을 건드리지 못한다.
#
# 설치기의 Codex 기입은 ``codex mcp add`` 하위 프로세스로 나간다. 그 프로세스는
# 부르는 쪽의 ``home`` 인자를 모르고 제 ``CODEX_HOME`` 을 보므로, 격리한 줄 알고
# 부른 호출이 사람의 실제 ``~/.codex/config.toml`` 을 고칠 수 있다. 실제로
# 그렇게 한 번 날아갔다.
#
# 본체는 이제 호출마다 CODEX_HOME 을 명시해 그 구멍을 닫았지만, 그것은 «옳게
# 부르면 안전하다»이지 «잘못 부를 수 없다»가 아니다. 이 자리가 뒤쪽 문을 닫는다
# 시험 중에는 codex 를 실제로 실행하는 길 자체가 없다. 실 CLI 를 재는 시험은
# 이 저장소에 없고(전부 가짜 runner 를 끼운다), 새로 생긴다면 그것은 시험이
# 아니라 스모크라 이 트리 밖에서 돌아야 한다.
@pytest.fixture(autouse=True)
def _no_real_codex_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess as _subprocess

    real_run = _subprocess.run

    def guarded(argv, *args, **kwargs):  # type: ignore[no-untyped-def]
        first = ""
        if isinstance(argv, (list, tuple)) and argv:
            first = str(argv[0])
        elif isinstance(argv, str):
            first = argv
        if Path(first).name == "codex":
            raise AssertionError(
                "a test tried to run the real `codex` CLI. That writes to "
                "this machine's ~/.codex/config.toml. Inject a fake "
                "CommandRunner instead (see tests/installer for the shape)."
            )
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(_subprocess, "run", guarded)


# ── 시험은 이 기계의 ``CODEX_HOME`` 을 따라가지 못한다.
#
# 전역 층은 Codex 설정 자리를 ``CODEX_HOME`` 에서 고른다. 시험은
# ``home`` 을 임시 디렉터리로 넘겨 격리하는데, 사람의 셸에 ``CODEX_HOME`` 이 서
# 있으면 그 값이 ``home`` 을 이겨 실 설정 자리로 쓰게 된다. 그 변수를 쓰는 시험은
# 이름 인자로 환경을 넘긴다.
@pytest.fixture(autouse=True)
def _no_real_codex_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CODEX_HOME", raising=False)


# ── 시험은 이 기계의 프로필 홈을 따라가지 못한다.
#
# 직접 훅은 상기 정책의 전역 층을 프로필 홈에서 읽는다. 홈을 주입하지
# 않은 훅 시험은 경계의 선택(``LN_CONTEXT_PROFILE_HOME`` 또는 환경 키의
# ``~/.ln-context-profiles``)을 따라가는데, 그 자리는 사람의 실 프로필이다 — 거기 놓인
# 전역 정책이 시험의 기대 값을 바꾸고, 시험이 그 자리를 읽는 것 자체가 격리 위반이다.
# 그래서 시험마다 빈 임시 홈을 명시한다. 홈을 따로 정하는 시험은 제 값으로 덮는다.
@pytest.fixture(autouse=True)
def _no_real_profile_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    monkeypatch.setenv(
        "LN_CONTEXT_PROFILE_HOME", str(tmp_path_factory.mktemp("profile-home"))
    )


# ── 시험은 이 기계의 실 클라이언트 설정 **파일**에 쓰지 못한다.
#
# 설치기의 전역 층은 사용자 ``~/.claude/settings.json`` 에 훅을 세우고 이 인터프리터의
# 스크립트 디렉터리에 ``ln-context-hook`` launcher 를 쓰며, 프로젝트 층은
# ``<프로젝트>/.claude/settings.local.json`` 에서 옛 훅 그룹을 걷는다.
# 그 «프로젝트»와 «디렉터리»는 인자로 오므로 옳게 부르면 임시 디렉터리에만 쓰이지만,
# 그것은 «옳게 부르면 안전하다»이지 «잘못 부를 수 없다»가 아니다 — codex 쪽에서
# 정확히 그 차이가 이 기계의 ``~/.codex/config.toml`` 을 한 번 날렸다.
#
# 이 가드가 뒤쪽 문을 닫는다: 시험 중에는 아래 자리들로 **쓰는 길 자체가 없다.**
# 읽기는 막지 않는다(실물의 구조를 재는 시험이 있을 수 있다). 막는 것은 쓰기·
# 만들기·지우기·갈아 끼우기 전부이고, 경로가 인자로 들어오는 모든 원시 연산에
# 건다 — 어느 함수를 거쳐 오든 같은 자리에서 걸린다.
_REPOSITORY_ROOT = Path(__file__).resolve().parent.parent

# 이름에 이 조각이 없으면 볼 것도 없다 — 열기마다 도는 자리라 먼저 싸게 거른다.
_GUARD_HINTS = (".claude", ".codex", ".gemini", "ln-context-hook")


def _protected_paths() -> Tuple[Path, ...]:
    """사람의 클라이언트 설정 자리 — 시험이 겨눌 일이 없는 실물들."""
    home = Path.home()
    scripts = Path(sysconfig.get_path("scripts"))
    return (
        home / ".claude",
        home / ".claude.json",
        home / ".codex",
        home / ".gemini" / "config",
        # 이 파이썬의 실 launcher — 전역 층을 실 자리로 부르는 시험은 없어야 한다.
        scripts / "ln-context-hook",
        scripts / "ln-context-hook.cmd",
    )


_PROTECTED = _protected_paths()

# 이 저장소 **안**에서는 이름이 이것들인 자리 전부를 막는다. 실물은 저장소 뿌리의
# ``.claude/`` 하나지만, 하위 디렉터리를 프로젝트로 넘긴 호출은 거기에 새 배선을
# 짓는다 — 그것도 이 작업 트리를 더럽히는 쓰기다.
_GUARDED_NAMES = frozenset({".claude", ".claude.json", ".codex"})


def _directory_of(dir_fd: int) -> Optional[str]:
    """The real path of the directory open at *dir_fd* (macOS F_GETPATH, Linux /proc); ``None`` when the system does
    not tell, and the caller then judges from the working directory as for a name without a dir_fd."""
    try:
        if fcntl is not None and hasattr(fcntl, "F_GETPATH"):
            return os.fsdecode(fcntl.fcntl(dir_fd, fcntl.F_GETPATH, bytes(1024)).split(b"\0", 1)[0]) or None
        return os.readlink(f"/proc/self/fd/{dir_fd}")
    except (OSError, OverflowError, TypeError, ValueError):
        return None


@functools.lru_cache(maxsize=None)
def _real_path(root: Path) -> Path:
    """*root* with its symbolic links followed, once per place: a removed tree asks for every entry."""
    return Path(os.path.realpath(root))


def _protected_by(target: Any, dir_fd: Optional[int] = None) -> Optional[Path]:
    """그 경로가 보호 대상 안인가 — 아니면 ``None``.

    ``resolve`` 를 쓰지 않는다: 심링크를 따라가면 파일시스템을 두드리고, 여기는
    모든 열기마다 도는 자리다. 정규화만으로 ``..`` 를 접는다.

    A relative name with a *dir_fd* stands under that directory, not under the working directory. It is joined before
    the hint filter, so ``settings.json`` under an open ``~/.claude`` is seen. The system gives that directory's real
    path, so there the protected places are compared by their real paths too.
    """
    try:
        name = os.fsdecode(target)
    except (TypeError, ValueError):
        # 파일 서술자(int) 같은 것 — 경로가 아니면 이 가드의 일이 아니다.
        return None
    directory = _directory_of(dir_fd) if dir_fd is not None and not os.path.isabs(name) else None
    if directory is not None:
        name = os.path.join(directory, name)
    elif not any(hint in name for hint in _GUARD_HINTS):
        return None
    if not os.path.isabs(name):
        name = os.path.join(os.getcwd(), name)
    candidate = Path(os.path.normpath(name))
    for root in _PROTECTED:
        if candidate == root or root in candidate.parents:
            return root
        if directory is not None:
            real_root = _real_path(root)
            if candidate == real_root or real_root in candidate.parents:
                return root
    inside = candidate == _REPOSITORY_ROOT or _REPOSITORY_ROOT in (
        candidate.parents
    )
    if inside:
        # Only names below the repository root count: a checkout that stands under ``…/.claude/worktrees/`` still
        # writes inside itself.
        for parent in (candidate,) + tuple(candidate.parents):
            if parent == _REPOSITORY_ROOT:
                break
            if parent.name in _GUARDED_NAMES:
                return parent
    return None


def _refuse(target: Any, dir_fd: Optional[int] = None) -> None:
    root = _protected_by(target, dir_fd)
    if root is None:
        return
    raise AssertionError(
        f"a test tried to write inside {root} — that is a real config this "
        "machine runs on, not a fixture. Point the installer at a tmp_path "
        "project instead (see tests/installer for the shape)."
    )


def _writes(mode: Any) -> bool:
    """열기 mode 하나가 쓰기인가 — 읽기 전용 열기는 막지 않는다."""
    text = mode if isinstance(mode, str) else ""
    return any(letter in text for letter in "wxa+")


@pytest.fixture(autouse=True)
def _no_writes_into_real_configs(monkeypatch: pytest.MonkeyPatch) -> None:
    def one(owner: Any, name: str) -> None:
        """경로 하나를 첫 인자로 받는 연산 — 그 하나만 본다."""
        real: Callable[..., Any] = getattr(owner, name)

        def guarded(target: Any, *args: Any, **kwargs: Any) -> Any:
            _refuse(target, dir_fd=kwargs.get("dir_fd"))
            return real(target, *args, **kwargs)

        monkeypatch.setattr(owner, name, guarded)

    def two(owner: Any, name: str) -> None:
        """경로 둘(원본·대상)을 받는 연산 — 양쪽 다 본다."""
        real: Callable[..., Any] = getattr(owner, name)

        def guarded(source: Any, target: Any, *args: Any, **kwargs: Any) -> Any:
            _refuse(source, dir_fd=kwargs.get("src_dir_fd"))
            _refuse(target, dir_fd=kwargs.get("dst_dir_fd"))
            return real(source, target, *args, **kwargs)

        monkeypatch.setattr(owner, name, guarded)

    def opening(owner: Any, name: str) -> None:
        """열기 — 쓰기 mode 일 때만 막는다."""
        real: Callable[..., Any] = getattr(owner, name)

        def guarded(file: Any, *args: Any, **kwargs: Any) -> Any:
            # mode 는 둘째 위치 인자이거나 이름 인자다 — 둘 다 그대로 흘려보내고
            # 여기서는 «쓰기인가»만 읽는다.
            mode = args[0] if args else kwargs.get("mode", "r")
            if _writes(mode):
                _refuse(file)
            return real(file, *args, **kwargs)

        monkeypatch.setattr(owner, name, guarded)

    for name in ("write_text", "write_bytes", "mkdir", "touch", "unlink"):
        one(Path, name)
    for name in ("rename", "replace"):
        two(Path, name)
    for name in ("remove", "unlink", "rmdir", "mkdir", "makedirs"):
        one(os, name)
    for name in ("rename", "replace"):
        two(os, name)
    opening(Path, "open")
    opening(io, "open")
    opening(builtins, "open")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "ids_in_text: this test writes ids into texts on purpose, so the leaked id gate leaves it",
    )


# ── 새는 식별자의 게이트 — 정본은 ``tests/stage_id_gate.py`` 다.
@pytest.fixture(autouse=True)
def _no_id_goes_out(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    if request.node.get_closest_marker("ids_in_text") is not None:
        yield
        return
    from stage_id_gate import watch

    found = watch(monkeypatch)
    yield
    assert found == [], "ids went out where names belong"
