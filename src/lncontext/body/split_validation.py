"""split의 성립 조건.

차례는 동작 A가 정한 대로다: X의 CAS, X가 현행이고 안 물러남, X가 작업 축 node, 청크
분할 검사, 자식 배정 검사, X의 부모 아래 상한 검사. part 둘의 형식(요지 상한, 추가설명과
청크 열이 비지 않음)은 선언이 진다(:mod:`~lncontextservice.surface.write_shapes`). 어느 거절도
아무것도 쓰지 않는다 — 판정만 하고 저장은 :mod:`~lncontext.body.split_op` 이 한다.

분할이 깨지면 값은 커서 자리의 원문 앞부분, 맞지 않은 part의 청크 열 인자와 청크다. 배정이
깨지면 값은 빠진 번호와 남는 번호다. 부모가 상한이면 child_cap의 거절이 그대로 선다 —
그 문면이 split 자신을 다음 문으로 가리킨다.

모듈 경계: 검사 어휘(:class:`~lncontext.body.write_checks.WriteChecks`)와 투영을 명시
인자로 받고, 잎 :mod:`~lncontext.body.chunk_partition` 을 부른다. 저장소를 직접 열지 않는다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Sequence, Tuple

from lncontext.body.chunk_partition import ChunkPartitionFault, partition_fault
from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.projection import Projection
from lncontext.body.refusal import Refusal
from lncontext.body.split_part import SplitPart
from lncontext.body.stage_work import StageWork
from lncontext.body.write_checks import WriteChecks, fix_argument
from lncontext.interface_text import (
    NODE_STATE_SUPERSEDED,
    REASON_CHILDREN_NOT_PARTITION,
    REASON_CHUNKS_NOT_PARTITION,
    REASON_NOT_WORK_STAGE,
)

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리». 두 part는 평평한 인자로 온다(선언은 중첩
# 객체를 두지 않는다): 첫 part(후계)는 successor_, 둘째 part(형제)는 sibling_ 접두다.
TARGET_ARGUMENT = "node_no"
TARGET_BODY_ARGUMENT = "expected_body_text"
CHUNKS_ARGUMENTS: Tuple[str, str] = ("successor_chunk_texts", "sibling_chunk_texts")
CHILDREN_ARGUMENTS: Tuple[str, str] = ("successor_child_nos", "sibling_child_nos")


class SplitValidation:
    """split의 판정 — 전수 수집, 단 재료를 못 읽는 자리는 조기 종료."""

    def __init__(
        self,
        checks: WriteChecks,
        process_definition: ProcessDefinition,
        projection: Projection,
        item_store: ItemStore,
        edge_store: EdgeStore,
    ) -> None:
        self._checks = checks
        self._process = process_definition
        self._projection = projection
        self._items = item_store
        self._edges = edge_store

    def validate_split(
        self,
        target_no: int,
        target_current_body: str,
        successor: SplitPart,
        sibling: SplitPart,
    ) -> Tuple[Refusal, ...]:
        """동작 A의 차례대로 — 실재·CAS·물러남·작업 축·분할·배정·부모 상한."""
        absent = self._checks.absence_refusal(target_no, TARGET_ARGUMENT)
        if absent is not None:
            return (absent,)
        head = self._items.head(target_no)
        assert head is not None
        refusals: List[Refusal] = []
        cas = self._checks.cas_refusal(
            target_no, target_current_body, head.ordinal, TARGET_BODY_ARGUMENT
        )
        if cas is not None:
            refusals.append(cas)
        successor_no = self._projection.successor_of(target_no)
        if successor_no is not None:
            refusals.append(
                fix_argument(
                    "node_superseded",
                    TARGET_ARGUMENT,
                    node_no=target_no,
                    node_state=NODE_STATE_SUPERSEDED,
                    expected=successor_no,
                )
            )
        stage_tag = self._projection.stage_tag_of(target_no)
        work = StageWork(self._process)
        if stage_tag is None or not work.is_work_stage(stage_tag):
            refusals.append(
                fix_argument(
                    "split_target_not_work_stage",
                    TARGET_ARGUMENT,
                    node_no=target_no,
                    reason_tag=REASON_NOT_WORK_STAGE,
                    actual=stage_tag,
                    expected=list(work.work_stages()),
                )
            )
        if refusals or stage_tag is None:
            # CAS가 깨졌으면 분할 검사의 원문이 무엇인지부터 다르고, 물러났거나 작업 축
            # 밖이면 자식 배정·상한이 묻는 자리가 아니다. 여기서 끝낸다. stage가 없으면 위의
            # 작업 축 거절이 이미 섰다.
            return tuple(refusals)
        chunk_refusal = self._chunk_refusal(head.body, successor, sibling)
        if chunk_refusal is not None:
            refusals.append(chunk_refusal)
        refusals.extend(self._children_refusals(target_no, successor, sibling))
        parent_no = self._projection.current_parent_of(target_no)
        if parent_no is None:
            raise RuntimeError(
                f"work-stage node {target_no} has no current parent — "
                "validation found a structural violation"
            )
        # P의 같은 stage 자식은 X가 나가고 N1·N2가 들어 하나 는다. X를 셈에 둔 채
        # 묻는 것이 그 «하나 더»다.
        cap = self._checks.child_cap_refusal(parent_no, stage_tag, TARGET_ARGUMENT)
        if cap is not None:
            refusals.append(cap)
        return tuple(refusals)

    # ------------------------------------------------------------ 청크 분할

    def _chunk_refusal(
        self, original: str, successor: SplitPart, sibling: SplitPart
    ) -> Optional[Refusal]:
        fault = partition_fault(original, successor.chunk_texts, sibling.chunk_texts)
        if fault is None:
            return None
        logger.info(
            "split refused — chunks are not a partition of the original (%s at %d: %r)",
            fault.kind,
            fault.cursor,
            fault.snippet,
        )
        return _chunk_fault_refusal(fault)

    # ------------------------------------------------------------ 자식 배정

    def _children_refusals(
        self, target_no: int, successor: SplitPart, sibling: SplitPart
    ) -> Tuple[Refusal, ...]:
        """X의 현행 자식 전수가 정확히 한 part에 들어야 한다(설계 불변식)."""
        children = set(self._edges.children_current(target_no))
        assigned: List[int] = [*successor.child_nos, *sibling.child_nos]
        duplicated = sorted({no for no in assigned if assigned.count(no) > 1})
        extra = sorted(set(assigned) - children)
        missing = sorted(children - set(assigned))
        if not duplicated and not extra and not missing:
            return ()
        logger.info(
            "split refused — children of %d are not partitioned: missing %s · "
            "extra %s · duplicated %s",
            target_no,
            missing,
            extra,
            duplicated,
        )
        faulty = _faulty_children_argument(successor, sibling, extra, duplicated)
        return (
            fix_argument(
                "children_not_partition",
                faulty,
                node_no=target_no,
                reason_tag=REASON_CHILDREN_NOT_PARTITION,
                expected=missing,
                actual=sorted({*extra, *duplicated}),
            ),
        )


def _chunk_fault_refusal(fault: ChunkPartitionFault) -> Refusal:
    """분할 어긋남 하나 → 거절 하나 — 맞지 않은 part의 인자를 가리킨다."""
    argument = CHUNKS_ARGUMENTS[(fault.part_index or 1) - 1]
    return fix_argument(
        "chunks_not_partition",
        argument,
        reason_tag=REASON_CHUNKS_NOT_PARTITION,
        expected=fault.snippet,
        actual=fault.chunk_text,
        detail={
            "fault_tag": fault.kind,
            "cursor": fault.cursor,
            "chunk_index": fault.chunk_index,
            # 커서 자리에서 기다리던 청크 전부 — 두 part가 다 남았으면 둘 다 보인다.
            "pending_chunks": [
                {
                    "argument_name": CHUNKS_ARGUMENTS[part - 1],
                    "chunk_index": index,
                    "chunk_text": chunk,
                }
                for part, index, chunk in fault.pending
            ],
        },
    )


def _faulty_children_argument(
    successor: SplitPart,
    sibling: SplitPart,
    extra: Sequence[int],
    duplicated: Sequence[int],
) -> str:
    """어느 part의 자식 인자가 걸렸나 — 남는·겹치는 번호를 품은 쪽, 없으면 후계 쪽."""
    wrong = {*extra, *duplicated}
    if wrong and not wrong & set(successor.child_nos):
        return CHILDREN_ARGUMENTS[1]
    return CHILDREN_ARGUMENTS[0]


__all__ = [
    "CHILDREN_ARGUMENTS",
    "CHUNKS_ARGUMENTS",
    "TARGET_ARGUMENT",
    "TARGET_BODY_ARGUMENT",
    "SplitValidation",
]
