"""store_label_step — 설치기 프로젝트 층의 걸음 «store label».

저장소에 이름이 없을 때만 프로젝트 디렉터리의 이름을 굳혀 쓴다. 이미 이름이 있으면 덮지 않는다 — 이름을 바꾸는
것은 권한자의 동작이고 설치기의 일이 아니다.

★**쓰기의 잠금은 sqlite의 쓰기 잠금이다**: 도구의 라이터와 같은 파일을 :func:`~lncontext.store.sqlite_database.
open_database` 로 열고, :func:`~lncontextservice.installer.store_schema.install_store_schema`(멱등 · 그 저장소의 도메인 정의)를 지난 뒤 ``BEGIN IMMEDIATE`` 하나
안에서 읽고 쓴다. 저장소 파일이 아직 없는 새 프로젝트면 이 걸음이 스키마를 세운다 — 서버가 처음 여는 것과 같은
설치이고, 겹쳐도 무해하다.

★**쓰는 저장소는 발견 규칙이 고른다**: 워크트리는 본체의 저장소에, redirect file 은 그 대상에
쓴다. 이름의 기본값은 그 저장소 디렉터리가 놓인 디렉터리의 이름이다.

★**열린 세션이 쥔 저장소는 그 소유자가 쓴다**: 이 걸음은
:func:`~lncontextservice.access.store_label_door.apply_store_label` 로 «없을 때만 쓰기»를 청한다. 소유자가 받지 못하면
그 까닭을 줄에 적고 아무것도 쓰지 않는다 — 다음 실행이 다시 청한다. ``connection.json``·``managed_by.json`` 이 있는
자리와 본문이 봉인된 저장소는 다른 서버나 다른 배포판의 것이라 청하지도 쓰지도 않고 까닭과 조치를 줄에 적는다.

★**모듈 경계**: 이 모듈은 :class:`LabelStepResult` 하나를 답할 뿐 설치기의 줄 꼴을 모른다.
:mod:`~lncontextservice.installer.project_wiring` 이 그 값을 제 걸음 줄로 옮긴다. 의존은 설치기 → 이 모듈 → 본체의
이름 모듈 쪽으로만 흐른다.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from lncontext.body.store_label import (
    SET_BY_INSTALLER,
    label_from_directory_name,
    read_label,
    write_label_if_absent,
)
from lncontext.body.set_store_label_op import ACTION_WRITE_IF_ABSENT
from lncontextservice.access.store_label_door import StoreLabelDone, StoreLabelRefused, apply_store_label
from lncontextservice.installer.store_schema import install_store_schema
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, canonical_path, discover_store
from lncontext.store.store_ownership import StoreAlreadyOwnedError, acquire_store
from lncontext.store.store_qualification import STORE_FILE_NAME, external_store_refusal

logger = logging.getLogger(__name__)

STORE_LABEL_STEP = "store label"


@dataclass(frozen=True)
class LabelStepResult:
    """걸음의 결과 — 썼는가와 줄에 실을 말."""

    acted: bool
    detail: str


def _ask_owner(root: Path, name: str) -> StoreLabelDone:
    from lncontextservice.surface.server_environment import process_environment

    return apply_store_label(root, ACTION_WRITE_IF_ABSENT, name=name, set_by=SET_BY_INSTALLER,
                             environment=process_environment())


def store_label_step(root: Path, clock: Callable[[], float] = time.time, *,
                     ask_owner: Callable[[Path, str], StoreLabelDone] = _ask_owner) -> LabelStepResult:
    """*root* 가 쓰는 저장소에 이름이 없으면 그 저장소 디렉터리가 놓인 디렉터리의 이름을 쓴다.

    *ask_owner* 는 남이 쥔 저장소의 소유자에게 이름을 청하는 문이다(모듈 도크).
    """
    site = _store_site(root)
    root = site.parent
    if not site.is_dir():
        return LabelStepResult(False, f"not written — {STORE_DIRECTORY_NAME} here is not a store directory")
    external = external_store_refusal(site)
    if external is not None:
        logger.warning("store label not written — %s why=external_store", external)
        return LabelStepResult(False, f"not written — {external}")
    database = site / STORE_FILE_NAME
    # 이 걸음은 저장소를 쓰므로 소유를 쥔다 — 열린 세션이 쥐고 있으면 쓰지 않고 그렇게 말한다.
    try:
        hold = acquire_store(str(database))
    except StoreAlreadyOwnedError as owned:
        logger.info("store label goes to the process that owns the store — %s", owned)
        return _asked(root, str(owned), ask_owner)
    try:
        return _write_label(root, database, clock)
    finally:
        hold.release()


def _write_label(root: Path, database: Path, clock: Callable[[], float]) -> LabelStepResult:
    """The label written into the store this process now owns."""
    connection = open_database(str(database))
    try:
        install_store_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            existing = read_label(connection)
            if existing is not None:
                connection.commit()
                return LabelStepResult(False, f"already named {existing.name!r}")
            name, adjusted = label_from_directory_name(root.name)
            if name is None:
                connection.rollback()
                return _no_name(root)
            write_label_if_absent(connection, name, SET_BY_INSTALLER, clock())
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
    finally:
        connection.close()
    return _named(root, name, adjusted)


def _asked(root: Path, holder: str, ask_owner: Callable[[Path, str], StoreLabelDone]) -> LabelStepResult:
    """The name asked of the process that holds the store (module doc); *holder* says in the line who that is."""
    name, adjusted = label_from_directory_name(root.name)
    if name is None:
        return _no_name(root)
    try:
        done = ask_owner(root, name)
    except StoreLabelRefused as refused:
        logger.warning("store label not written — %s; its holder did not take it: %s why=%s", holder, refused,
                       refused.reason)
        return LabelStepResult(False, f"not written — {holder}; its holder did not take the name "
                                      f"({refused.reason}): {refused.detail}")
    return _named(root, name, adjusted) if done.wrote else LabelStepResult(False, f"already named {done.label!r}")


def _no_name(root: Path) -> LabelStepResult:
    logger.warning("store label not written — directory name %r has no usable characters", root.name)
    return LabelStepResult(False, f"not written — the directory name {root.name!r} has no characters a name can keep")


def _named(root: Path, name: str, adjusted: bool) -> LabelStepResult:
    note = f" (the directory name {root.name!r} with # : and control characters changed to -)" if adjusted else ""
    return LabelStepResult(True, f"named {name!r} from the directory name{note}")


def _store_site(root: Path) -> Path:
    """이 걸음이 쓸 저장소 디렉터리 — 발견 규칙이 다른 자리를 고르면 그 자리다.

    워크트리가 본체의 저장소를 쓰거나 ``.ln_context`` 가 redirect file 이면 발견이 그 저장소를 고른다.
    그 자리에 쓰지 않고 이 자리의 ``.ln_context`` 를 열면 sqlite 가 껍데기 안에 빈 저장소를 새로 만든다.
    발견이 아무것도 고르지 못한 새 프로젝트는 이 자리의 ``.ln_context`` 가 그 저장소다(이 걸음이 형태를 세운다).
    """
    here = root / STORE_DIRECTORY_NAME
    resolution = discover_store(root)
    if resolution.found() and resolution.directory is not None:
        found = Path(resolution.directory)
        if found != canonical_path(here):
            logger.info("store label goes to the discovered store %s, not %s", found, here)
        return found
    return here


__all__ = ["LabelStepResult", "STORE_LABEL_STEP", "store_label_step"]
