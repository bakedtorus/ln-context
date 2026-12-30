"""HardCutoffFilter — 최후의 밸브. **최신부터 목표까지 담고 나머지를 버린다.**

앞의 모든 층이 다 돌았는데도 예산이 안 찼다면 창은 교착 상태다. 이 밸브는
의미를 안 따진다 — 순수한 기계적 보장이다: 최신에서 오래된 쪽으로 걸으며
내부 눈금으로 환산된 목표만큼 담고, 그 뒤로 넘친 것을 버린다.

★**의미 판단이 여기 없는 것이 설계다.** 「무엇이 중요한가」는 상류의 일이고
(툴콜 등급·문서 최신성·항목 좌표), 최후 단계는 오직 예산을 보장한다. v0.2는
이 자리에 «중요한 것은 예산을 넘겨서라도 원문으로 남긴다»를 넣었다가 압축률이
어느 지점 아래로 안 내려가는 바닥을 만들었다 — 그 바닥이 정확히 이 자리에서
살아남던 집합이었다.

★**자르는 단위는 원자다**(:mod:`~lncontext.window.message_atom`). 의미 판단은
여전히 없고 **원자성만** 더해진다: 메시지 하나씩 담고 버리면 절단선이 툴콜 그룹
한가운데 떨어져 주인 없는 결과가 남는데, 그것은 의미의 문제가 아니라 형식의
문제라 최후 방벽도 지켜야 한다.

★**요약 치환(v0.2 Pass 1)은 이식하지 않았다.** 그 자리는 :class:`~lncontext.
window.filter_item_fold.ItemFoldFilter` 가 가져갔다 — 접힌 구간을 대신 기억하는
것은 생성된 요약문이 아니라 눕힌 항목이다.

★**압박이 없으면 비용 0으로 통과한다**: 목표가 창보다 크면 전부 담기고 아무것도
안 버려진다. 밸브가 «항상 도는데 대개 아무 일도 안 하는» 모양인 것이 정상이다.

★**원자 하나는 남는다**(:class:`~lncontext.window.hard_cutoff_budget.
HardCutoffBudget`) — 창을 통째로 비우면 이어 붙일 문맥이 사라진다. 남은 하나가
목표보다 크면 그 사실을 **시끄럽게** 적는다: 밸브가 못 깨는 진짜 교착이다.
"""

from __future__ import annotations

import logging
from typing import List

from lncontext.window.compression_context import CompressionContext
from lncontext.window.hard_cutoff_budget import HardCutoffBudget
from lncontext.window.matched_message import MatchedMessage
from lncontext.window.message_atom import atom_spans
from lncontext.window.message_splicer import MessageSplicer
from lncontext.window.window_filter import WindowFilter

logger = logging.getLogger(__name__)


class HardCutoffFilter(WindowFilter):
    """최신부터 목표까지 원자를 담고 넘친 옛것을 버린다."""

    @property
    def name(self) -> str:
        return "hard_cutoff"

    @property
    def is_emergency(self) -> bool:
        return True

    def apply(self, ctx: CompressionContext) -> None:
        if not ctx.budget().needs_more():
            return
        target = ctx.target_tokens()
        if target <= 0:
            # 창 크기를 모르면 「목표」가 없다 — 아무 수나 정해 버리면 그 수가
            # 곧 조용한 정책이 된다.
            logger.info(
                "hard cutoff — window size unknown, no target can be set"
                " (idle)"
            )
            return
        splicer = ctx.full_window_splicer()
        before = self._tokens(splicer)
        dropped = self._cut(splicer, HardCutoffBudget(target))
        after = self._tokens(splicer)
        self._report(splicer, before, after, target, dropped)

    def _cut(self, splicer: MessageSplicer, budget: HardCutoffBudget) -> int:
        """최신 → 오래된 순으로 **원자를** 담고, 안 담긴 원자를 버린다."""
        window = splicer.view()
        atoms = [
            window[start:stop] for start, stop in _spans_of(window)
        ]
        dropped = 0
        for atom in reversed(atoms):
            if budget.admit(sum(member.token_count() for member in atom)):
                continue
            if splicer.splice(
                atom,
                by=self.name,
                reason="recency_cutoff",
                budget_gated=False,
            ):
                dropped += 1
        return dropped

    @staticmethod
    def _tokens(splicer: MessageSplicer) -> int:
        return sum(matched.token_count() for matched in splicer.view())

    @staticmethod
    def _report(
        splicer: MessageSplicer,
        before: int,
        after: int,
        target: int,
        dropped: int,
    ) -> None:
        remaining: List[MatchedMessage] = splicer.view()
        if len(_spans_of(remaining)) <= 1 and after > target:
            logger.warning(
                "hard cutoff — under target (%d > %d): the newest atom alone "
                "already exceeds the target; the valve cannot split it and "
                "it is kept for continuity",
                after, target,
            )
        logger.info(
            "hard cutoff — %d→%d tokens (target %d) · dropped %d atoms",
            before, after, target, dropped,
        )


def _spans_of(window: List[MatchedMessage]) -> List[tuple[int, int]]:
    return atom_spans(
        [(matched.role(), matched.has_tool_calls()) for matched in window]
    )
