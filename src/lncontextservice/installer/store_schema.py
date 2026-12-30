"""store_schema — 설치기 걸음이 로컬 저장소를 열 때 형태를 세우는 한 자리.

정의는 저장소가 쥐고 있다 — 형태를 세우는 일은 파일의 정의를 읽지 않는다. 정의의 판이 없는 저장소(이행
앞)는 여기서 열리지 않고, 이행의 걸음(:mod:`~lncontextservice.installer.stage_definition_step`)이 먼저 돈다.
"""

from __future__ import annotations

import sqlite3

from lncontext.body.schema import install_schema


def install_store_schema(connection: sqlite3.Connection) -> None:
    """*connection* 의 저장소에 형태를 세운다 — 판 없는 저장소면 거절이 그대로 올라온다."""
    install_schema(connection)


__all__ = ["install_store_schema"]
