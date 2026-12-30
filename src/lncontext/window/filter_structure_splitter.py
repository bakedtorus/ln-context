"""StructureSplitter — 체인의 첫 자리. 창을 낳고 **창 유래 표 둘을 계산한다**.

하는 일 넷, 순서가 곧 의존이다:

1. **순서 찍기**(:mod:`~lncontext.window.message_ordinal`) — 이후의 모든
   「먼저인가」 판정의 좌표. 보호 표식도 여기서 초기화된다(지난 판의 잔재가
   남으면 그 메시지는 영영 못 접힌다).
2. **창 유래 표 계산** — 파일 최신성 표와 접근점 구간 표. **여기서 한 번만**
   만든다(필터마다 재스캔 금지 · 편집으로 줄어든 창을 훑으면 답이 달라진다).
   구간 표를 세우며 저장소에 좌표를 **한 번** 묻는다(:mod:`~lncontext.window.
   access_segment_table`) — 이 자리가 창이 성한 유일한 순간이다.
3. **앞뒤 보호구역 떼기** — ``protect_first_n`` / ``protect_last_n``.
4. **가운데의 보호 대상 탐지와 블록 나누기** — 마지막 짝과 skill 그룹.

★**탐지와 분리는 독립이다**: 보호 기준을 하나 더하는 일은 탐지기 하나를 더하는
일이지 분리 코드를 고치는 일이 아니다.

★**마지막 짝**(마지막 assistant + 그 앞 user + 뒤따르는 도구 결과)이 보호받는
이유는 위치가 아니라 **지금 진행 중**이라는 신호다. 앞머리(``protect_first_n``)의
기본이 0인 것도 같은 이유다 — 도입부는 위치로 지킬 가치가 없다.

★**skill 그룹**은 모델이 방금 읽은 사용법이라, 접으면 그 절차를 잃은 채 그
절차를 따르려 든다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Sequence, Set, Tuple

from lncontext.window.access_segment_table import AccessSegmentTable
from lncontext.window.compression_context import CompressionContext
from lncontext.window.compression_window import CompressionWindow
from lncontext.window.file_recency_table import FileRecencyTable
from lncontext.window.message_formatter import MessageFormatter, Msg
from lncontext.window.message_ordinal import mark_protected, stamp_ordinals
from lncontext.window.window_filter import WindowFilter

logger = logging.getLogger(__name__)

# 절차를 나르는 도구들 — 그 결과를 접으면 모델이 절차 없이 절차를 따르려 한다.
SKILL_TOOLS = frozenset({"skill_view", "skills_list"})


class StructureSplitter(WindowFilter):
    """전체 메시지 열 → 창 + 창 유래 표 둘."""

    @property
    def name(self) -> str:
        return "structure_splitter"

    @property
    def is_splitter(self) -> bool:
        return True

    def apply(self, ctx: CompressionContext) -> None:
        messages = ctx.messages()
        formatter = ctx.formatter()
        config = ctx.config()

        stamp_ordinals(messages)
        recency = FileRecencyTable.of(messages, formatter)
        segments = AccessSegmentTable.of(messages, formatter, ctx.port())

        head, tail, middle, all_protected = _split_head_tail(
            messages, config.protect_first_n, config.protect_last_n
        )
        if all_protected:
            window = CompressionWindow(head, [[]], [], tail, formatter)
            mark_protected(window.protected_messages())
            ctx.install(window, recency, segments)
            logger.info(
                "split — all %d messages fall inside the protected range "
                "(%d+%d), nothing to fold",
                len(messages), config.protect_first_n, config.protect_last_n,
            )
            return

        protected = _detect_last_pair(middle, formatter) | _detect_skills(
            middle, formatter
        )
        blocks, pairs = _split_blocks(middle, protected)
        window = CompressionWindow(head, blocks, pairs, tail, formatter)
        mark_protected(window.protected_messages())
        ctx.install(window, recency, segments)
        pinpoints, writes = segments.kind_counts()
        logger.info(
            "split — %s · %d recency paths · %d access groups"
            " (pinpoint %d, write %d) · %d segments · %d harvested numbers"
            " · %d unresolved · live branch %s",
            window.summary(),
            recency.paths(),
            len(segments.groups()),
            pinpoints,
            writes,
            len(segments.segments()),
            len(segments.harvested_numbers()),
            len(segments.unresolved_numbers()),
            list(segments.live_branch()) or "none",
        )


# ------------------------------------------------------------------ 앞뒤 분리


def _split_head_tail(
    messages: Sequence[Msg], first_n: int, last_n: int
) -> Tuple[List[Msg], List[Msg], List[Msg], bool]:
    """(head, tail, 가운데, 전부 보호인가).

    ★tail은 ``messages[total - last_n:]`` 이지 ``messages[-last_n:]`` 가
    아니다: ``last_n=0`` 이면 후자는 ``[-0:]`` = **전체 리스트**가 되어(파이썬
    에서 ``-0 == 0``) tail과 가운데가 겹치고, 압축이 되레 메시지를 불린다.
    """
    total = len(messages)
    if total <= first_n + last_n:
        return list(messages), [], [], True
    return (
        list(messages[:first_n]),
        list(messages[total - last_n:]),
        list(messages[first_n:total - last_n]),
        False,
    )


# ---------------------------------------------------------------- 보호 탐지기


def _detect_last_pair(
    middle: Sequence[Msg], formatter: MessageFormatter
) -> Set[int]:
    """마지막 assistant(+ 그 앞 user, + 뒤따르는 도구 결과)의 자리들."""
    last = _last_assistant_index(middle, formatter)
    if last is None:
        return set()
    found = {last}
    if last > 0 and formatter.role(middle[last - 1]) == "user":
        found.add(last - 1)
    return found | _trailing_tools(middle, last, formatter)


def _last_assistant_index(
    middle: Sequence[Msg], formatter: MessageFormatter
) -> Optional[int]:
    for index in range(len(middle) - 1, -1, -1):
        if formatter.role(middle[index]) == "assistant":
            return index
    return None


def _trailing_tools(
    middle: Sequence[Msg], start: int, formatter: MessageFormatter
) -> Set[int]:
    found: Set[int] = set()
    cursor = start + 1
    while cursor < len(middle) and formatter.role(middle[cursor]) == "tool":
        found.add(cursor)
        cursor += 1
    return found


def _detect_skills(
    middle: Sequence[Msg], formatter: MessageFormatter
) -> Set[int]:
    """skill 도구 그룹(호출 + 뒤따르는 결과)의 자리들."""
    found: Set[int] = set()
    for index, msg in enumerate(middle):
        if formatter.role(msg) != "assistant":
            continue
        if not (set(formatter.tool_names(msg)) & SKILL_TOOLS):
            continue
        found.add(index)
        found |= _trailing_tools(middle, index, formatter)
    return found


# ---------------------------------------------------------------- 블록 나누기


def _split_blocks(
    middle: Sequence[Msg], protected: Set[int]
) -> Tuple[List[List[Msg]], List[List[Msg]]]:
    """보호 자리 집합 → 비보호 블록들과 그 사이에 낀 보호 구간들.

    가운데를 앞에서 뒤로 한 번 훑어 **연속 구간(run)** 으로 쪼갠다: 연속된
    보호 자리마다 보호 짝 하나, 그 사이의 비보호 자리마다 블록 하나. 그래서
    언제나 ``len(blocks) == len(pairs) + 1`` 이고, 재조립
    ``Σ(blocks[i] + pairs[i])`` 가 **원 순서를 그대로** 되살린다(블록도 짝도
    비어 있을 수 있다 — 빈 자리가 곧 «여기엔 아무것도 없었다»는 좌표다).

    ★**보호 자리가 «앞뒤 두 덩이»가 아니라 여러 무리일 수 있다.** 앞쪽 skill
    그룹과 뒤쪽 마지막 짝이 동시에 잡히면 보호 무리는 둘이고 그 사이에 평범한
    대화가 있다. 이 함수를 «[앞 블록, 뒤 블록] + 짝 하나»로 고정하면 그 사이의
    비보호 메시지가 어느 자리에도 못 들어가 **조용히 사라지고**(첫 무리와 끝
    무리 사이가 통째로 유실), 무리를 한 짝으로 뭉치면 뒤 무리의 보호 메시지가
    사이 대화보다 앞으로 올라와 **대화 순서가 뒤집힌다**. 둘 다 v0.2에서
    계승된 잠복 결함이라 0.3에서 run 분해로 일반화했다.
    """
    blocks: List[List[Msg]] = []
    pairs: List[List[Msg]] = []
    block: List[Msg] = []

    index = 0
    total = len(middle)
    while index < total:
        if index not in protected:
            block.append(middle[index])
            index += 1
            continue
        run: List[Msg] = []
        while index < total and index in protected:
            run.append(middle[index])
            index += 1
        blocks.append(block)
        pairs.append(run)
        block = []
    blocks.append(block)

    return blocks, pairs
