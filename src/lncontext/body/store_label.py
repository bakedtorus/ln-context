"""store_label — 저장소가 드는 프로젝트 이름 하나.

이름은 사람이 읽는 표지이고 정체성이 아니다 — 정체성은 :mod:`~lncontext.body.store_identity` 의 store_id 다.
이름은 웹 세션 트리, 마스터 이름, 다른 프로젝트 좌표(«이름#store_id 앞부분:번호»)가 함께 읽는다.

★**한 행 표다**: ``store_identity`` 처럼 스키마 설치의 ``CREATE TABLE IF NOT EXISTS`` 로 서고, 행이 없으면
«이름 없음»이다. 이름 없음을 디렉터리 이름으로 채워 답하는 것은 읽는 쪽의 몫이고(그 계산은 지금도 각자 자리에
있다), 이 모듈은 저장된 사실만 답한다 — 계산값을 저장된 이름처럼 내지 않는다.

★**이름의 글자 규칙**: 1~64자, 앞뒤 공백 없음, 제어문자 없음, 좌표의 구분자 ``#`` 와 ``:`` 없음. 어기면
:class:`LabelRefused` 로 거절한다 — 고쳐 쓰지 않는다. 디렉터리 이름을 기본값으로 굳히는 설치기만
:func:`label_from_directory_name` 으로 구분자를 ``-`` 로 바꿔 쓰고, 그 사실을 제 줄에 적는다.

쓰기 둘은 열린 쓰기 트랜잭션 안에서만 돈다(커밋하지 않는다) — 잠금은 부르는 쪽의 트랜잭션이 진다.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

LABEL_TABLE = "store_label"
LABEL_DDL = """
CREATE TABLE IF NOT EXISTS store_label (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    name TEXT NOT NULL CHECK (length(name) > 0),
    set_at REAL NOT NULL,
    set_by TEXT NOT NULL CHECK (length(set_by) > 0)
);
"""

LABEL_MAX_CHARS = 64
# 좌표 «이름#store_id 앞부분:번호» 의 구분자 — 이름에 들면 좌표가 두 갈래로 읽힌다.
LABEL_SEPARATORS = ("#", ":")

# 거절 사유 — 거절 값에 그대로 실린다.
LABEL_EMPTY = "label_empty"
LABEL_TOO_LONG = "label_too_long"
LABEL_EDGE_SPACE = "label_edge_space"
LABEL_CONTROL_CHARACTER = "label_control_character"
LABEL_SEPARATOR = "label_separator"

# 설치기가 디렉터리 이름으로 굳힐 때의 주체 표지.
SET_BY_INSTALLER = "installer"


class LabelRefused(ValueError):
    """이름이 글자 규칙을 어겼다 — *reason_tag* 가 어느 규칙인지 말한다."""

    def __init__(self, reason_tag: str, name: str) -> None:
        super().__init__(f"store label {name!r} refused — {reason_tag}")
        self.reason_tag = reason_tag
        self.name = name


@dataclass(frozen=True)
class StoreLabel:
    """저장된 이름 하나 — 이름, 정한 시각, 정한 주체."""

    name: str
    set_at: float
    set_by: str


def label_fault(name: str) -> Optional[str]:
    """*name* 이 어긴 첫 규칙의 사유 — 어기지 않았으면 None."""
    if not name:
        return LABEL_EMPTY
    if len(name) > LABEL_MAX_CHARS:
        return LABEL_TOO_LONG
    if name != name.strip():
        return LABEL_EDGE_SPACE
    if any(_is_control(character) for character in name):
        return LABEL_CONTROL_CHARACTER
    if any(separator in name for separator in LABEL_SEPARATORS):
        return LABEL_SEPARATOR
    return None


def checked_label(name: str) -> str:
    """규칙을 지킨 *name* 그대로 — 어기면 :class:`LabelRefused`."""
    fault = label_fault(name)
    if fault is not None:
        logger.warning("store label refused — name=%r why=%s", name, fault)
        raise LabelRefused(fault, name)
    return name


def label_from_directory_name(directory_name: str) -> Tuple[Optional[str], bool]:
    """디렉터리 이름에서 기본 이름 — (이름, 고쳤는가). 쓸 수 있는 글자가 없으면 (None, True).

    구분자와 제어문자는 ``-`` 로 바꾸고, 앞뒤 공백을 걷고, 64자로 자른다. 바뀐 것이 있으면 둘째 칸이 참이다.
    """
    replaced = "".join(
        "-" if (character in LABEL_SEPARATORS or _is_control(character)) else character
        for character in directory_name
    )
    trimmed = replaced.strip()[:LABEL_MAX_CHARS].strip()
    adjusted = trimmed != directory_name
    if not trimmed:
        return None, True
    return checked_label(trimmed), adjusted


def read_label(connection: sqlite3.Connection) -> Optional[StoreLabel]:
    """저장된 이름 — 행이 없으면 None(«이름 없음»)."""
    row = connection.execute(
        "SELECT name, set_at, set_by FROM store_label WHERE singleton = 1"
    ).fetchone()
    if row is None:
        return None
    return StoreLabel(str(row[0]), float(row[1]), str(row[2]))


def write_label_if_absent(
    connection: sqlite3.Connection, name: str, set_by: str, at: float
) -> bool:
    """이름이 없을 때만 *name* 을 쓴다 — 썼으면 참. 열린 쓰기 트랜잭션 안에서만 돈다."""
    _require_transaction(connection)
    checked_label(name)
    cursor = connection.execute(
        "INSERT OR IGNORE INTO store_label (singleton, name, set_at, set_by) VALUES (1, ?, ?, ?)",
        (name, at, set_by),
    )
    wrote = cursor.rowcount == 1
    logger.info("store label %s — name=%r set_by=%s", "written" if wrote else "kept", name, set_by)
    return wrote


def rename_label(
    connection: sqlite3.Connection, name: str, set_by: str, at: float
) -> StoreLabel:
    """이름을 *name* 으로 바꾼다(없으면 세운다) — 열린 쓰기 트랜잭션 안에서만 돈다."""
    _require_transaction(connection)
    checked_label(name)
    before = read_label(connection)
    connection.execute(
        "INSERT INTO store_label (singleton, name, set_at, set_by) VALUES (1, ?, ?, ?)"
        " ON CONFLICT(singleton) DO UPDATE SET name = excluded.name,"
        " set_at = excluded.set_at, set_by = excluded.set_by",
        (name, at, set_by),
    )
    logger.info(
        "store label renamed — from=%r to=%r set_by=%s",
        None if before is None else before.name, name, set_by,
    )
    return StoreLabel(name, at, set_by)


def _require_transaction(connection: sqlite3.Connection) -> None:
    if not connection.in_transaction:
        raise RuntimeError("a store label write requires an open write transaction")


def _is_control(character: str) -> bool:
    code = ord(character)
    return code < 0x20 or code == 0x7F or 0x80 <= code < 0xA0


__all__ = [
    "LABEL_DDL",
    "LABEL_MAX_CHARS",
    "LABEL_TABLE",
    "LabelRefused",
    "SET_BY_INSTALLER",
    "StoreLabel",
    "checked_label",
    "label_fault",
    "label_from_directory_name",
    "read_label",
    "rename_label",
    "write_label_if_absent",
]
