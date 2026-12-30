"""The project message box's order column laid into an older store.

Moved out of ``schema`` as it was, so that file stays within its size row.

``schema.install_schema`` calls it in its install transaction, as before.
"""

from __future__ import annotations

import logging
import sqlite3

from lncontext.body.project_message import PROJECT_MESSAGE_DDL, PROJECT_MESSAGE_TABLE

logger = logging.getLogger("lncontext.body.schema")


_PROJECT_MESSAGE_ORDER_INDEX = "project_message_by_partner_order"


def upgrade_project_message_order(connection: sqlite3.Connection) -> bool:
    """보낸 함 표에 저장소의 차례 열 ``order_no`` 를 세운다 — 다시 세웠으면 참.

    표식은 ``order_no`` 칸의 부재다. 옛 표는 복합 기본 키라 rowid가 삽입 차례이므로, 새 표에 rowid 오름차순으로
    옮긴 ``order_no`` 는 커밋 차례와 같다. 행 수가 갈리면 옮기지 않고 죽는다. 상대·차례 색인은 DDL 스크립트가 옛
    표에서 먼저 돌아 그 자리에서 죽으므로 여기서 세운다 — 새 저장소에서도 이 함수가 세운다.
    """
    columns = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({PROJECT_MESSAGE_TABLE})")}
    rebuilt = False
    if columns and "order_no" not in columns:
        staging = f"{PROJECT_MESSAGE_TABLE}_upgraded"
        kept = ("thread_id", "partner_store_id", "seq", "reply_to_seq", "author_text", "caller_key", "sent_at",
                "body_text")
        before = int(connection.execute(f"SELECT COUNT(*) FROM {PROJECT_MESSAGE_TABLE}").fetchone()[0])
        connection.execute(f"DROP TABLE IF EXISTS {staging}")
        create = PROJECT_MESSAGE_DDL.split(";")[0].replace(
            f"CREATE TABLE IF NOT EXISTS {PROJECT_MESSAGE_TABLE} (", f"CREATE TABLE {staging} (", 1)
        connection.execute(create)
        connection.execute(
            f"INSERT INTO {staging} (order_no, {', '.join(kept)})"
            f" SELECT rowid, {', '.join(kept)} FROM {PROJECT_MESSAGE_TABLE} ORDER BY rowid"
        )
        moved = int(connection.execute(f"SELECT COUNT(*) FROM {staging}").fetchone()[0])
        if moved != before:
            raise RuntimeError(
                f"the order upgrade of {PROJECT_MESSAGE_TABLE} lost rows: {before} -> {moved}. That is lost "
                "history, so the upgrade stops and the old table stays."
            )
        connection.execute(f"DROP TABLE {PROJECT_MESSAGE_TABLE}")
        connection.execute(f"ALTER TABLE {staging} RENAME TO {PROJECT_MESSAGE_TABLE}")
        logger.info("schema upgrade — %s rebuilt with order_no in commit order (%d rows moved as they were)",
                    PROJECT_MESSAGE_TABLE, moved)
        rebuilt = True
    if columns:
        connection.execute(f"CREATE INDEX IF NOT EXISTS project_message_by_partner"
                           f" ON {PROJECT_MESSAGE_TABLE} (partner_store_id, thread_id)")
        connection.execute(f"CREATE INDEX IF NOT EXISTS {_PROJECT_MESSAGE_ORDER_INDEX}"
                           f" ON {PROJECT_MESSAGE_TABLE} (partner_store_id, order_no)")
    return rebuilt


__all__ = ["upgrade_project_message_order"]
