"""청크 분할의 완전 동치 검사 — split의 근거.

split은 node X를 둘로 가른다. 두 node의 «기존설명»은 X의 본문에서 잘라 낸 청크들을
원문 차례로 이은 글이고, 두 node의 청크를 원문 차례로 이으면 원문과 **글자 단위로**
같아야 한다. 이 검사가 분할의 근거다 — 선언도 재검토 사슬도 아니다(임베딩 유사도는 문장을 빼거나 뒤집은 글에 더 높은 점수를 주어 빼는 문의 검사가 될 수
없다).

검사는 커서 하나로 원문을 앞에서부터 걷는다. 커서 자리에 어느 part의 다음 청크가
글자 단위로 맞는지 보고 전진하며, 청크 사이의 공백만 건너뛴다. 원문과 두 청크 열이
함께 소진되면 분할이고, 그 밖은 전부 거절이다 — 원문이 남음, 청크가 남음, 두 part의
다음 청크가 둘 다 맞음(어느 쪽인지 가릴 수 없다), 둘 다 맞지 않음.

모듈 경계: 순수 함수다. 원문과 두 청크 열을 명시 인자로 받고 저장소도 카탈로그도
읽지 않는다. 거절 값은 부르는 쪽(SplitOp)이 짓는다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

# 거절 값에 싣는 원문 앞부분의 길이 — 어디서 어긋났는지를 읽을 만큼.
SNIPPET_CHARS = 40

# 어긋남의 종류.
FAULT_UNMATCHED = "unmatched"  # 커서 자리에 어느 part의 다음 청크도 맞지 않는다
FAULT_AMBIGUOUS = "ambiguous"  # 두 part의 다음 청크가 둘 다 맞는다
FAULT_TEXT_LEFT = "text_left"  # 청크는 다 썼는데 원문이 남았다
FAULT_CHUNK_LEFT = "chunk_left"  # 원문은 끝났는데 청크가 남았다
FAULT_EMPTY_CHUNK = "empty_chunk"  # 빈 청크(공백뿐)


@dataclass(frozen=True)
class ChunkPartitionFault:
    """분할이 깨진 자리 하나 — 어느 종류가, 어느 part의 어느 청크에서, 원문 어디에서."""

    kind: str
    cursor: int
    snippet: str
    part_index: Optional[int] = None  # 1 또는 2 — 어느 part의 청크가 걸렸나
    chunk_index: Optional[int] = None  # 그 part 안의 차례(0부터)
    chunk_text: Optional[str] = None
    # 커서 자리에서 기다리던 청크 전부 (part_index, chunk_index, chunk_text) — 둘 다 맞지
    # 않은 자리에서는 어느 part가 틀렸는지 기계가 못 가리므로 둘을 다 보인다.
    pending: Tuple[Tuple[int, int, str], ...] = ()


def _skip_space(text: str, cursor: int) -> int:
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    return cursor


def partition_fault(
    original: str,
    first_chunks: Sequence[str],
    second_chunks: Sequence[str],
) -> Optional[ChunkPartitionFault]:
    """두 청크 열이 원문을 빈틈도 겹침도 없이 덮는가 — 덮으면 ``None``, 아니면 첫 어긋남.

    청크의 앞뒤 공백은 떼고 본다(청크 사이의 공백만이 원문에서 버려지는 유일한 것).
    """
    parts: Tuple[Tuple[str, ...], Tuple[str, ...]] = (
        tuple(chunk.strip() for chunk in first_chunks),
        tuple(chunk.strip() for chunk in second_chunks),
    )
    for part_index, chunks in enumerate(parts, start=1):
        for chunk_index, chunk in enumerate(chunks):
            if not chunk:
                return ChunkPartitionFault(
                    FAULT_EMPTY_CHUNK, 0, original[:SNIPPET_CHARS],
                    part_index, chunk_index, chunk,
                )
    positions = [0, 0]
    cursor = _skip_space(original, 0)
    while cursor < len(original):
        candidates = []
        for index in (0, 1):
            at = positions[index]
            if at < len(parts[index]) and original.startswith(parts[index][at], cursor):
                candidates.append(index)
        if len(candidates) == 2:
            return ChunkPartitionFault(
                FAULT_AMBIGUOUS, cursor, original[cursor : cursor + SNIPPET_CHARS],
                1, positions[0], parts[0][positions[0]],
            )
        if not candidates:
            # 어느 part가 걸렸는지 — 아직 청크가 남은 part를 앞세우고, 남은 part 전부를
            # pending으로 함께 보인다(둘 다 남았으면 어느 쪽이 틀렸는지는 쓴 쪽이 안다).
            pending = tuple(
                (index + 1, positions[index], parts[index][positions[index]])
                for index in (0, 1)
                if positions[index] < len(parts[index])
            )
            first = pending[0] if pending else None
            return ChunkPartitionFault(
                FAULT_UNMATCHED if pending else FAULT_TEXT_LEFT,
                cursor,
                original[cursor : cursor + SNIPPET_CHARS],
                None if first is None else first[0],
                None if first is None else first[1],
                None if first is None else first[2],
                pending,
            )
        (index,) = candidates
        cursor = _skip_space(original, cursor + len(parts[index][positions[index]]))
        positions[index] += 1
    for index in (0, 1):
        if positions[index] < len(parts[index]):
            return ChunkPartitionFault(
                FAULT_CHUNK_LEFT, cursor, "", index + 1, positions[index],
                parts[index][positions[index]],
            )
    logger.debug(
        "chunk partition — %d + %d chunks cover %d characters exactly",
        len(parts[0]),
        len(parts[1]),
        len(original),
    )
    return None


def joined(chunks: Sequence[str]) -> str:
    """한 part의 기존설명 — 청크를 원문 차례로 공백 하나로 잇는다."""
    return " ".join(chunk.strip() for chunk in chunks)


__all__ = [
    "FAULT_AMBIGUOUS",
    "FAULT_CHUNK_LEFT",
    "FAULT_EMPTY_CHUNK",
    "FAULT_TEXT_LEFT",
    "FAULT_UNMATCHED",
    "SNIPPET_CHARS",
    "ChunkPartitionFault",
    "joined",
    "partition_fault",
]
