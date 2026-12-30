"""일의 판단 원장 쓰기 전의 판정.

원장 넷의 관계 조건을 여기서 본다. 형태(어휘·범위 ⇔ 남은 형제 · 처분 ⇔ 사유·후계)는
원장 창구와 표의 CHECK가 다시 지지만, 사용자 입력의 거절은 이 모듈이 먼저 값으로 낸다.

- **덮임 신고** — 신고 주체가 현행(물러나지 않음) 작업 축 node다 · 덮이는 쪽은 주체의
  지금 부모다(부르는 쪽이 지금 부모를 읽어 넘긴다) · partial이면 남은 형제가 하나
  이상이고 각각이 그 부모 아래 주체와 같은 층의 현행 node다(주체 자신은 아니다) · full
  이면 남은 형제가 없다.
- **우선순위** — 대상이 현행 node이고 낱말이 어휘 안이다.
- **먼저 할 것** — 두 끝이 현행 node다. 걸 때 waiting → first를 더하면 first에서
  waiting으로 돌아오는 길이 서면 거절하고, 그 길의 번호를 ``actual`` 에 싣는다. 그 길은
  트리 축을 지나는 길까지다 — 두 끝이 서로 조상·후손이면 가장 짧은 순환이다.
  풀 때는 순환을 보지 않는다(간선을 빼는 것은 순환을 만들지 않는다).
- **처분** — 대상이 현행 node다 · legacy는 사유 글이 비지 않는다 · takeover는 후계가
  현행 node다 · 이미 다른 처분이 섰으면 거절한다(같은 처분의 재호출은 op가 무변경
  성공으로 접는다). 세대·열림·인용 같은 처분의 조건은 설계의 동작이 진다.

★**신고가 사실과 맞는지는 보지 않는다** — 본문을 읽지 않는다. 그것은 리뷰어의 몫이다.

모듈 경계: 공용 검사 어휘(:func:`~lncontext.body.write_checks.fix_argument`)와 순수 계산
(:mod:`~lncontext.body.work_computation` 의 순환 길)을 빌려 쓰고, 쓰지 않는다. op가 이
모듈을 얇게 부른다.
"""

from __future__ import annotations

import logging
from typing import Iterable, List, Mapping, Optional, Sequence, Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.projection import Projection
from lncontext.body.reflection_closure import work_stage_tags
from lncontext.body.refusal import Refusal
from lncontext.body.work_computation import WorkNode, deferral_cycle_path
from lncontext.body.work_ledger_store import WorkDisposition
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import (
    COVERAGE_SCOPE_FULL,
    COVERAGE_SCOPE_TOKENS,
    PRIORITY_TOKENS,
    REASON_DEFERRAL_CYCLE,
    REASON_DISPOSED_OTHERWISE,
    REASON_NODE_NOT_CURRENT,
    REASON_NOT_WORK_STAGE,
    REASON_REMAINING_NOT_SIBLING,
    REASON_SCOPE_REMAINING_MISMATCH,
    WORK_DISPOSITION_LEGACY,
    WORK_DISPOSITION_TAKEOVER,
    WORK_DISPOSITION_TOKENS,
)

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리»(설계의 문 인자와 같은 이름).
NODE_ARGUMENT = "node_no"
COVERS_PARENT_ARGUMENT = "covers_parent_tag"
REMAINING_ARGUMENT = "remaining_sibling_nos"
PRIORITY_ARGUMENT = "priority_tag"
FIRST_ARGUMENT = "first_nos"
REASON_TEXT_ARGUMENT = "reason_text"
SUCCESSOR_ARGUMENT = "successor_no"
DISPOSITION_ARGUMENT = "disposition_tag"


class WorkLedgerValidation:
    """원장 넷 쓰기 전의 판정 — 전수 수집, 쓰지 않는다."""

    def __init__(
        self, process_definition: ProcessDefinition, projection: Projection
    ) -> None:
        self._process = process_definition
        self._projection = projection

    # ------------------------------------------------------------ 덮임 신고

    def validate_coverage_claim(
        self,
        claimant_no: int,
        scope_tag: Optional[str],
        remaining_nos: Sequence[int],
    ) -> Tuple[Refusal, ...]:
        """이미 누운 *claimant_no* 가 지금 부모를 덮었다는 신고 — 주체의 실재는 조기 종료다."""
        claimant = self._current_refusal(claimant_no, NODE_ARGUMENT)
        if claimant is not None:
            return (claimant,)
        return self.validate_coverage_claim_at(
            claimant_no,
            self._projection.stage_tag_of(claimant_no),
            self._projection.current_parent_of(claimant_no),
            scope_tag,
            remaining_nos,
        )

    def validate_coverage_claim_at(
        self,
        claimant_no: int,
        stage: Optional[str],
        parent: Optional[int],
        scope_tag: Optional[str],
        remaining_nos: Sequence[int],
    ) -> Tuple[Refusal, ...]:
        """신고 주체의 stage·부모를 받아 판정한다 — 확정과 함께 신고하는 자리.

        확정 문은 node를 눕히기 **전에** 신고를 판정한다(눕힌 뒤 거절하면 검색 색인에
        들인 본문이 되돌아가지 않는다). 그래서 주체의 stage·부모는 초안의 값으로 온다.
        *scope_tag* 가 없는데 남은 형제가 오면 짝이 어긋난 것이다.
        """
        refusals: List[Refusal] = []
        work = work_stage_tags(self._process)
        if stage not in work:
            refusals.append(
                fix_argument(
                    "coverage_not_work_stage",
                    NODE_ARGUMENT,
                    reason_tag=REASON_NOT_WORK_STAGE,
                    expected=list(work),
                    actual=stage,
                )
            )
        if scope_tag is None:
            refusals.append(
                fix_argument(
                    "scope_remaining_without_scope",
                    REMAINING_ARGUMENT,
                    reason_tag=REASON_SCOPE_REMAINING_MISMATCH,
                    expected={COVERS_PARENT_ARGUMENT: list(COVERAGE_SCOPE_TOKENS)},
                    actual=list(remaining_nos),
                )
            )
        elif scope_tag not in COVERAGE_SCOPE_TOKENS:
            refusals.append(
                fix_argument(
                    "covers_parent_tag_outside_vocabulary",
                    COVERS_PARENT_ARGUMENT,
                    expected=list(COVERAGE_SCOPE_TOKENS),
                    actual=scope_tag,
                )
            )
        else:
            refusals.extend(
                self._remaining_refusals(
                    claimant_no, stage, parent, scope_tag, remaining_nos
                )
            )
        logger.debug(
            "coverage claim check — %d covers %s (%s · remaining %s) · "
            "violations %s",
            claimant_no,
            parent,
            scope_tag,
            list(remaining_nos),
            [one.values.get("reason_tag") for one in refusals],
        )
        return tuple(refusals)

    # ------------------------------------------------------------ 우선순위

    def validate_priority(
        self, node_no: int, priority_tag: str
    ) -> Tuple[Refusal, ...]:
        refusals: List[Refusal] = []
        node = self._current_refusal(node_no, NODE_ARGUMENT)
        if node is not None:
            refusals.append(node)
        if priority_tag not in PRIORITY_TOKENS:
            refusals.append(
                fix_argument(
                    "priority_tag_outside_vocabulary",
                    PRIORITY_ARGUMENT,
                    expected=list(PRIORITY_TOKENS),
                    actual=priority_tag,
                )
            )
        return tuple(refusals)

    # ------------------------------------------------------------ 먼저 할 것

    def validate_deferral_add(
        self,
        waiting_no: int,
        first_no: int,
        active_edges: Iterable[Tuple[int, int]],
        nodes: Mapping[int, WorkNode],
    ) -> Tuple[Refusal, ...]:
        """걸기 — 두 끝이 현행이고, 걸어도 트리 축을 지나는 길까지 순환이 서지 않는다."""
        refusals = list(self._ends_refusals(waiting_no, first_no))
        if refusals:
            return tuple(refusals)
        path = deferral_cycle_path(active_edges, waiting_no, first_no, nodes)
        if path is not None:
            refusals.append(
                fix_argument(
                    "deferral_cycle",
                    FIRST_ARGUMENT,
                    reason_tag=REASON_DEFERRAL_CYCLE,
                    node_no=first_no,
                    expected={NODE_ARGUMENT: waiting_no},
                    actual=list(path),
                )
            )
        return tuple(refusals)

    def validate_deferral_remove(
        self, waiting_no: int, first_no: int
    ) -> Tuple[Refusal, ...]:
        """풀기 — 두 끝이 현행이면 된다(빼기는 순환을 만들지 않는다)."""
        return self._ends_refusals(waiting_no, first_no)

    # ------------------------------------------------------------ 처분

    def validate_disposition(
        self,
        node_no: int,
        disposition_tag: str,
        reason_text: Optional[str],
        successor_no: Optional[int],
        existing: Optional[WorkDisposition],
    ) -> Tuple[Refusal, ...]:
        """처분의 형태와 «한 node에 하나» — 세대·열림·인용 조건은 설계의 몫."""
        refusals: List[Refusal] = []
        node = self._current_refusal(node_no, NODE_ARGUMENT)
        if node is not None:
            refusals.append(node)
        if disposition_tag not in WORK_DISPOSITION_TOKENS:
            refusals.append(
                fix_argument(
                    "disposition_tag_outside_vocabulary",
                    DISPOSITION_ARGUMENT,
                    expected=list(WORK_DISPOSITION_TOKENS),
                    actual=disposition_tag,
                )
            )
            return tuple(refusals)
        if disposition_tag == WORK_DISPOSITION_LEGACY and not (
            reason_text and reason_text.strip()
        ):
            refusals.append(
                fix_argument(
                    "legacy_reason_text_blank",
                    REASON_TEXT_ARGUMENT, expected="non-empty text", actual=reason_text
                )
            )
        if disposition_tag == WORK_DISPOSITION_TAKEOVER:
            if successor_no is None:
                refusals.append(
                    fix_argument("takeover_successor_required", SUCCESSOR_ARGUMENT, expected="a current node")
                )
            else:
                successor = self._current_refusal(successor_no, SUCCESSOR_ARGUMENT)
                if successor is not None:
                    refusals.append(successor)
        if existing is not None and not is_same_disposition(
            existing, disposition_tag, successor_no
        ):
            refusals.append(
                fix_argument(
                    "disposed_otherwise",
                    NODE_ARGUMENT,
                    reason_tag=REASON_DISPOSED_OTHERWISE,
                    node_no=node_no,
                    expected="a node not yet closed as legacy or taken over",
                    actual={
                        DISPOSITION_ARGUMENT: existing.disposition_tag,
                        SUCCESSOR_ARGUMENT: existing.successor_no,
                    },
                )
            )
        return tuple(refusals)

    # ------------------------------------------------------------ 내부

    def _remaining_refusals(
        self,
        claimant_no: int,
        stage: Optional[str],
        parent: Optional[int],
        scope_tag: str,
        remaining_nos: Sequence[int],
    ) -> List[Refusal]:
        remaining = list(remaining_nos)
        if (scope_tag == COVERAGE_SCOPE_FULL) != (not remaining):
            return [
                fix_argument(
                    "scope_remaining_mismatch",
                    REMAINING_ARGUMENT,
                    reason_tag=REASON_SCOPE_REMAINING_MISMATCH,
                    expected={COVERS_PARENT_ARGUMENT: scope_tag},
                    actual=remaining,
                )
            ]
        refusals: List[Refusal] = []
        for one in remaining:
            if (
                one == claimant_no
                or self._current_refusal(one, REMAINING_ARGUMENT) is not None
                or self._projection.current_parent_of(one) != parent
                or self._projection.stage_tag_of(one) != stage
            ):
                refusals.append(
                    fix_argument(
                        "remaining_not_sibling",
                        REMAINING_ARGUMENT,
                        reason_tag=REASON_REMAINING_NOT_SIBLING,
                        node_no=one,
                        expected={"parent_no": parent, "stage_tag": stage},
                        actual={
                            "parent_no": self._projection.current_parent_of(one),
                            "stage_tag": self._projection.stage_tag_of(one),
                        },
                    )
                )
        return refusals

    def _ends_refusals(
        self, waiting_no: int, first_no: int
    ) -> Tuple[Refusal, ...]:
        refusals: List[Refusal] = []
        for number, argument in ((waiting_no, NODE_ARGUMENT), (first_no, FIRST_ARGUMENT)):
            found = self._current_refusal(number, argument)
            if found is not None:
                refusals.append(found)
        return tuple(refusals)

    def _current_refusal(self, node_no: int, argument: str) -> Optional[Refusal]:
        """현행이고 물러나지 않은 node인가 — 아니면 그 자리의 거절."""
        if (
            self._projection.current_of(node_no) is not None
            and self._projection.successor_of(node_no) is None
        ):
            return None
        return fix_argument(
            "node_not_current",
            argument,
            reason_tag=REASON_NODE_NOT_CURRENT,
            node_no=node_no,
            expected="a current node",
        )


def is_same_disposition(
    existing: WorkDisposition, disposition_tag: str, successor_no: Optional[int]
) -> bool:
    """재호출이 같은 처분인가 — 낱말과 후계가 같다(legacy의 사유 글은 처음 것이 남는다)."""
    return (
        existing.disposition_tag == disposition_tag
        and existing.successor_no == successor_no
    )
