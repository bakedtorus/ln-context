"""보낸 함의 기준 값 읽기 — 상대마다 마지막 order_no, 쓴 줄이 없으면 0, 표가 없으면 빈 답과 info 줄 —
와 답장의 원래 줄을 쓴 호출자 읽기."""

from __future__ import annotations

import logging
import sqlite3

import pytest

from lncontext.body.project_message import PROJECT_MESSAGE_DDL, ProjectMessageStore

PARTNER = "p" * 32
OTHER = "q" * 32
QUIET = "r" * 32


def _store() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript(PROJECT_MESSAGE_DDL)
    return connection


def test_the_last_order_is_per_partner_and_zero_for_a_partner_written_to_never() -> None:
    connection = _store()
    try:
        messages = ProjectMessageStore(connection)
        messages.append("b" * 32, PARTNER, 1, None, None, None, 2.0, "둘째 대화")
        messages.append("c" * 32, OTHER, 1, None, None, None, 0.5, "다른 상대")
        messages.append("a" * 32, PARTNER, 1, None, None, None, 1.0, "첫 대화")

        last = messages.last_orders_to([PARTNER, OTHER, QUIET, PARTNER])
    finally:
        connection.close()

    assert last == {PARTNER: 3, OTHER: 2, QUIET: 0}


def test_a_store_without_the_table_answers_empty_with_an_info_line(caplog: pytest.LogCaptureFixture) -> None:
    connection = sqlite3.connect(":memory:")
    try:
        messages = ProjectMessageStore(connection)
        with caplog.at_level(logging.INFO, logger="lncontext.body.project_message"):
            assert messages.coordinates_after({PARTNER: 0}, 10) == ()
            assert messages.last_orders_to([PARTNER]) == {PARTNER: 0}
    finally:
        connection.close()
    assert any("has no project_message table" in record.getMessage() for record in caplog.records)


def test_the_callers_of_own_rows_are_read_and_an_absent_row_is_left_out() -> None:
    connection = _store()
    try:
        messages = ProjectMessageStore(connection)
        messages.append("a" * 32, PARTNER, 1, None, None, "codex:thread-1", 1.0, "물어본 글")
        messages.append("a" * 32, PARTNER, 2, None, None, None, 2.0, "귀속 없는 글")
        callers = messages.callers_of([("a" * 32, 1), ("a" * 32, 2), ("b" * 32, 1), ("a" * 32, 1)])
    finally:
        connection.close()
    assert callers == {("a" * 32, 1): "codex:thread-1", ("a" * 32, 2): None}
