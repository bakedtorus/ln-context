"""HistoryView — 이력열람 창구, 두 단계.

- **1단계 구조 전수**(:meth:`track`) — 판 열 전량 + 이행 사건의 시각 축 병합
  (사유 둘 — 대체이행 ⊥ 재배치 — 을 사건의 ``cause`` 가 구별해 말한다).
  본문 없음·예산 없음(판 한 줄이 상수 크기라 전수가 유계다).
- **2단계 판 좌표 조사**(:meth:`snapshot`) — (번호 + 판 서수) 단건. 범위 밖은 총
  판 수를 동반한 거절(``R-VERSION-ORD``) — **가까운 판으로 갈아끼우지 않는다**.

★**두 단계의 순서가 구조로 강제된다**: 판 좌표는 1단계에서만 나오고, 과거 판은
색인에 없어 검색으로 우회되지 않는다.

★**삭제된 항목도 여기서는 답한다**: 삭제는 현행 창구에서 사라질 뿐 판 열은
남는다 — «삭제된 내용의 도달 수단은 번호 경유 이력열람뿐»이라 이 문을 닫으면
그 내용이 어느 창구로도 안 열린다. 그래서 이 표면의 거절은 **판 열이 아예 없는
번호** 하나뿐이다.

★**커밋하지 않는다·쓰지 않는다** — 조회만 한다.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.history_event import MIGRATION, REVISION, HistoryEvent
from lncontext.body.history_track import HistoryTrack
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.reflection_axis import AxisCarriage, CarriedAxes
from lncontext.body.refusal import Refusal
from lncontext.body.response_bodies import LifetimeLedger
from lncontext.body.write_checks import fix_argument
from lncontext.body.revision_events import revision_column_events
from lncontext.body.version_snapshot import VersionSnapshot
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    TOOL_GET_CHANGELOG_OF_NODE,
    TOOL_GET_NODE_REVISION,
)

logger = logging.getLogger(__name__)

SURFACE = TOOL_GET_CHANGELOG_OF_NODE
# 이력열람은 두 단계가 **다른 문**이다 — 거절이 «어느 문에서 났나»를 그 값
# 하나로만 말하므로, 2단계의 거절이 1단계의 이름으로 나가면 부르는 쪽이 못 고친다.
REVISION_SURFACE = TOOL_GET_NODE_REVISION

# 거절이 가리키는 «고칠 자리» — 두 문이 같은 이름으로 번호와 좌표를 받는다.
NODE_ARGUMENT = "node_no"
ORDINAL_ARGUMENT = "revision_ordinal"


def _absent(item_no: int) -> Refusal:
    """판 열이 아예 없는 번호 — 발급 전이거나 예약 중이다(삭제와 다르다)."""
    return fix_argument(
        "node_absent",
        NODE_ARGUMENT, node_no=item_no, node_state=NODE_STATE_ABSENT
    )


class HistoryView:
    """번호 → 구조 전수 ⊥ 판 좌표 → 그때-판. 두 문이 한 배역이다."""

    def __init__(self, ctx: BodyContext, lifetime: Optional[LifetimeLedger] = None) -> None:
        """*lifetime* 은 닫음 node 의 축에만 쓴다 — 그때-판의 본문은 접지 않는다."""
        self._ctx = ctx
        self._lifetime = lifetime
        self._items = ctx.items()
        self._edges = ctx.edges()

    def axis_of(self, item_no: int) -> CarriedAxes:
        """그 node 가 닫음 node 이면 그 축 — 그때-판의 본문도 축과 함께 나간다."""
        carriage = AxisCarriage(self._ctx, self._lifetime)
        carriage.admits(item_no)
        return carriage.carried()

    # ------------------------------------------------------------ 1단계

    def track(self, item_no: int) -> HistoryTrack:
        """판 열 전량 + 이행 사건을 **시각 축**으로 병합한 구조 전수.

        차례는 시각이고, 같은 시각이면 판을 먼저 세운 뒤 각자의 열 순서를
        따른다(판은 서수·이행은 append 순서) — 단조는 쓰기의 직렬화가 보증
        하지만(프로세스 안은 라이터 큐·프로세스 사이는 파일 잠금),
        같은 op 안에서 눕는 판과 이행은 시각이 같을 수 있다.

        **판 서수는 저장 사실이다**(``item_revision.ordinal``) — 정렬한 열의
        자리로 다시 세지 않는다(그러면 진실이 둘이 된다).
        """
        versions = self._items.versions(item_no)
        if not versions:
            raise ReadRejection(SURFACE, _absent(item_no))
        # 옛 태그는 «그 판 **이전에** 태그를 말한 마지막 판»이다 — 판 열을 앞에서
        # 훑으며 들고 간다(재분류 판이 스스로 나르는 것은 새 태그뿐이라, 옛 태그는
        # 열의 순서에서만 나온다). 그 조립은 최근활동(의 시각 축 창구)과
        # 공유하므로 :mod:`~lncontext.body.revision_events` 한 벌이 진다.
        events: List[HistoryEvent] = list(
            revision_column_events(item_no, versions)
        )
        events.extend(
            HistoryEvent(
                kind=MIGRATION,
                at=migration.at,
                old_parent=migration.old_parent,
                new_parent=migration.new_parent,
                # 사유가 문면을 가른다 — 재배치는 행위자의 동사라
                # «시스템이 재배선했다»가 거짓이 된다. 근거 쌍 접기는
                # MigrationEvent가 한 벌로 진다(반쪽은 거기서 loud).
                ground=migration.ground_pair(),
                cause=migration.cause,
                reason=migration.reason,
            )
            for migration in self._edges.migrations_of(item_no)
        )
        events.sort(
            key=lambda event: (
                event.at,
                0 if event.kind == REVISION else 1,
                event.ordinal if event.ordinal is not None else 0,
            )
        )
        track = HistoryTrack(
            item_no=item_no,
            events=tuple(events),
            total_versions=len(versions),
            is_current=not versions[-1].is_deletion(),
        )
        logger.debug(
            "changelog stage 1 — node %d, %d revisions, %s, %d events, "
            "%d with the validation bypassed",
            track.item_no,
            track.total_versions,
            track.lookup_tag(),
            len(track.events),
            len(track.flaws()),
        )
        return track

    # ------------------------------------------------------------ 2단계

    def snapshot(self, item_no: int, ordinal: int) -> VersionSnapshot:
        """(번호 + 판 서수) 좌표 하나의 그때-판(2단계).

        범위 밖은 **총 판 수를 동반한 거절**이다 — 가까운 판으로 갈아끼우면
        «내가 읽은 것이 무엇인가»가 조용히 달라진다(근사 대체 금지).
        """
        versions = self._items.versions(item_no)
        if not versions:
            raise ReadRejection(REVISION_SURFACE, _absent(item_no))
        total = len(versions)
        revision = self._items.revision_at(item_no, ordinal)
        if revision is None:
            raise ReadRejection(
                REVISION_SURFACE,
                fix_argument(
                    "revision_ordinal_out_of_range",
                    ORDINAL_ARGUMENT,
                    node_no=item_no,
                    expected={"min": 1, "max": total},
                    actual=ordinal,
                ),
            )
        snapshot = VersionSnapshot(
            item_no=item_no,
            ordinal=revision.ordinal,
            verb=revision.verb,
            gist=revision.gist,
            body=revision.body,
            captured_at=revision.captured_at,
            knot_ref=revision.knot_ref,
            knot_disposition=self._disposition_of(revision.knot_ref),
            actor=revision.actor,
            total_versions=total,
            caller_key=revision.caller_key,
        )
        logger.debug(
            "changelog stage 2 — node %d, revision %d/%d, past %s",
            item_no,
            ordinal,
            total,
            snapshot.is_past(),
        )
        if self._lifetime is not None and revision.body:
            self._lifetime.record_read(item_no, revision.ordinal)  # 축의 판정만 이것을 본다.
        return snapshot

    # ------------------------------------------------------------------ 내부

    def _disposition_of(self, knot_no: Optional[int]) -> Optional[str]:
        """근거 매듭의 처분 — 번호만으로 끝내지 않는다(probe 03)."""
        if knot_no is None:
            return None
        current = self._items.current(knot_no)
        return None if current is None else current.disposition
