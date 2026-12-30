"""AccessSegmentTable — 접근점이 나눈 **구간 표**와 그 좌표. 창 유래 사실.

원리: 창 안의 ln-context 결과는 전부 항목 번호를 나르고, 번호마다 뿌리까지의
사슬이 저장소에 있으므로 **결과 하나하나가 좌표를 갖고 창에 들어온다**. 관련성을
따로 계산하는 층은 없다 — 유지 가치를 저장소의 계층이 정한다.

열람의 정의는 pinpoint와 쓰기(등재·수정·대체·이사·삭제)다. 둘은 번호를 알고 부른
의도의 표현이라 «지금 이 항목을 보고 있다»가 명확하다. recall·hierarchy 같은
탐색은 열람이 아니다 — 질의 하나에 여러 가지의 히트가 섞여 오므로 이를 열람으로
치면 살아 있는 가지가 질의마다 번져 눈금이 흐려진다.

배치:

- **접근점 그룹** — 접근점 도구를 하나라도 부른 assistant와 그 뒤에 인접한
  ``tool`` 결과들. ★**다른 도구가 섞여 있어도 그룹 전체가 접근점이다**:
  원자성이 부류보다 강하다(반쪽 그룹을 남기는 쪽이 언제나 더 나쁘다).
- **구간** — 접근점 그룹 **사이**의 연속 범위. 구간의 좌표는 그 구간을 연
  그룹과 닫은 그룹의 번호를 합친 것이고, 첫 구간과 마지막 구간은 있는 쪽만
  갖는다.
- **귀속** — 쓰기 그룹은 자기가 **닫는** 구간에(등재 앞의 작업이 등재된
  내용이다), pinpoint 그룹은 자기가 **여는** 구간에(읽고 나서 하는 작업이 그
  항목에 대한 것이다).

★**번호는 셋에서 줍는다**: 호출 인자·결과 문면·옛 마커의 기계 칸. 인자에서 줍는
이유는 번호가 호출 쪽에 이미 있어 결과가 없어도(앞선 층이 접었어도) 좌표가 서기
때문이다. pinpoint 결과에 실린 판 수도 번호와 함께 줍고, 판 수가 없는 결과는
**판 수 모름**으로 둔다.

★**수확은 창이 성한 분할 시점에 한 번 한다.** 접는 층이 도는 시점에는 그 결과가
이미 앞선 층에 접혀 사라졌을 수 있다 — 실제로 툴콜 접기가 먼저 지운다.

★**살아 있는 가지**는 가장 나중 접근점 그룹의 번호들의 사슬 합집합에 그 번호들
자신을 더한 집합이다. 번호 하나의 거리는 조상 쪽으로 걸어 그 집합에 처음 닿기까지의
걸음이고, 구간의 거리는 좌표 번호들의 거리 중 **최솟값**이다. 범위를 따로 정하지
않고 거리를 눈금으로 두므로 노브가 생기지 않는다.

★**모르는 것을 지우지 않는다**: 삭제됨과 미상은 거리 계산에서 빠지고, 좌표가
전부 그런 번호뿐인 구간은 **거리가 없어** 구간 접기가 보존한다(그 메시지는 뼈대
프룬의 후보에는 든다).

★**포트가 답을 못 하면 좌표 없이 선다.** 표는 그대로 서되 ``available`` 이
거짓이고, 좌표를 읽는 세 층은 무동작하며 그 사유가 크게 적힌다. 부분 좌표를 쓰지
않는 이유는 :mod:`~lncontext.window.item_coordinate_port` 의 그 항이다.

★**칸이 벗겨졌는지도 여기서 본다 — 관측이지 복구가 아니다.** 창을 한 번 훑는
자리가 여기뿐이라, «마커 문면은 있는데 기계 칸이 없는» 메시지를 발견할 수 있는
자리도 여기다. 발견하면 **크게 말하되 문면 파싱으로 대체하지 않는다**: 되읽기를
문면에 맡기는 순간 문면 한 글자가 이력을 끊는다는 것이 칸을 심은 이유 자체다.
"""

from __future__ import annotations

import logging
from typing import (
    Dict,
    FrozenSet,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from lncontext.window.fold_marker import MARKER_PREFIX, FoldMarker
from lncontext.window.item_coordinate_port import (
    NODE_LOOKUP_TOOLS,
    TOOL_ACCESS,
    ItemCoordinateAnswer,
    ItemCoordinatePort,
)
from lncontext.window.item_harvest import (
    bare_tool_name,
    harvest_argument_numbers,
    harvest_item_numbers,
    harvest_item_revisions,
)
from lncontext.window.message_formatter import MessageFormatter, Msg
from lncontext.window.message_ordinal import UNKNOWN_ORDINAL, ordinal_of

logger = logging.getLogger(__name__)

# 접근점 그룹의 종류 둘. 둘 다 부른 그룹은 쓰기다 — 쓰기가 이긴다.
GROUP_PINPOINT = "pinpoint"
GROUP_WRITE = "쓰기"


class AccessGroup:
    """접근점 도구를 부른 assistant 하나와 그 뒤에 인접한 결과들."""

    def __init__(
        self,
        kind: str,
        ordinals: Sequence[int],
        numbers: Sequence[int],
        revisions: Mapping[int, int],
    ) -> None:
        self._kind = kind
        self._ordinals: Tuple[int, ...] = tuple(ordinals)
        self._numbers: Tuple[int, ...] = tuple(sorted(set(numbers)))
        self._revisions: Dict[int, int] = dict(revisions)

    def kind(self) -> str:
        return self._kind

    def is_pinpoint(self) -> bool:
        return self._kind == GROUP_PINPOINT

    def ordinals(self) -> Tuple[int, ...]:
        """이 그룹이 차지한 순서들(호출 + 결과)."""
        return self._ordinals

    def start(self) -> int:
        return self._ordinals[0]

    def end(self) -> int:
        return self._ordinals[-1]

    def numbers(self) -> Tuple[int, ...]:
        """이 그룹이 지목한 항목 번호들."""
        return self._numbers

    def revision_of(self, number: int) -> Optional[int]:
        """결과에 실렸던 판 수 — 없으면 ``None``(«판 수 모름»)."""
        return self._revisions.get(number)


class AccessSegment:
    """접근점 그룹 사이의 연속 범위 하나 — 좌표와 귀속 그룹과 거리."""

    def __init__(
        self,
        index: int,
        start: int,
        end: int,
        numbers: Sequence[int],
        attributed: Sequence[AccessGroup],
        distance: Optional[int] = None,
    ) -> None:
        self._index = index
        self._start = start
        self._end = end
        self._numbers: Tuple[int, ...] = tuple(sorted(set(numbers)))
        self._attributed: Tuple[AccessGroup, ...] = tuple(attributed)
        self._distance = distance

    def index(self) -> int:
        return self._index

    def start(self) -> int:
        """이 구간의 첫 순서(포함)."""
        return self._start

    def end(self) -> int:
        """이 구간의 마지막 순서(포함) — 비었으면 ``start`` 보다 작다."""
        return self._end

    def is_empty(self) -> bool:
        return self._end < self._start

    def contains(self, ordinal: int) -> bool:
        if ordinal == UNKNOWN_ORDINAL:
            return False
        return self._start <= ordinal <= self._end

    def numbers(self) -> Tuple[int, ...]:
        """구간의 좌표 — 여는 그룹·닫는 그룹·구간 안 옛 마커의 번호 합집합."""
        return self._numbers

    def attributed_groups(self) -> Tuple[AccessGroup, ...]:
        """이 구간이 접힐 때 함께 접히는 접근점 그룹들."""
        return self._attributed

    def attributed_ordinals(self) -> Tuple[int, ...]:
        return tuple(
            ordinal
            for group in self._attributed
            for ordinal in group.ordinals()
        )

    def distance(self) -> Optional[int]:
        """살아 있는 가지까지의 걸음 — 좌표가 전부 미해석이면 ``None``."""
        return self._distance

    def with_distance(self, distance: Optional[int]) -> "AccessSegment":
        return AccessSegment(
            self._index,
            self._start,
            self._end,
            self._numbers,
            self._attributed,
            distance,
        )


class AccessSegmentTable:
    """접근점 그룹들 + 구간들 + 저장소가 답한 좌표."""

    def __init__(
        self,
        groups: Sequence[AccessGroup],
        segments: Sequence[AccessSegment],
        answer: ItemCoordinateAnswer,
        live_branch: Sequence[int] = (),
    ) -> None:
        self._groups: Tuple[AccessGroup, ...] = tuple(groups)
        self._segments: Tuple[AccessSegment, ...] = tuple(segments)
        self._answer = answer
        self._live: Tuple[int, ...] = tuple(sorted(set(live_branch)))
        self._access_ordinals: FrozenSet[int] = frozenset(
            ordinal for group in self._groups for ordinal in group.ordinals()
        )

    # ---------------------------------------------------------------- 조립

    @classmethod
    def of(
        cls,
        messages: Sequence[Msg],
        formatter: MessageFormatter,
        port: ItemCoordinatePort,
    ) -> "AccessSegmentTable":
        """창 전체를 한 번 훑어 구간을 긋고 저장소에 좌표를 묻는다.

        순서가 이미 찍혀 있어야 한다(:func:`~lncontext.window.message_ordinal.
        stamp_ordinals`).
        """
        _report_stripped_marks(messages, formatter)
        groups = _collect_groups(messages, formatter, port)
        if not groups:
            logger.info(
                "item coordinate port — no access point in the window,"
                " nothing queried · coordinate stage idle"
            )
            return cls((), (), ItemCoordinateAnswer.of({}))

        segments = _build_segments(messages, groups)
        asked = sorted(
            {number for group in groups for number in group.numbers()}
            | {number for segment in segments for number in segment.numbers()}
        )
        answer = port.coordinates(asked)
        if not answer.available:
            logger.warning(
                "item coordinate port — unavailable · reason=%s · segment"
                " fold, old revision removal and skeleton prune are idle in"
                " this compression",
                answer.reason,
            )
            return cls(groups, segments, answer)

        live = _live_branch(groups[-1], answer)
        placed = tuple(
            segment.with_distance(_segment_distance(segment, answer, live))
            for segment in segments
        )
        logger.info(
            "item coordinate port — available · %d numbers queried ·"
            " %d unresolved",
            len(asked),
            len(asked) - len(answer.resolved_numbers()),
        )
        return cls(groups, placed, answer, live)

    # ---------------------------------------------------------------- 상태

    def available(self) -> bool:
        """저장소가 좌표를 답했는가 — 아니면 좌표 층은 무동작이다."""
        return self._answer.available

    def reason(self) -> str:
        """불가의 사유 — 가능이면 빈 문자열."""
        return self._answer.reason

    def is_empty(self) -> bool:
        """접근점이 하나도 없는 창인가."""
        return not self._groups

    def active(self) -> bool:
        """좌표를 읽는 층이 실제로 일할 수 있는가."""
        return self.available() and not self.is_empty()

    def inactive_reason(self) -> str:
        """왜 무동작인가 — 일할 수 있으면 빈 문자열."""
        if self.is_empty():
            return "no access point in the window"
        if not self.available():
            return f"store coordinates unavailable ({self._answer.reason})"
        return ""

    # ---------------------------------------------------------------- 관측

    def groups(self) -> Tuple[AccessGroup, ...]:
        return self._groups

    def segments(self) -> Tuple[AccessSegment, ...]:
        return self._segments

    def live_branch(self) -> Tuple[int, ...]:
        return self._live

    def kind_counts(self) -> Tuple[int, int]:
        """(pinpoint 그룹 수, 쓰기 그룹 수) — 로그가 읽는 규모."""
        pinpoints = sum(1 for group in self._groups if group.is_pinpoint())
        return pinpoints, len(self._groups) - pinpoints

    def harvested_numbers(self) -> Tuple[int, ...]:
        return tuple(
            sorted({n for group in self._groups for n in group.numbers()})
        )

    def unresolved_numbers(self) -> Tuple[int, ...]:
        """좌표가 없는(삭제됨·미상·미조회) 번호들."""
        resolved = set(self._answer.resolved_numbers())
        return tuple(
            number
            for number in self.harvested_numbers()
            if number not in resolved
        )

    # ---------------------------------------------------------------- 질의

    def is_access_member(self, ordinal: int) -> bool:
        """그 자리가 접근점 그룹의 멤버인가 — 뼈대 프룬이 남기는 그 집합."""
        return ordinal in self._access_ordinals

    def current_revision(self, number: int) -> Optional[int]:
        """저장소가 아는 현행 판 수 — 모르면 ``None``."""
        coordinate = self._answer.coordinate(number)
        return coordinate.revision_count if coordinate is not None else None

    def latest_group_of(self, number: int) -> Optional[AccessGroup]:
        """그 번호를 나르는 그룹 중 **가장 나중** 것."""
        carriers = [
            group for group in self._groups if number in group.numbers()
        ]
        return carriers[-1] if carriers else None

    def distance_of(self, number: int) -> Optional[int]:
        """번호 하나의 거리 — 미해석이거나 못 닿으면 ``None``."""
        return _number_distance(number, self._answer, set(self._live))


# ---------------------------------------------------------------- 계산 세부


def _report_stripped_marks(
    messages: Sequence[Msg], formatter: MessageFormatter
) -> None:
    """마커 **문면은 있는데 기계 칸이 없는** 메시지를 세어 크게 말한다.

    정상(칸 보존)이면 아무 말도 안 한다 — 창마다 «이상 없음»을 한 줄씩 쌓으면
    진짜 한 줄이 그 안에 묻힌다. 세기만 하고 고치지 않는 이유는 모듈 도크에 있다.
    """
    stripped = sum(
        1
        for msg in messages
        if isinstance(msg, dict)
        and formatter.content_text(msg).startswith(MARKER_PREFIX)
        and not FoldMarker.is_marker(msg)
    )
    if stripped == 0:
        return
    logger.warning(
        "host save/restore stripped the machine fields from %d markers —"
        " markers in this revision cannot inherit the numbers of the"
        " previous revision",
        stripped,
    )


def _collect_groups(
    messages: Sequence[Msg],
    formatter: MessageFormatter,
    port: ItemCoordinatePort,
) -> List[AccessGroup]:
    """창을 한 번 훑어 접근점 그룹을 찾는다 — 인접성으로 묶는다."""
    groups: List[AccessGroup] = []
    index = 0
    total = len(messages)
    while index < total:
        msg = messages[index]
        if not isinstance(msg, dict) or formatter.role(msg) != "assistant":
            index += 1
            continue
        arguments = formatter.call_arguments(msg)
        bare = [bare_tool_name(name) for name, _args in arguments]
        if not any(port.classify_tool(name) == TOOL_ACCESS for name in bare):
            index += 1
            continue

        ordinals = [ordinal_of(msg)]
        numbers = _argument_numbers(arguments, bare, port)
        revisions: Dict[int, int] = {}
        cursor = index + 1
        while (
            cursor < total
            and isinstance(messages[cursor], dict)
            and formatter.role(messages[cursor]) == "tool"
        ):
            text = formatter.content_text(messages[cursor])
            numbers.extend(harvest_item_numbers(text))
            revisions.update(harvest_item_revisions(text))
            ordinals.append(ordinal_of(messages[cursor]))
            cursor += 1
        groups.append(
            AccessGroup(_group_kind(bare, port), ordinals, numbers, revisions)
        )
        index = cursor
    return groups


def _argument_numbers(
    arguments: Sequence[Tuple[str, Mapping[str, object]]],
    bare: Sequence[str],
    port: ItemCoordinatePort,
) -> List[int]:
    """접근점 호출의 인자에서만 번호를 줍는다.

    아무 호출의 인자에서나 줍지 않는 이유: 다른 도구가 우연히 같은 이름의 칸을
    받을 수 있고, 그러면 그 자리가 좌표를 만드는 사건으로 둔갑한다.
    """
    found: List[int] = []
    for (_name, values), name in zip(arguments, bare):
        if port.classify_tool(name) != TOOL_ACCESS:
            continue
        found.extend(harvest_argument_numbers(values))
    return found


def _group_kind(bare: Sequence[str], port: ItemCoordinatePort) -> str:
    """번호 조회만 부른 그룹은 조회, 쓰기가 섞이면 쓰기."""
    access = [name for name in bare if port.classify_tool(name) == TOOL_ACCESS]
    if access and all(name in NODE_LOOKUP_TOOLS for name in access):
        return GROUP_PINPOINT
    return GROUP_WRITE


def _build_segments(
    messages: Sequence[Msg], groups: Sequence[AccessGroup]
) -> List[AccessSegment]:
    """그룹 사이의 연속 범위들 — 좌표와 귀속을 함께 눕힌다."""
    last = _last_ordinal(messages)
    segments: List[AccessSegment] = []
    for index in range(len(groups) + 1):
        opener = groups[index - 1] if index > 0 else None
        closer = groups[index] if index < len(groups) else None
        start = opener.end() + 1 if opener is not None else 0
        end = closer.start() - 1 if closer is not None else last
        numbers: List[int] = []
        attributed: List[AccessGroup] = []
        if opener is not None:
            numbers.extend(opener.numbers())
            if opener.is_pinpoint():
                attributed.append(opener)  # 자기가 **여는** 구간에 귀속
        if closer is not None:
            numbers.extend(closer.numbers())
            if not closer.is_pinpoint():
                attributed.append(closer)  # 자기가 **닫는** 구간에 귀속
        numbers.extend(_marker_numbers(messages, start, end))
        segments.append(
            AccessSegment(index, start, end, numbers, attributed)
        )
    return segments


def _marker_numbers(
    messages: Sequence[Msg], start: int, end: int
) -> List[int]:
    """구간 안 옛 마커의 기계 칸이 나르는 번호들 — 문면은 안 읽는다."""
    found: List[int] = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        ordinal = ordinal_of(msg)
        if ordinal == UNKNOWN_ORDINAL or not start <= ordinal <= end:
            continue
        found.extend(FoldMarker.numbers_in(msg))
    return found


def _last_ordinal(messages: Sequence[Msg]) -> int:
    highest = UNKNOWN_ORDINAL
    for msg in messages:
        if isinstance(msg, dict):
            highest = max(highest, ordinal_of(msg))
    return highest


def _live_branch(
    last: AccessGroup, answer: ItemCoordinateAnswer
) -> List[int]:
    """가장 나중 접근점 그룹의 번호들 + 그 사슬 — 살아 있는 가지."""
    live: Set[int] = set(last.numbers())
    for number in last.numbers():
        coordinate = answer.coordinate(number)
        if coordinate is not None:
            live.update(coordinate.walk())
    return sorted(live)


def _number_distance(
    number: int, answer: ItemCoordinateAnswer, live: Set[int]
) -> Optional[int]:
    """조상 쪽으로 걸어 살아 있는 가지에 처음 닿기까지의 걸음."""
    coordinate = answer.coordinate(number)
    if coordinate is None or not coordinate.resolvable():
        return None
    for steps, ancestor in enumerate(coordinate.walk()):
        if ancestor in live:
            return steps
    return None


def _segment_distance(
    segment: AccessSegment,
    answer: ItemCoordinateAnswer,
    live: Iterable[int],
) -> Optional[int]:
    """구간의 거리 = 좌표 번호들의 거리 중 최솟값(전부 미해석이면 없음)."""
    reachable = set(live)
    found = [
        distance
        for distance in (
            _number_distance(number, answer, reachable)
            for number in segment.numbers()
        )
        if distance is not None
    ]
    return min(found) if found else None
