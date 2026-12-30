"""RepeatedWorkStaleFilter — 되풀이된 **유저 마커 턴**의 옛 판을 걷는다.

같은 유저 턴이 여러 번 오는 일이 있다(«계속»·«진행해»·자동화 트리거·상태
재확인). 그 턴 자체는 신호일 뿐 내용이 없고, 되풀이될수록 창에 같은 글자가
쌓인다. 그래서 유저 턴의 **내용 해시**로 묶고, 같은 키가 여러 번 나오면 가장
나중 것만 남기고 앞의 **유저 마커만** 걷는다.

★**assistant 응답은 불가침이다.** 유저의 말이 같아도 그에 대한 응답은 매번
다른 실제 작업이다. 뭉치 전체를 걷으면 «계속» 같은 무해한 반복 뒤에 있던
고유한 작업이 통째로 사라진다.

★**선별자는 반복 그 자체다.** 사람이 설계를 말하는 턴은 내용이 매번 달라서
애초에 묶이지 않는다 — 별도의 휴리스틱이 필요 없고, 그래서 오검출도 없다.

★**마커는 유저 메시지라 툴콜 짝을 안 건드린다** — 고아 도구 결과를 만들 수 없다.

★**순서를 모르면 보존한다**: 순서가 안 찍힌 뭉치는 어느 것이 최신인지 못
정하므로 아무것도 안 걷는다(모르는 것을 지우지 않는다).
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

from lncontext.window.block_axes import BlockAxes
from lncontext.window.block_axis_filter import BlockAxisFilter
from lncontext.window.matched_message import MatchedMessage
from lncontext.window.message_ordinal import UNKNOWN_ORDINAL

logger = logging.getLogger(__name__)


class _WorkCluster:
    """유저 턴 하나 + 그 뒤의 응답들. 동일성 = 유저 턴의 내용 해시."""

    def __init__(self, user: MatchedMessage) -> None:
        self._user = user
        self._members: List[MatchedMessage] = [user]

    def add(self, matched: MatchedMessage) -> None:
        self._members.append(matched)

    def key(self) -> str:
        return self._user.content_key()

    def ordinal(self) -> int:
        return self._user.ordinal()

    def marker(self) -> Optional[MatchedMessage]:
        """걷을 수 있는 유저 마커 — 보호구역이면 없다."""
        return None if self._user.is_protected() else self._user


class RepeatedWorkStaleFilter(BlockAxisFilter):
    """같은 내용의 유저 마커 중 최신 외를 걷는다."""

    @property
    def name(self) -> str:
        return "repeated_work"

    def _run(self, axes: BlockAxes) -> None:
        splicer = axes.splicer()
        # 편집 전에 확정한다(lazy view 규율).
        stale = self._stale_markers(self._clustered(axes))
        pruned = 0
        for matched in stale:
            if splicer.splice(
                [matched], by=self.name, reason="repeated_user_marker"
            ):
                pruned += 1
        if pruned:
            logger.info(
                "repeated user turn — dropped %d stale markers", pruned
            )

    @staticmethod
    def _clustered(axes: BlockAxes) -> List[_WorkCluster]:
        """블록을 ``{유저 턴 → 다음 유저 턴}`` 뭉치로 나눈다.

        첫 유저 턴 앞의 메시지들은 어느 뭉치에도 안 든다 — 묶이지 않으므로
        걷히지도 않는다.
        """
        clusters: List[_WorkCluster] = []
        current: Optional[_WorkCluster] = None
        for matched in axes.view():
            if matched.is_user():
                current = _WorkCluster(matched)
                clusters.append(current)
            elif current is not None:
                current.add(matched)
        return clusters

    def _stale_markers(
        self, clusters: List[_WorkCluster]
    ) -> List[MatchedMessage]:
        grouped: Dict[str, List[_WorkCluster]] = {}
        for cluster in clusters:
            grouped.setdefault(cluster.key(), []).append(cluster)
        stale: List[MatchedMessage] = []
        for group in grouped.values():
            stale.extend(self._stale_of(group))
        return stale

    @staticmethod
    def _stale_of(group: List[_WorkCluster]) -> List[MatchedMessage]:
        """한 키의 뭉치들 중 최신을 뺀 나머지의 유저 마커."""
        orderable = [
            cluster
            for cluster in group
            if cluster.ordinal() != UNKNOWN_ORDINAL
        ]
        if len(orderable) < 2:
            return []
        newest = max(orderable, key=lambda cluster: cluster.ordinal())
        found: List[MatchedMessage] = []
        for cluster in orderable:
            if cluster is newest:
                continue
            marker = cluster.marker()
            if marker is not None:
                found.append(marker)
        return found
