"""반성 종결 술어 — verdict 없는 reflection이 후속의 결론 인수로 닫히는가.

사용자의 결정: 시험에 대한 reflection은 그 시험의 결론이고, 무엇을
검증하지 못했는가는 후속 설계의 안건이지 그 reflection이 계속 열린 이유가 아니다.
reflection의 결론을 후속 작업이 이어받는 연결이 서면 그 reflection은 닫히고 열린
일은 후속에 남는다. 이 모듈이 그 «닫힌다»의 판정 한 벌이다.

**닫힘의 근거는 둘 중 하나다**(:func:`reflection_close_basis`): 자기 verdict, 또는
유효한 결론 인수 인용. verdict가 먼저다 — verdict 있는 reflection은 후속이 있어도
verdict로 닫힌 것이다. 판정하는 쪽은 셋이고(Projection의 후위 훑기·파생 상태 표의
한 노드 되세우기·쓰기 검증) 셋 다 이 술어를 쓴다 — 두 벌이 되면 지도와 쓰기가 다른
닫힘을 말한다.

**결론 인수가 유효할 조건** — 전부 *지금* 계산한다:

- 대상 R이 현행이고 물러나지 않았으며 reflection 층(처분을 실을 수 있는 층)이다.
- 후속 F가 현행이고 물러나지 않았다(물러난 후속의 인수는 새 후계에 상속되지 않는다).
- F > R(후속은 반성보다 새 번호다).
- F의 층이 작업 축(처분 층에 닿는 갈래에서 뿌리·세대·처분 층을 뺀 층)이거나, F가
  verdict 있는 reflection이다. 창고 갈래와 verdict 없는 reflection은 종결 근거가
  아니다.
- 그 인용이 새긴 판이 R의 현행 판과 같다(인용이 본 결론이 지금의 결론이다).

★**후속의 상태는 재료가 아니다**: 후속이 열려 있든 닫혀 있든 R의
닫힘은 같다 — 후속 상태를 R의 종결 조건으로 재귀 참조하면 순환 의존이 선다. 그래서
이 술어는 F의 트리 상태를 한 번도 읽지 않는다.

★**파생 순환은 연결을 세울 때 막는다**(쓰기 검증 :mod:`~lncontext.body.
followup_validation`). 계산은 조상 축을 걷지 않는다 — 걸으면 R의 닫힘이 R의
위치에 매이고, 재배치 하나가 그 노드에서 멀리 떨어진 행을 조용히 낡게 만든다.

★**닫힘의 좌표는 R 자신의 번호다**: 후속의 큰 번호를 옮겨 오지 않는다.
그 좌표는 접기(:func:`~lncontext.body.tree_fold.fold_node`)가 정하고, 여기는 근거만
답한다.

★**처분도 자기 닫힘의 근거다**: legacy 닫기와 이어받기는 작업 축
node를 자기 번호로 닫는다. 근거 낱말은 처분 낱말 그대로(``legacy`` ⊥ ``takeover``)다.
generation의 처분은 그 generation을 닫지 않는다(세대는 일괄 도장으로
닫히지 않는다). 처분 원장은 :class:`DispositionLookup` 꼴의 명시 인자로 받고, 그 인자가
없는 조립(처분을 모르는 자리)은 이 근거를 보지 않는다.

모듈 경계: 이 모듈은 판 열·간선·역할 사건 창구와 층 표를 **명시 인자**로 받고, 트리
상태도 Projection도 읽지 않는다. 의존은 Projection → 이 모듈 한 방향이다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Protocol, Sequence, Tuple

from lncontext.body.citation_role_store import CitationRoleStore
from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.interface_text import (
    CITATION_ROLE_REFLECTION_FOLLOWUP,
    CLOSE_BASIS_FOLLOWUP,
    CLOSE_BASIS_VERDICT,
    DECISION_RELEVANCE_OUTSIDE,
    PRIORITY_LATER,
    WORK_DISPOSITION_TOKENS,
)

logger = logging.getLogger(__name__)

FOLLOWUP_ROLE = CITATION_ROLE_REFLECTION_FOLLOWUP

# 물린 가지의 까닭 — 리뷰어가 결정 밖이라고 답했거나, 설계자가 직접 later 로 미뤘다. 둘 다면 outside 다.
SET_ASIDE_OUTSIDE = "outside"
SET_ASIDE_DEFERRED = "deferred"


class DispositionLookup(Protocol):
    """일의 원장의 읽기 꼴 — 그 node의 처분 낱말, 그 node 자신에 건 마지막 우선순위(없으면 ``None``)."""

    def disposition_tag_of(self, node_no: int) -> Optional[str]: ...

    def priority_tag_of(self, node_no: int) -> Optional[str]: ...


class RelevanceLookup(Protocol):
    """예약 장부의 읽기 꼴 — 그 node 의 확정이 답한 결정 관련도와 그 결정, 없으면 ``None``."""

    def decision_relevance_of(self, res_no: int) -> Optional[Tuple[str, Optional[int]]]: ...


def reflection_close_basis(
    has_verdict: bool,
    followup_nos: Sequence[int],
    work_disposition: Optional[str] = None,
) -> Optional[str]:
    """자기 닫힘의 근거 — verdict ⊥ followup ⊥ 처분(legacy·takeover) ⊥ 없음(``None``).

    **공유 술어의 알맹이**다: 재료(자기 verdict 유무·지금 유효한
    후속 번호들·작업 축 node의 처분)는 부르는 쪽이 모아 넘기고, 판정의 차례는 여기 한
    자리에만 적힌다. verdict가 먼저인 것은 verdict가 그 노드 자신의 결론이기 때문이다
    — 후속 인수는 verdict 없는 reflection만의 닫힘이고, 처분은 작업 축 node만의
    닫힘이라 셋은 한 node에서 겹치지 않는다.
    """
    if has_verdict:
        return CLOSE_BASIS_VERDICT
    if followup_nos:
        return CLOSE_BASIS_FOLLOWUP
    if work_disposition is not None:
        if work_disposition not in WORK_DISPOSITION_TOKENS:
            raise ValueError(
                f"work disposition outside the vocabulary: "
                f"{work_disposition!r}"
            )
        return work_disposition
    return None


def work_stage_tags(process: ProcessDefinition) -> Tuple[str, ...]:
    """후속이 설 수 있는 **작업 축**의 층들(사슬 순서) — 설계.

    구분이 있는 chain 에서 닫음에 닿는 stage 가운데 세대·닫음을 뺀 나머지다. 기본 사슬이면
    concept·structure·behaviour·implementation·integration이다. 낱말을 박지 않고
    표에서 계산하는 이유는 층 어휘의 정본이 표 하나이기 때문이다 — 도메인을 갈아
    끼운 저장소에서도 같은 계산이 그 도메인의 작업 축을 낸다.
    """
    excluded = set(process.generation_tags())
    return tuple(
        tag
        for tag in process.chain_order()
        if tag not in excluded
        and not process.allows_disposition(tag)
        and process.stands_on_work_axis(tag)
    )


def closable_stage_tags(process: ProcessDefinition) -> Tuple[str, ...]:
    """처분이 자기 번호로 닫는 층들(사슬 순서) — 작업 축에 종단 층(reflection)을 더한 것.

    legacy 세대의 열린 reflection도 legacy로 닫힌다. 이어받기는 이 목록이
    아니라 작업 축끼리만이다 — reflection은 결론 인수(followed_up_reflection_nos)로 잇는다.
    """
    work = set(work_stage_tags(process))
    return tuple(
        tag
        for tag in process.chain_order()
        if tag in work or (process.allows_disposition(tag) and process.stands_on_work_axis(tag))
    )


def is_reflection_stage(process: ProcessDefinition, stage_tag: str) -> bool:
    """그 층이 reflection 층(처분을 실을 수 있는 층)인가 — 어휘 밖이면 거짓."""
    return process.is_known(stage_tag) and process.allows_disposition(
        stage_tag
    )


def followup_stage_eligible(
    process: ProcessDefinition, stage_tag: Optional[str], has_verdict: bool
) -> bool:
    """그 층·처분의 항목이 결론 인수의 후속이 될 수 있는가."""
    if stage_tag is None or not process.is_known(stage_tag):
        return False
    if stage_tag in work_stage_tags(process):
        return True
    return has_verdict and process.allows_disposition(stage_tag)


class ReflectionClosure:
    """결론 인수의 유효성 계산과 자기 닫힘의 근거 — 판정만 하고 쓰지 않는다."""

    def __init__(
        self,
        item_store: ItemStore,
        edge_store: EdgeStore,
        role_store: CitationRoleStore,
        process_definition: ProcessDefinition,
        dispositions: Optional[DispositionLookup] = None,
        relevances: Optional[RelevanceLookup] = None,
    ) -> None:
        self._items = item_store
        self._edges = edge_store
        self._roles = role_store
        self._process = process_definition
        # 처분 원장 — 없으면 처분의 닫힘을 보지 않는다(모듈 도크).
        self._dispositions = dispositions
        # 결정 관련도 — 없으면 outside 의 물림을 보지 않는다.
        self._relevances = relevances

    def process_definition(self) -> ProcessDefinition:
        return self._process

    def roles(self) -> CitationRoleStore:
        return self._roles

    # ------------------------------------------------------------ 술어

    def close_basis_of(self, item_no: int) -> Optional[str]:
        """그 항목이 **자기 자신으로** 닫혔나 — 근거 낱말 또는 ``None``.

        현행이 아니면 ``None`` 이다(삭제는 트리에 서지 않는다). verdict가 없으면
        reflection 층일 때만 후속을 본다 — 다른 층에는 이 닫힘이 없다.
        """
        current = self._items.current(item_no)
        if current is None:
            return None
        if current.disposition is not None:
            return reflection_close_basis(True, ())
        return reflection_close_basis(
            False,
            self.followup_nos_of(item_no),
            self.work_disposition_of(item_no),
        )

    def work_disposition_of(self, item_no: int) -> Optional[str]:
        """그 node를 자기 번호로 닫는 처분 낱말 — 작업 축 node와 reflection의 처분만."""
        if self._dispositions is None:
            return None
        tag = self._dispositions.disposition_tag_of(item_no)
        if tag is None:
            return None
        if self._stage_of(item_no) not in closable_stage_tags(self._process):
            logger.debug(
                "node %d carries the disposition %s but is neither on a work "
                "stage nor a reflection — it does not close (a generation is "
                "never stamped closed)",
                item_no,
                tag,
            )
            return None
        return tag

    def is_set_aside(self, item_no: int) -> bool:
        """부모의 닫힘에서 빠지는 «물린 가지»인가 — 까닭은 :meth:`set_aside_reason` 이 답한다."""
        return self.set_aside_reason(item_no) is not None

    def set_aside_reason(self, item_no: int) -> Optional[str]:
        """물린 가지의 까닭 — outside ⊥ deferred ⊥ 물린 가지가 아님(``None``).

        물린 가지는 현행 reflection 이고 자기 닫힘이 없으며(verdict·후속·처분 없음), 리뷰어가 답한 관련도가
        outside_decision 이거나(outside) 그 node 자신에 건 마지막 우선순위가 later 인 것(deferred)이다. 관련도의 답은
        우선순위로 바뀌지 않는다 — now 를 걸어도 outside 는 물린 채다. 조상에 건 later 는 치지 않는다 — concept 하나에
        건 later 로 그 아래 문제가 한꺼번에 풀리지 않게 한다. 관련도가 없는 옛 reflection 은 결정 안으로 읽는다. 그
        reflection 자신은 열린 채로 남는다.
        """
        if not is_reflection_stage(self._process, self._stage_of(item_no) or ""):
            return None
        if self._items.current(item_no) is None or self.close_basis_of(item_no) is not None:
            return None
        if self._relevances is not None:
            relevance = self._relevances.decision_relevance_of(item_no)
            if relevance is not None and relevance[0] == DECISION_RELEVANCE_OUTSIDE:
                return SET_ASIDE_OUTSIDE
        if self._dispositions is not None and self._dispositions.priority_tag_of(item_no) == PRIORITY_LATER:
            return SET_ASIDE_DEFERRED
        return None

    def followup_nos_of(self, reflection_no: int) -> Tuple[int, ...]:
        """그 reflection의 결론을 **지금 유효하게** 이어받은 후속 번호들(번호순).

        표시된 인용이 여럿이면 각각을 따로 판정한다 — 어느 하나라도 유효하면
        닫힌다. 유효하지 않은 인수는 빠질 뿐 지워지지 않는다(사건은
        이력으로 남는다).
        """
        current = self._items.current(reflection_no)
        if current is None:
            return ()
        stage = self._stage_of(reflection_no)
        if stage is None or not is_reflection_stage(self._process, stage):
            return ()
        if self._successor_of(reflection_no) is not None:
            return ()
        valid: List[int] = []
        for link in self._roles.marked_citations_to(
            reflection_no, FOLLOWUP_ROLE
        ):
            if link.from_no in valid:
                continue
            if self._link_is_valid(
                reflection_no, current.ordinal, link.from_no, link.target_ordinal
            ):
                valid.append(link.from_no)
        return tuple(sorted(valid))

    def reflections_followed_up_by(self, followup_no: int) -> Tuple[int, ...]:
        """그 번호가 역할 사건으로 가리키는 reflection들 — **유효성과 무관하게**.

        파생 상태 표의 영향 노드 확장이 읽는다: 후속이 물러나거나 층이 바뀌면 그
        후속에 기대던 reflection의 행을 같은 트랜잭션에서 다시 세워야 한다.
        지금 무효인 인수도 다시 유효해질 수 있으므로 거르지 않는다.
        """
        return self._roles.marked_targets_from(followup_no, FOLLOWUP_ROLE)

    # ------------------------------------------------------------ 내부

    def _link_is_valid(
        self,
        reflection_no: int,
        reflection_ordinal: int,
        followup_no: int,
        target_ordinal: int,
    ) -> bool:
        if followup_no <= reflection_no:
            logger.debug(
                "follow-up %d of reflection %d is not newer — not a "
                "closing ground",
                followup_no,
                reflection_no,
            )
            return False
        if target_ordinal != reflection_ordinal:
            logger.debug(
                "follow-up %d cites revision %d of reflection %d, whose "
                "current revision is %d — not a closing ground",
                followup_no,
                target_ordinal,
                reflection_no,
                reflection_ordinal,
            )
            return False
        followup = self._items.current(followup_no)
        if followup is None:
            logger.debug(
                "follow-up %d of reflection %d is not current — not a "
                "closing ground",
                followup_no,
                reflection_no,
            )
            return False
        if self._successor_of(followup_no) is not None:
            logger.debug(
                "follow-up %d of reflection %d is superseded — the "
                "takeover is not inherited by its successor",
                followup_no,
                reflection_no,
            )
            return False
        if not followup_stage_eligible(
            self._process,
            self._stage_of(followup_no),
            followup.disposition is not None,
        ):
            logger.debug(
                "follow-up %d of reflection %d stands on a stage that "
                "cannot carry a takeover — not a closing ground",
                followup_no,
                reflection_no,
            )
            return False
        return True

    def _stage_of(self, item_no: int) -> Optional[str]:
        tagged = self._items.latest_tagged_revision(item_no)
        return None if tagged is None else tagged.stage_tag

    def _successor_of(self, item_no: int) -> Optional[int]:
        """살아 있는 후계 — 물러남 술어와 같은 정의(후계가 현행일 때만)."""
        edge = self._edges.superseded_by(item_no)
        if edge is None or self._items.current(edge.from_no) is None:
            return None
        return edge.from_no
