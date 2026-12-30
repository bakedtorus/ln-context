"""ToolGroup — assistant 툴콜 메시지 하나 + 그 뒤에 붙은 결과 메시지들.

**접기의 원자 단위**다. 호출과 결과가 따로 지워지면 창에는 결과 없는 호출이나
주인 없는 결과가 남는데, 그 상태는 대개의 호스트에서 오류이거나 모델을 헷갈리게
한다. 그래서 그룹은 **한 번의 splice**로 통째로 처리된다 — 예산이 중간에
닫혀도 반쪽이 남을 수 없다.

★**멤버는 겉면 참조다**: 인덱스가 아니라 :class:`~lncontext.window.
matched_message.MatchedMessage` 를 쥔다. 인덱스는 앞에서 한 번만 지워도 낡는데,
그 낡음은 «엉뚱한 메시지가 지워졌다»로만 드러난다.

★**최신성 판정은 밖의 표에서 온다**: :meth:`is_stale` 은 창 유래
:class:`~lncontext.window.file_recency_table.FileRecencyTable` 을 받아 묻는다.
그룹이 스스로 창을 다시 훑으면 필터마다 O(창) 재스캔이 붙고, 편집으로 줄어든
창을 훑는 순간 판정이 달라진다.
"""

from __future__ import annotations

from typing import List, Sequence

from lncontext.window.file_recency_table import FileRecencyTable
from lncontext.window.item_coordinate_port import (
    TOOL_ACCESS,
    TOOL_GENERAL,
    TOOL_SEARCH,
    ItemCoordinatePort,
)
from lncontext.window.item_harvest import bare_tool_name, harvest_item_numbers
from lncontext.window.matched_message import MatchedMessage

# 최신성을 따지는 op — ``patch`` 는 **뺀다**. patch는 파일을 통째로 다시 읽거나
# 쓴 것이 아니라 부분 수정이라, 뒤에 다른 op가 있다고 해서 이 턴의 내용이
# 무의미해졌다고 볼 수 없다(문서 stale은 반대로 patch를 포함한다 — 정책이 다르다).
STALENESS_OPS = frozenset({"read_file", "write_file"})


class ToolGroup:
    """assistant{tool_calls} 하나와 그 결과들."""

    def __init__(
        self,
        assistant: MatchedMessage,
        tool_results: Sequence[MatchedMessage],
        tier: str,
    ) -> None:
        self._assistant = assistant
        self._tool_results = list(tool_results)
        self._tier = tier

    # ---------------------------------------------------------------- 멤버

    def assistant(self) -> MatchedMessage:
        return self._assistant

    def tool_results(self) -> List[MatchedMessage]:
        return list(self._tool_results)

    def members(self) -> List[MatchedMessage]:
        """호출 + 결과 전부 — 원자 splice의 대상."""
        return [self._assistant, *self._tool_results]

    def has_protected_member(self) -> bool:
        """멤버 중 하나라도 보호구역이면 그룹 전체를 남긴다(원자성)."""
        return any(member.is_protected() for member in self.members())

    # ---------------------------------------------------------------- 부류

    def tool_class(self, port: ItemCoordinatePort) -> str:
        """이 그룹의 부류 — 접근점 ▷ 탐색 ▷ 일반 순으로 이긴다.

        ★**원자성이 부류보다 강하다**: 접근점 도구가 하나라도 섞이면 그룹 전체가
        접근점이다. 반쪽만 남기는 편이 언제나 더 나쁘기 때문이다. 접근점이 없고
        탐색이 있으면 탐색이다 — 접히는 순서는 일반과 같고, 다른 것은 사라진
        결과의 번호를 마커로 남기느냐뿐이다.
        """
        classes = [
            port.classify_tool(bare_tool_name(name))
            for name in self._assistant.tool_names()
        ]
        if TOOL_ACCESS in classes:
            return TOOL_ACCESS
        if TOOL_SEARCH in classes:
            return TOOL_SEARCH
        return TOOL_GENERAL

    def result_numbers(self) -> List[int]:
        """이 그룹의 결과들이 나르는 항목 번호 — 지우기 **전에** 줍는다."""
        found: List[int] = []
        for result in self._tool_results:
            found.extend(harvest_item_numbers(result.content_text()))
        return sorted(set(found))

    # ---------------------------------------------------------------- 등급

    def tier(self) -> str:
        return self._tier

    def is_tier(self, tier: str) -> bool:
        return self._tier == tier

    # ------------------------------------------------------------ 파일 최신성

    def staleness_paths(self) -> List[str]:
        """최신성을 따질 경로들 — read/write op만(patch 제외)."""
        return [
            path.strip()
            for path, op in self._assistant.file_operations()
            if op in STALENESS_OPS and path.strip()
        ]

    def is_stale(self, recency: FileRecencyTable) -> bool:
        """겨눈 경로 **전부**에 더 나중의 op가 있는가.

        하나라도 이 그룹이 마지막이면 신선하다 — 그 파일의 현재 모습을 아는
        유일한 자리이기 때문이다. 경로가 없으면 신선하다(따질 것이 없다).
        """
        paths = self.staleness_paths()
        if not paths:
            return False
        ordinal = self._assistant.ordinal()
        return all(recency.is_superseded(ordinal, path) for path in paths)

    # ---------------------------------------------------------------- 수집

    @classmethod
    def collect_from(
        cls, matched: Sequence[MatchedMessage]
    ) -> List["ToolGroup"]:
        """겉면 열에서 모든 툴콜 그룹을 찾는다 — 인접성으로 묶는다.

        assistant가 툴콜을 나르면 그 뒤에 이어지는 ``tool`` 역할 메시지들이 그
        그룹의 결과다. 결과가 하나도 안 붙은 호출도 그룹이다(호스트가 아직 안
        붙였거나 앞선 압축이 결과만 지운 경우 — 그래도 접기 단위는 같다).
        """
        groups: List["ToolGroup"] = []
        for index, message in enumerate(matched):
            if message.role() != "assistant" or not message.has_tool_calls():
                continue
            results: List[MatchedMessage] = []
            cursor = index + 1
            while (
                cursor < len(matched)
                and matched[cursor].role() == "tool"
            ):
                results.append(matched[cursor])
                cursor += 1
            groups.append(cls(message, results, message.tier()))
        return groups
