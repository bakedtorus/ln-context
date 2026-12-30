"""실제 git 배치를 짓는 시험 무대 — 발견이 git 에게 묻기 때문에 무대도 진짜여야 한다.

★손으로 지은 표식 파일은 더 이상 무대가 아니다: 발견은
``.git`` 표식을 해석하지 않고 git 클라이언트에게 본 체크아웃을 묻는다. 그러니
시험도 ``git init``·``git worktree add``·``git submodule add`` 가 실제로 만든
자리에서 재야 한다 — 손으로 흉내 낸 배치는 우리가 상상한 git 만 재게 된다.

★이 기계의 설정을 읽지 않는다: 전역·시스템 git 설정이 ``core.worktree`` 나
기본 브랜치를 바꾸면 무대가 기계마다 갈린다. 여기서 짓는 저장소는 그 둘을 비워
두고 제 정체(이름·메일)를 제 안에 적는다.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Optional

from lncontext.store.store_discovery import (
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
)

# 파일 URL 의 서브모듈은 최근 git 에서 기본 금지라, 이 무대에서만 명시로 연다.
LOCAL_SUBMODULE_CONFIG = ("-c", "protocol.file.allow=always")


def git_environment() -> dict:
    """이 기계의 git 설정을 뺀 환경 한 벌."""
    environment = dict(os.environ)
    environment.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_SYSTEM=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_AUTHOR_NAME="test",
        GIT_AUTHOR_EMAIL="test@example.invalid",
        GIT_COMMITTER_NAME="test",
        GIT_COMMITTER_EMAIL="test@example.invalid",
    )
    return environment


def git(root: Path, *arguments: str) -> str:
    done = subprocess.run(
        ("git", *arguments),
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        env=git_environment(), encoding="utf-8")
    return done.stdout


def repository(path: Path, branch: str = "main") -> Path:
    """커밋 하나를 가진 실제 저장소 — 워크트리·서브모듈을 달 수 있는 최소치."""
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", branch)
    (path / "README").write_text("stage\n", encoding="utf-8")
    git(path, "add", "README")
    git(path, "commit", "-qm", "init")
    return path


def worktree_of(repository_root: Path, site: Path, branch: str = "side") -> Path:
    """*repository_root* 의 linked worktree 하나를 *site* 에 단다."""
    git(repository_root, "worktree", "add", "-q", str(site), "-b", branch)
    return site


def submodule_in(parent: Path, source: Path, name: str = "sub") -> Path:
    """*parent* 안에 *source* 를 서브모듈로 단다 — 그 작업 폴더를 돌려준다."""
    git(parent, *LOCAL_SUBMODULE_CONFIG, "submodule", "add", "-q", str(source), name)
    git(parent, "commit", "-qm", f"add {name}")
    return parent / name


def stand_store(where: Path) -> Path:
    """저장소 디렉터리 하나를 **저장소로** 세운다 — 디렉터리만으로는 껍데기다.

    발견은 디렉터리 존재가 아니라 자격을 본다: DB 파일이 있어야
    로컬 저장소다. 빈 sqlite 파일은 여는 쪽이 표를 세우므로 무대로 충분하다.
    """
    directory = where / STORE_DIRECTORY_NAME
    directory.mkdir(parents=True, exist_ok=True)
    (directory / STORE_FILE_NAME).touch()
    return directory


def chosen(cwd: Path) -> Optional[Path]:
    """*cwd* 의 발견이 고른 저장소의 **프로젝트 루트** — 없으면 ``None``."""
    from lncontext.store.store_discovery import discover_store

    resolution = discover_store(cwd)
    return None if resolution.directory is None else Path(resolution.directory).parent
