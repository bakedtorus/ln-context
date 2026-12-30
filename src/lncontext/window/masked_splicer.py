"""MaskedSplicer — 보호구역을 **거부하는** 편집 권한의 좁은 문.

블록 필터가 쓰는 편집 권한이다. 밑의 :class:`~lncontext.window.message_splicer.
MessageSplicer` 와 같은 장부(예산·대장)를 쓰되, 보이는 것과 손댈 수 있는 것을
비보호 메시지로 **제한**한다.

★**마스크는 실시간으로 읽는다.** 블록을 앉힐 때 「보호된 것들의 객체 동일성」을
찍어 두는 방식은 못 쓴다 — 필터가 메시지를 사본으로 교체하면(reasoning 제거·
툴콜 제거) 새 dict는 보호 표식은 물려받지만 객체 동일성은 물려받지 않아서, 찍어
둔 집합이 그 사본을 «모르는 것»으로 보고 거부한다. 그래서 매번 메시지에서
표식을 직접 읽는다.

★**거부는 조용하지 않다.** 보호 대상을 편집하려는 시도는 반환값이 아니라 예외로
막는다. 조용히 ``False`` 를 내면 필터는 「예산이 닫혔나 보다」로 읽고 넘어가고,
보호 규약을 어긴 필터가 계속 그 자리에 남는다.
"""

from __future__ import annotations

from typing import List, Sequence

from lncontext.window.matched_message import MatchedMessage
from lncontext.window.message_formatter import Msg
from lncontext.window.message_splicer import MessageSplicer


class MaskedSplicer:
    """비보호 메시지만 보이고 편집되는 제한된 권한."""

    def __init__(self, base: MessageSplicer) -> None:
        self._base = base

    def view(self) -> List[MatchedMessage]:
        """비보호 메시지만 걸러 낸 목록."""
        return [
            target for target in self._base.view() if not target.is_protected()
        ]

    def budget_open(self) -> bool:
        return self._base.budget_open()

    def estimate(self, target: MatchedMessage) -> int:
        return self._base.estimate(target)

    def splice(
        self,
        remove: Sequence[MatchedMessage],
        insert: Sequence[Msg] = (),
        *,
        by: str,
        reason: str,
        budget_gated: bool = True,
    ) -> bool:
        """비보호 대상만 편집한다 — 보호 대상이 섞이면 **올린다**."""
        self._refuse_protected(remove, by)
        return self._base.splice(
            remove,
            insert,
            by=by,
            reason=reason,
            budget_gated=budget_gated,
        )

    @staticmethod
    def _refuse_protected(
        remove: Sequence[MatchedMessage], by: str
    ) -> None:
        for target in remove:
            if target.is_protected():
                raise ValueError(
                    f"«{by}» tried to edit a protected message"
                    f" (ordinal {target.ordinal()}) — protected messages "
                    "do not pass through this splicer"
                )
