"""ItemCoordinatePort — 창 패키지가 **저장소를 아는 유일한 자리**.

:class:`~lncontext.window.message_formatter.MessageFormatter` 가 호스트 스키마의
유일한 자리이듯, 이 포트가 저장소 지식의 유일한 자리다. 창 패키지는 여전히
저장소 본체를 import 하지 않는다 — 여기 있는 것은 **형과 값 객체와 가짜 구현체**
뿐이고, 진짜 구현체는 어댑터에 산다.

포트가 답하는 물음은 둘이다:

1. :meth:`ItemCoordinatePort.coordinates` — 번호 묶음을 주면 번호마다
   현행·물러남·삭제됨·미상을 가르고, 현행이면 현재 축의 조상 사슬을 가까운 순으로
   (자기 자신은 빼고 프로젝트 루트에서 끝난다)와 현행 판 수를, 물러남이면 살아
   있는 후계의 번호와 **후계의 사슬**을 답한다. 삭제됨과 미상은 사슬도 판 수도
   없다.
2. :meth:`ItemCoordinatePort.classify_tool` — 접두를 뗀 도구 이름을
   접근점·탐색·일반 셋 중 하나로 가른다.

★**저장소 물음은 전체 성공 아니면 «불가와 사유»다**(:class:`ItemCoordinateAnswer`).
부재·연결 실패·조회 중 구조 오류가 있으면 **부분 좌표를 쓰지 않는다**: 반쯤 아는
계층으로 접으면 «가끔 엉뚱한 구간이 접힌다»가 되고, 그 어긋남은 접힌 뒤에야
드러난다. 불가면 좌표를 읽는 세 층(구간 접기·옛 판 제거·뼈대 프룬)이 이번 압축에서
무동작하고 그 사유가 경고로 적힌다.

★**부류 판정만은 저장소 없이도 답한다.** 접근점 면제와 탐색 마커는 저장소가
없어도 서야 하는 규율이라(둘 다 창 안의 사실만으로 성립한다), 부류 표는 저장소
바깥에 산다. **부류의 정본은 표면 카탈로그의 부류 열**이고, 여기 있는
:data:`DEFAULT_TOOL_CLASSES` 는 **어댑터가 없을 때의 기본값**이다 — 카탈로그를
쥔 구현체는 그 열로 답하고 이 표를 안 본다. 표가 필터가 아니라 포트 쪽에 있는
이유도 그것이다: 필터에 두면 카탈로그를 꽂아도 필터의 사본이 계속 이긴다.

★**접근점은 번호를 지목한 의도의 표현이다.** ``get_nodes`` 와 쓰기 문(확정 넷·
정정·대체·이동 둘·삭제)이 그것이다. 이동과 삭제가 접근점인 이유는 그 호출이
번호를 알고 부른 것이기 때문이고, ``create_draft`` 가 탐색인 이유는 그 결과가
«지금 가까이 있는 것»의 스냅샷이고 그 번호가 아직 node가 아니기 때문이다.
``export_to_backup`` 은 번호를 안 나르므로 좌표를 만들 수 없어 **일반 도구**다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional, Protocol, Sequence, Tuple

from lncontext.interface_text import (
    LOOKUP_CURRENT,
    LOOKUP_DELETED,
    STATE_SUPERSEDED,
    STATE_UNKNOWN,
)

# 번호 하나의 상태 넷 — 값의 정본은 카탈로그의 토큰이다(같은 낱말이 두 자리에
# 적히면 그중 하나가 낡는다). 이 이름들은 창 패키지 안의 별칭일 뿐이다.
ITEM_LIVING = LOOKUP_CURRENT
ITEM_SUPERSEDED = STATE_SUPERSEDED
ITEM_DELETED = LOOKUP_DELETED
ITEM_UNKNOWN = STATE_UNKNOWN

# 도구 부류 셋 — 창 안에서만 도는 표시 어휘다.
TOOL_ACCESS = "access"
TOOL_SEARCH = "search"
TOOL_GENERAL = "general"

# 사유를 안 준 자리의 표기 — 빈 문자열로 두면 «사유 없음»과 «사유 미기재»가
# 같은 얼굴이 된다.
REASON_NOT_RECORDED = "reason not recorded"

# 접근점 중에서도 «읽기»인 문 — 구간을 **여는** 쪽이다. 옛 이름이 함께 서는
# 이유는 창에 남아 있는 옛 전사가 그 이름을 나르기 때문이다(구간의 성격은 그
# 호출이 무엇을 했나로 정해지고, 그 사실은 이름이 바뀌어도 안 바뀐다).
NODE_LOOKUP_TOOLS: Tuple[str, ...] = ("get_nodes", "pinpoint")

# 어댑터가 없을 때의 기본 부류 표. 정본은 표면 카탈로그의 부류 열이고, 여기
# 실린 것은 **은퇴한 옛 이름**이다 — 카탈로그는 «지금 열려 있는 문»만 싣는데
# 창에는 옛 전사가 남아 있어, 그 이름의 부류를 잃으면 옛 구간이 조용히 접힌다.
DEFAULT_TOOL_CLASSES: Mapping[str, str] = {
    # 접근점 — 번호를 지목한 의도의 표현.
    "pinpoint": TOOL_ACCESS,
    "register_reserved_item": TOOL_ACCESS,
    "register_edited_item": TOOL_ACCESS,
    "register_item": TOOL_ACCESS,
    "modify_item": TOOL_ACCESS,
    "supersede_with_existing": TOOL_ACCESS,
    "relocate_item": TOOL_ACCESS,
    "delete_item": TOOL_ACCESS,
    # 0.3이 세웠다가 내린 두 문 — 창에 남은 옛 전사가 이 이름을
    # 나르므로 부류는 여기 남는다.
    "amend_resolved_node": TOOL_ACCESS,
    "delete_leaf": TOOL_ACCESS,
    # 탐색 — 질의를 다시 던지면 재현되는 스냅샷.
    "recall": TOOL_SEARCH,
    "hierarchy": TOOL_SEARCH,
    "link_graph": TOOL_SEARCH,
    "history": TOOL_SEARCH,
    "recent_activity": TOOL_SEARCH,
    "reserve_item": TOOL_SEARCH,
    # 0.3 안에서 갈린 이름 둘 — 같은 열을 번호로 자르는 문과 시각
    # 으로 자르는 문이 대상어를 나눠 쓰게 되면서 옛 이름이 물러났다. 창에 남은
    # 옛 전사가 이 이름을 나르므로 부류는 여기 남는다.
    "get_node_changelog": TOOL_SEARCH,
    "get_latest_changes": TOOL_SEARCH,
    # 일반 — 그 시절에도 번호를 안 나르던 이름들. 표 밖 규칙과 같은 답이지만
    # **옛 이름 전량이 이 표에 적혀 있다**는 사실을 시험이 읽을 수 있게 선다.
    "version": TOOL_GENERAL,
    "cancel_reservation": TOOL_GENERAL,
    "export_backup": TOOL_GENERAL,
}


def classify_by_default_table(bare_name: str) -> str:
    """기본 표로 부류를 가른다 — 표에 없으면 일반 도구다."""
    return DEFAULT_TOOL_CLASSES.get(bare_name.strip(), TOOL_GENERAL)


@dataclass(frozen=True)
class ItemCoordinate:
    """번호 하나의 저장소 좌표 — 상태·사슬·후계·판 수."""

    number: int
    status: str
    chain: Tuple[int, ...] = ()
    successor: Optional[int] = None
    revision_count: Optional[int] = None

    def resolvable(self) -> bool:
        """거리 계산에 쓸 수 있는가 — 삭제됨과 미상은 아니다."""
        return self.status in (ITEM_LIVING, ITEM_SUPERSEDED)

    def walk(self) -> Tuple[int, ...]:
        """조상 쪽으로 걷는 순서 — 자기(또는 후계)에서 시작해 루트로 끝난다.

        물러남은 자기 자리에 **후계**를 세운다: 물러난 번호 자체는 계층에
        없으므로 걸을 자리가 없고, 그 자리를 물려받은 것이 후계다.
        """
        if self.status == ITEM_LIVING:
            return (self.number, *self.chain)
        if self.status == ITEM_SUPERSEDED and self.successor is not None:
            return (self.successor, *self.chain)
        return ()


@dataclass(frozen=True)
class ItemCoordinateAnswer:
    """번호 묶음 하나에 대한 답 — **전체 성공 아니면 불가와 사유**.

    부분 성공이 없는 이유는 모듈 도크의 그 항이다. ``available`` 이 거짓이면
    ``reason`` 이 왜인지를 나르고 좌표는 비어 있다.
    """

    available: bool
    reason: str = ""
    found: Mapping[int, ItemCoordinate] = field(default_factory=dict)

    @classmethod
    def of(
        cls, coordinates: Mapping[int, ItemCoordinate]
    ) -> "ItemCoordinateAnswer":
        return cls(True, "", dict(coordinates))

    @classmethod
    def unavailable(cls, reason: str) -> "ItemCoordinateAnswer":
        return cls(False, reason or REASON_NOT_RECORDED, {})

    def coordinate(self, number: int) -> Optional[ItemCoordinate]:
        """그 번호의 좌표 — 불가이거나 안 물어본 번호면 ``None``."""
        if not self.available:
            return None
        return self.found.get(number)

    def resolved_numbers(self) -> Tuple[int, ...]:
        """거리 계산에 쓸 수 있는 번호들(오름차순)."""
        if not self.available:
            return ()
        return tuple(
            sorted(
                number
                for number, coordinate in self.found.items()
                if coordinate.resolvable()
            )
        )


class ItemCoordinatePort(Protocol):
    """저장소의 계층·최신성·부류를 답하는 좁은 문."""

    def coordinates(
        self, numbers: Sequence[int]
    ) -> ItemCoordinateAnswer:
        """번호 묶음 → 번호마다의 좌표. 전체 성공 아니면 불가와 사유."""
        ...

    def classify_tool(self, bare_name: str) -> str:
        """접두를 뗀 도구 이름 → 접근점·탐색·일반. **저장소 없이도 답한다.**"""
        ...


class UnavailableItemCoordinatePort:
    """저장소를 못 여는 자리의 포트 — 좌표는 «불가», 부류는 **그래도 답한다**.

    엔진에 포트가 안 주입된 경우와 어댑터가 저장소를 못 연 경우가 같은 모양으로
    선다. 부류만 답하는 이유는 모듈 도크의 그 항이다.
    """

    def __init__(self, reason: str) -> None:
        self._reason = reason or REASON_NOT_RECORDED

    def reason(self) -> str:
        return self._reason

    def coordinates(self, numbers: Sequence[int]) -> ItemCoordinateAnswer:
        del numbers
        return ItemCoordinateAnswer.unavailable(self._reason)

    def classify_tool(self, bare_name: str) -> str:
        return classify_by_default_table(bare_name)


class InMemoryItemCoordinatePort:
    """부모 표·대체 표·판 수 표만 쥔 가짜 포트 — 시험과 진단이 쓴다.

    사슬은 부모 표를 루트까지 따라가 만든다(자기 자신은 빼고 프로젝트 루트에서
    끝난다). 부모 표에 없는 번호는 **미상**이고, 대체 표에 있는 번호는
    **물러남**이며 그 사슬은 후계의 사슬이다. 순환 부모는 한 바퀴에서 끊는다 —
    가짜라도 무한 루프로 시험을 멈추게 하지 않는다.
    """

    def __init__(
        self,
        parents: Mapping[int, Optional[int]],
        superseded: Optional[Mapping[int, int]] = None,
        revisions: Optional[Mapping[int, int]] = None,
        deleted: Sequence[int] = (),
    ) -> None:
        self._parents: Dict[int, Optional[int]] = dict(parents)
        self._superseded: Dict[int, int] = dict(superseded or {})
        self._revisions: Dict[int, int] = dict(revisions or {})
        self._deleted = frozenset(deleted)

    def coordinates(self, numbers: Sequence[int]) -> ItemCoordinateAnswer:
        found: Dict[int, ItemCoordinate] = {}
        for number in sorted(set(numbers)):
            found[number] = self._coordinate_of(number)
        return ItemCoordinateAnswer.of(found)

    def classify_tool(self, bare_name: str) -> str:
        return classify_by_default_table(bare_name)

    # ---------------------------------------------------------------- 내부

    def _coordinate_of(self, number: int) -> ItemCoordinate:
        if number in self._deleted:
            return ItemCoordinate(number, ITEM_DELETED)
        successor = self._superseded.get(number)
        if successor is not None:
            return ItemCoordinate(
                number,
                ITEM_SUPERSEDED,
                chain=self._chain_of(successor),
                successor=successor,
            )
        if number not in self._parents:
            return ItemCoordinate(number, ITEM_UNKNOWN)
        return ItemCoordinate(
            number,
            ITEM_LIVING,
            chain=self._chain_of(number),
            revision_count=self._revisions.get(number, 1),
        )

    def _chain_of(self, number: int) -> Tuple[int, ...]:
        chain: list[int] = []
        seen = {number}
        cursor = self._parents.get(number)
        while cursor is not None and cursor not in seen:
            chain.append(cursor)
            seen.add(cursor)
            cursor = self._parents.get(cursor)
        return tuple(chain)


__all__ = [
    "DEFAULT_TOOL_CLASSES",
    "ITEM_DELETED",
    "ITEM_LIVING",
    "ITEM_SUPERSEDED",
    "ITEM_UNKNOWN",
    "InMemoryItemCoordinatePort",
    "ItemCoordinate",
    "ItemCoordinateAnswer",
    "ItemCoordinatePort",
    "NODE_LOOKUP_TOOLS",
    "REASON_NOT_RECORDED",
    "TOOL_ACCESS",
    "TOOL_GENERAL",
    "TOOL_SEARCH",
    "UnavailableItemCoordinatePort",
    "classify_by_default_table",
]
