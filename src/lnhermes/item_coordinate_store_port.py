"""StoreItemCoordinatePort — 창 압축이 묻는 좌표를 **저장소가** 답하는 자리.

:class:`~lncontext.window.item_coordinate_port.ItemCoordinatePort` 의 실물이다.
형과 값 객체는 창 패키지에 있고 구현체는 여기 있어, 창은 여전히 저장소를 import
하지 않는다.

★**경로만 쥔다 — 살아 있는 연결을 안 쥔다.** 이 포트는 창 엔진 안에 앉고 그
엔진은 에이전트마다 ``deepcopy`` 된다(:meth:`~lnhermes.window_context_engine.
WindowContextEngine.__deepcopy__`). 연결을 칸에 쥐면 그 복제가 sqlite 객체에
걸려 실패하고, 실패한 복제는 호스트를 **내장 압축기로 조용히 되돌린다**(앞
세대가 ``threading.RLock`` 으로 겪은 자리). 경로와 부류 표는 순수 값이라
사본이 원본과 같은 저장소를 그대로 본다.

★**연결은 호출마다 열고 그 호출 안에서 닫는다.** 압축은 창이 넘칠 때만 도는
드문 사건이라 연결 하나의 수명이 그 한 번이면 족하고, 대신 **닫는 자리가
명시적**이다 — 게이트웨이는 오래 사는 프로세스라 안 닫은 읽기 연결은 압축마다
하나씩 쌓이고 그 사이 WAL이 안 접힌다.

★**조회원 셋만 세운다**(:class:`~lncontext.body.item_store.ItemStore` ·
:class:`~lncontext.body.edge_store.EdgeStore` · :class:`~lncontext.body.
projection.Projection`). :class:`~lncontext.body.body_context.BodyContext` 를
쓰지 않는 이유는 그 봉투가 **라이터 소유의 쓰기 자원**(번호 발급기·예약 초안
장부·쓰기 검증기)까지 데리고 서는데 여기서 쓰는 것은 조회원 셋뿐이고, 그 봉투에
연결을 반납하는 문이 없기 때문이다. 연결을 여는 문은 표면이 쓰는 그 문
(:func:`~lncontext.store.sqlite_database.open_database` — WAL·busy_timeout 한
벌)을 그대로 쓴다. **스키마는 안 세운다**: DDL은 쓰기이고, 이 포트는 읽기다.

★**전체 성공 아니면 «불가와 사유»다.** 저장소 부재·열기 실패·조회 중 구조
오류가 있으면 부분 좌표를 내지 않고 :meth:`~lncontext.window.
item_coordinate_port.ItemCoordinateAnswer.unavailable` 로 답한다 — 반쯤 아는
계층으로 접으면 «가끔 엉뚱한 구간이 접힌다»가 되고 그 어긋남은 접힌 뒤에야
드러난다.

★**부류는 저장소 없이도 답한다.** 정본은 표면 카탈로그의 부류 열
(:func:`~lncontextservice.surface.tool_catalog.tool_classes`)이고, 그 표 밖의 이름만
창 패키지의 기본 표로 이어서 묻는다 — 지금 창에 남아 있는 **옛 이름**
(``register_item``·``pinpoint``·``recall`` …)이 그 자리에 산다.

★**로그는 이 층이 아는 것만 적는다.** «있음/없음»과 그 사유는 구간 표가 이미
제 줄로 적으므로(:meth:`~lncontext.window.access_segment_table.
AccessSegmentTable.of`), 이 줄이 더하는 것은 **어느 저장소가 답했나**와 실패의
traceback이다 — 같은 사실을 두 줄에 적지 않는다.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from typing import Dict, Optional, Sequence

from lncontext.store.sqlite_database import open_database
from lncontextservice.surface.item_coordinates import read_item_coordinates
from lncontextservice.surface.tool_catalog import tool_classes
from lncontext.window.item_coordinate_port import (
    ItemCoordinate,
    ItemCoordinateAnswer,
    classify_by_default_table,
)
from lnhermes.session_store import SessionStore

logger = logging.getLogger(__name__)


class StoreItemCoordinatePort:
    """저장소 하나에 붙은 좌표 포트 — 경로와 부류 표만 쥔다."""

    def __init__(self, store: SessionStore) -> None:
        """붙은 저장소에서 **경로를 뽑아 둔다** — 부재인 자리는 여기 오지 않는다.

        부재의 포트는 :class:`~lncontext.window.item_coordinate_port.
        UnavailableItemCoordinatePort` 이고, 그 갈림은 어댑터가 세션 시작에서
        정한다. 여기서 부재를 또 다루면 «사유를 쥔 부재»가 두 모양이 된다.
        """
        database_path, _cache_path = store.paths()
        self._database_path = database_path
        # 표를 한 번 떠 온다 — 압축마다 카탈로그를 다시 조립하지 않는다(문면
        # 전량의 조립은 이 물음의 답과 무관한 비용이다).
        self._classes: Dict[str, str] = dict(tool_classes())

    def database_path(self) -> str:
        """이 포트가 묻는 저장소 — 로그와 시험이 읽는다."""
        return self._database_path

    # ---------------------------------------------------------------- 좌표

    def coordinates(self, numbers: Sequence[int]) -> ItemCoordinateAnswer:
        """번호 묶음 → 번호마다의 좌표. **전체 성공 아니면 불가와 사유**."""
        asked = sorted({int(number) for number in numbers})
        if not asked:
            return ItemCoordinateAnswer.of({})
        if not os.path.exists(self._database_path):
            # ★**열어서 만들지 않는다**: sqlite는 없는 파일을 만들며 열리므로,
            # 여기서 그냥 열면 이 읽기가 빈 저장소를 **낳는다**. 세우는 것은
            # 표면의 일이고 이 층은 없는 것을 없다고 말한다.
            return self._unavailable(
                f"the store file does not exist yet — {self._database_path}", None
            )
        connection: Optional[sqlite3.Connection] = None
        try:
            connection = open_database(self._database_path)
            found = self._read(connection, asked)
        except Exception as failed:  # noqa: BLE001 — 부분 좌표를 안 쓴다.
            return self._unavailable(
                f"reading the store {self._database_path} failed — {failed}",
                failed,
            )
        finally:
            self._reclaim(connection)
        # 조회한 번호 수와 미해석 수는 구간 표가 제 줄로 적는다 — 이 줄이 더하는
        # 것은 **어느 저장소가 답했나** 하나다(같은 사실을 두 줄에 안 적는다).
        logger.info(
            "node coordinate port — available · store %s",
            self._database_path,
        )
        return ItemCoordinateAnswer.of(found)

    def classify_tool(self, bare_name: str) -> str:
        """접두를 뗀 도구 이름 → 접근점·탐색·일반. **저장소 없이도 답한다**.

        카탈로그의 부류 열이 먼저고, 그 표 밖의 이름만 창 패키지의 기본 표가
        받는다(은퇴한 옛 이름들이 그 자리다 · 표 밖은 일반).
        """
        name = bare_name.strip()
        found = self._classes.get(name)
        if found is not None:
            return found
        return classify_by_default_table(name)

    # ---------------------------------------------------------------- 내부

    def _read(
        self, connection: sqlite3.Connection, asked: Sequence[int]
    ) -> Dict[int, ItemCoordinate]:
        """열린 연결 하나로 번호 전량의 좌표를 뜬다 — 조회는 표면의 한 함수다.

        공용 서버의 내부 API 와 **같은 조회**를 쓴다(:func:`~lncontextservice.surface.
        item_coordinates.read_item_coordinates`) — 두 벌이면 같은 번호에 두 좌표가
        생긴다.
        """
        return read_item_coordinates(connection, asked)

    def _unavailable(
        self, reason: str, failed: Optional[BaseException]
    ) -> ItemCoordinateAnswer:
        """불가 하나 — 사유는 답이 나르고, traceback만 이 자리에 남는다."""
        if failed is None:
            logger.warning("node coordinate port — unavailable · %s", reason)
        else:
            logger.exception(
                "node coordinate port — unavailable · reading the store %s failed",
                self._database_path,
            )
        return ItemCoordinateAnswer.unavailable(reason)

    def _reclaim(self, connection: Optional[sqlite3.Connection]) -> None:
        """열었으면 되돌리고 닫는다 — 읽기만 했어도.

        sqlite는 ``SELECT`` 로도 읽기 트랜잭션을 열고, 그것을 쥔 채 두면 그 사이
        라이터가 WAL을 못 접는다. 닫기가 실패해도 압축은 죽이지 않되(이 실패는
        좌표의 정확성과 무관하다) 조용히 넘기지도 않는다.
        """
        if connection is None:
            return
        try:
            connection.rollback()
            connection.close()
        except Exception:  # noqa: BLE001 — 반납 실패는 답을 안 바꾼다.
            logger.exception(
                "node coordinate port — the read connection could not be closed · "
                "store %s",
                self._database_path,
            )


__all__ = ["StoreItemCoordinatePort"]
