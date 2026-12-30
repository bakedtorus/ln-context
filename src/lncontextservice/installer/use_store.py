"""use_store — 프로젝트 명령의 ``--use-store <path>``: 이 자리의 기록을 다른 저장소로 잇는 redirect 를 판정한다.

★redirect file 은 서로 다른 자리가 한 저장소를 함께 쓰는 권장 표현이다. 이 인자는 그
file 을 사람 손 대신 써 준다 — 그러나 **판정은 쓰기 전에 끝난다**: 대상이 저장소로 판정되지
않거나, 이 자리에 이미 다른 것이 서 있으면 아무것도 쓰지 않고 거절한다. 쓰는 걸음 자체는
:mod:`~lncontextservice.installer.project_wiring` 의 저장소 자리 걸음이 지고, 그 본문은
:mod:`~lncontext.store.store_redirect` 가 진다 — 형식이 두 벌이 되지 않는다.

★worktree 에서 이 인자는 그 자리의 기록을 사람이 말한 것으로 받는다 — ``--use-main-store`` ·
``--make-own-store`` 와 같은 자격의 셋째 말하기다.

★기능 ⊥ 판정: 이 모듈은 값 하나를 답할 뿐 쓰지 않는다. 의존은 설치기 → 이 모듈 → 자격 판정 쪽으로만
향한다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from lncontextservice.installer.worktree_choice import WSL_FILE_SYSTEM_ACTION, Refusal
from lninstallbase.installer_names import USE_STORE
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, canonical_path
from lncontext.store.store_qualification import QUALIFICATION_LOCAL, qualify_store_directory
from lncontext.store.wsl_link_path import wsl_share_of

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UseStoreVerdict:
    """판정 하나 — 대상(정규 경로)과 쓸지, 또는 거절."""

    target: Optional[Path] = None
    write: bool = False
    refusal: Optional[Refusal] = None


def judge_use_store(root: Path, given: str) -> UseStoreVerdict:
    """*root* 에서 ``--use-store`` *given* 을 받았을 때 할 일 — 아무것도 쓰지 않는다.

    *given* 의 이름이 ``.ln_context`` 면 그 자리를, 아니면 그 아래 ``.ln_context`` 를 대상으로 삼는다. 상대
    경로는 *root* 기준이다. 대상이 저장소가 아니면 거절, 이 자리의 ``.ln_context`` 가 없으면 쓰기, 이미 같은
    대상으로 풀리는 redirect 면 무동작, 그 밖의 무엇이 서 있으면 손대지 않고 거절이다.
    """
    named = Path(given)
    if not named.is_absolute():
        named = root / named
    if named.name != STORE_DIRECTORY_NAME:
        named = named / STORE_DIRECTORY_NAME
    reached = qualify_store_directory(named)
    if not reached.is_store():
        logger.error("use-store refused — %s why=use_store_target_not_a_store", reached.statement())
        return UseStoreVerdict(refusal=_target_not_a_store(given, reached.statement()))
    target = canonical_path(reached.directory)
    if reached.kind == QUALIFICATION_LOCAL and wsl_share_of(str(target)) is not None:
        # Windows 는 WSL 파일 시스템 위의 로컬 저장소를 직접 열지 않는다 — 쓰기 전에 거절한다).
        logger.error("use-store refused — %s is a local store on WSL's file system why=use_store_target_on_wsl", target)
        return UseStoreVerdict(refusal=_target_on_wsl_file_system(target))
    site = root / STORE_DIRECTORY_NAME
    if canonical_path(root) == target.parent:
        return UseStoreVerdict(refusal=_points_at_itself(site))
    if not site.exists() and not site.is_symlink():
        return UseStoreVerdict(target=target, write=True)
    here = qualify_store_directory(site)
    if (here.redirected_from is not None and here.is_store()
            and canonical_path(here.directory) == target):
        return UseStoreVerdict(target=target, write=False)
    logger.error("use-store refused — %s stands at %s why=use_store_site_taken", here.statement(), site)
    return UseStoreVerdict(refusal=_site_taken(site, here.statement(), target))


def _target_not_a_store(given: str, statement: str) -> Refusal:
    return Refusal(
        f"refused — {USE_STORE} {given} does not name a store ({statement}). Nothing was written.",
        cause=f"{given} is not a {STORE_DIRECTORY_NAME} directory that holds a store — {statement}",
        action=f"give {USE_STORE} the project directory (or its {STORE_DIRECTORY_NAME}) of a store that stands, or "
               "run the project command there first",
    )


def _target_on_wsl_file_system(target: Path) -> Refusal:
    return Refusal(
        f"refused — {USE_STORE} names {target}, a local store on WSL's file system, which Windows does not open "
        "directly. Nothing was written.",
        cause=f"{target} is a local store on WSL's file system; Windows does not open a store there directly",
        action=WSL_FILE_SYSTEM_ACTION,
    )


def _points_at_itself(site: Path) -> Refusal:
    return Refusal(
        f"refused — {USE_STORE} names this directory's own store at {site}. Nothing was written.",
        cause=f"the store {USE_STORE} names is {site} itself",
        action=f"run the project command here without {USE_STORE}, or give it another project's store",
    )


def _site_taken(site: Path, statement: str, target: Path) -> Refusal:
    return Refusal(
        f"refused — {site} already stands here ({statement}), so no redirect to {target} is written over it.\n"
        "\n"
        "Nothing in it is changed: a store or another redirect there is the person's to move.",
        cause=f"{site} already holds something other than a redirect to {target} — {statement}",
        action=f"ask the person what {site} is before touching it; if it should point at {target}, they move it "
               f"aside and the project command runs again with {USE_STORE}",
    )


__all__ = ["USE_STORE", "UseStoreVerdict", "judge_use_store"]
