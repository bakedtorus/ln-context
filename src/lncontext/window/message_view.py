"""MessageView — 메시지 구간을 겉면 열로 **읽는** 축. 쓰기 권한이 없다.

압축의 두 축 중 읽는 쪽이다: 필터는 이 뷰로 **읽고**
:class:`~lncontext.window.masked_splicer.MaskedSplicer` 로 **편집을 청한다**.
필터가 원 리스트를 직접 훑으면 스키마 지식이 필터마다 번지고, 직접 수술하면
예산과 기록이 우회된다.

★**사본이 아니라 얇은 뷰다**: 밑의 리스트를 그대로 보므로 splice가 그 리스트를
바꾸면 다음 순회에 반영된다. 그래서 **순회 중 splice는 금지**다 — 지울 것을
먼저 모아 두고(materialize) 그 다음에 청한다. 이 규율을 어기면 지운 만큼 뒤가
앞으로 당겨져 한 칸씩 건너뛴다(``filter_doc_stale`` 의 그 자리).
"""

from __future__ import annotations

from typing import Iterator, List

from lncontext.window.matched_message import MatchedMessage
from lncontext.window.message_formatter import MessageFormatter, Msg
from lncontext.window.tool_group import ToolGroup


class MessageView:
    """구간 하나를 :class:`MatchedMessage` 열로 보는 상수 뷰."""

    def __init__(
        self, region: List[Msg], formatter: MessageFormatter
    ) -> None:
        self._region = region
        self._formatter = formatter

    def __iter__(self) -> Iterator[MatchedMessage]:
        for msg in self._region:
            if isinstance(msg, dict):
                yield MatchedMessage(msg, self._formatter)

    def each(self) -> List[MatchedMessage]:
        """지금 이 순간의 겉면 목록(materialize) — splice 전에 부른다."""
        return list(self)

    def count(self) -> int:
        return sum(1 for msg in self._region if isinstance(msg, dict))

    def is_empty(self) -> bool:
        return self.count() == 0

    def tool_groups(self) -> List[ToolGroup]:
        """이 구간의 assistant 툴콜 그룹들 — 접기의 원자 단위."""
        return ToolGroup.collect_from(self.each())
