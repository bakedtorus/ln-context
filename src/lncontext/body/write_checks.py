"""쓰기 검증의 **공용 어휘** — 여러 문이 같은 값으로 거절하는 검사 한 벌.

여기 사는 것은 특정 문의 정책이 아니라 문들이 **공유하는 술어**다(실재·전이 표·
CAS·병립 조건). 각 문의 정책은 자기 모듈에 살고, 그 정책이 이
어휘를 불러 쓴다 — 같은 병에 두 문이 다른 값을 내지 않게 하는 자리다.

★**거절은 코드 + 값이다**: 조건의 산문은 도구 설명이 나르고,
여기서 짓는 것은 «그 조건이 이 호출에서 어떤 값으로 나타났는가»뿐이다. 그래서
검사들은 **인자 이름을 받는다** — 같은 술어가 여러 인자에 걸리므로(부모 번호 ·
후계 번호 · 사유 대상 번호), 거절이 어느 인자를 고치라는 것인지는 부르는 자리가
안다.

조회는 :class:`~lncontext.body.projection.Projection` ·
:class:`~lncontext.body.item_store.ItemStore` ·
:class:`~lncontext.body.edge_store.EdgeStore` 에, 층 판정은
:class:`~lncontext.body.process_definition.ProcessDefinition` 에 위임하고 **여기서
쓰지 않는다**.
"""

from __future__ import annotations

import logging
from typing import Any, Collection, Dict, List, Optional, Sequence, Tuple

from lncontext.body.child_cap import cap_exempt_stages
from lncontext.body.child_cap import child_cap_refusal as _child_cap_refusal
from lncontext.body.declared_replacement import ReplacedFacts
from lncontext.body.draft_adoption import AdoptedFacts
from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.node_absence import node_absence_refusal
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.projection import Projection
from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    REASON_STORE_INCONSISTENT,
    REFUSAL_FIX_ARGUMENT,
    TOOL_GET_NODES,
)

logger = logging.getLogger(__name__)


def dedup(numbers: Sequence[int]) -> Tuple[int, ...]:
    """순서 보존 중복 접기 — 같은 번호에 간선을 두 번 눕히지 않는다."""
    seen: List[int] = []
    for number in numbers:
        if number not in seen:
            seen.append(number)
    return tuple(seen)


def fix_argument(
    case: str, argument_name: str, **values: Any
) -> Refusal:
    """«그 인자를 고쳐 다시»의 거절 하나 — 값이 안 실린 칸은 빠진다.

    *case* 는 카탈로그 경우 표의 이름이다; 그 줄의 코드가 FIX_ARGUMENT가
    아니면 표와 이 helper가 어긋난 것이라 생성 자리에서 죽는다.
    """
    payload: Dict[str, Any] = {"argument_name": argument_name}
    payload.update(
        {name: value for name, value in values.items() if value is not None}
    )
    refusal = Refusal(case=case, values=payload)
    if refusal.code != REFUSAL_FIX_ARGUMENT:
        raise ValueError(
            f"fix_argument names case {case!r}, whose code is {refusal.code}, "
            "not FIX_ARGUMENT"
        )
    return refusal


class WriteChecks:
    """문들이 공유하는 검사 어휘 — 판정만 하고 쓰지 않는다."""

    def __init__(
        self,
        process_definition: ProcessDefinition,
        projection: Projection,
        item_store: ItemStore,
        edge_store: EdgeStore,
    ) -> None:
        self._process = process_definition
        self._projection = projection
        self._items = item_store
        self._edges = edge_store

    # ------------------------------------------------------------ 층 어휘

    def stage_tag_refusal(
        self, argument_name: str, stage_tag: str
    ) -> Optional[Refusal]:
        """층 태그가 이 저장소의 닫힌 어휘 안인가 — 허용 전량을 값으로 싣는다.

        ★형식층이 못 지는 자리다: 층 어휘는 **도메인이 정한다**(저장소마다
        다르다). 정적 어휘만 선언이 지고, 표를 봐야 아는 것은 여기가 진다.
        """
        if self._process.is_known(stage_tag):
            return None
        return fix_argument(
            "stage_tag_outside_vocabulary",
            argument_name,
            expected=list(self._process.chain_order()),
            actual=stage_tag,
        )

    # ------------------------------------------------------------ 실재·현행

    def absence_refusal(
        self, item_no: int, argument_name: str
    ) -> Optional[Refusal]:
        """그 번호가 실재하고 현행인가 — 읽는 문과 **같은 한 자리**가 답한다."""
        return node_absence_refusal(self._items, item_no, argument_name)

    def parent_absence_refusal(
        self, parent_no: int, argument_name: str
    ) -> Optional[Refusal]:
        """파생 상위의 실재·현행 — 삭제·부재 아래에는 아무것도 못 선다."""
        return self.absence_refusal(parent_no, argument_name)

    # ------------------------------------------------------------ 자식 상한

    def child_cap_refusal(
        self,
        parent_no: int,
        stage_tag: str,
        argument_name: str,
        moving_no: Optional[int] = None,
        excluded_nos: Collection[int] = (),
    ) -> Optional[Refusal]:
        """부모 아래 같은 stage 자식이 상한이면 거절 하나.

        재료를 여기서 읽어 :func:`~lncontext.body.child_cap.child_cap_refusal` 에 넘긴다.
        *moving_no* 는 옮기는 node다 — 이미 그 부모의 자식이어도 셈에서 뺀다(옮긴 뒤 그
        자리에 서는 것은 그 자신이므로). 초안·확정은 아직 자식이 아니라 넘기지 않는다.
        *excluded_nos* 는 새 concept이 데려갈 자식들이다 — 확정 뒤 그 부모의
        자식이 아니므로 셈에서 뺀다. 상한은 결과로 센다.
        """
        if not self._process.is_known(stage_tag):
            return None  # 어휘 밖은 층 어휘 검사가 이미 말했다(중복 거절 금지).
        parent_tag = self._projection.stage_tag_of(parent_no)
        if parent_tag is None:
            return None  # 부모의 결손은 부재·전이 검사가 말한다.
        exempt = cap_exempt_stages(self._process)
        if stage_tag in exempt:
            return None
        same_stage = tuple(
            child for child in self.same_stage_children(parent_no, stage_tag)
            if child != moving_no and child not in excluded_nos
        )
        generation_tags = set(self._process.generation_tags())
        concept_tags = set(self._process.concept_tags())
        concepts = (
            tuple(
                child
                for child in self._searchable_children(parent_no)
                if self._projection.stage_tag_of(child) in concept_tags
            )
            if parent_tag in generation_tags
            else ()
        )
        pair = self._edges.derivation_of(parent_no)
        return _child_cap_refusal(
            stage_tag=stage_tag,
            parent_no=parent_no,
            parent_stage_tag=parent_tag,
            grandparent_no=None if pair is None else pair.current_parent,
            same_stage_child_nos=same_stage,
            generation_concept_nos=concepts,
            exempt_stage_tags=exempt,
            generation_stage_tags=generation_tags,
            argument_name=argument_name,
        )

    # ------------------------------------------------------------ 밝힌 대체

    def replaced_facts(self, node_no: int) -> ReplacedFacts:
        """밝힌 대체 대상의 지금 사실 — 판정은 :mod:`~lncontext.body.
        declared_replacement` 가 한다. 현행은 자식 셈과 같은 «검색 가능 현행»이다."""
        is_current = (
            self._projection.current_of(node_no) is not None
            and not self._projection.is_withdrawn(node_no)
        )
        if not is_current:
            return ReplacedFacts(node_no=node_no, is_current=False)
        return ReplacedFacts(
            node_no=node_no,
            is_current=True,
            parent_no=self._projection.current_parent_of(node_no),
            stage_tag=self._projection.stage_tag_of(node_no),
        )

    # ------------------------------------------------------------ 데려갈 자식

    def concept_stage_tags(self) -> Tuple[str, ...]:
        """concept 층의 태그 — 이름이 아니라 정의표의 계산이 답한다."""
        return tuple(self._process.concept_tags())

    def adopted_facts(self, node_nos: Sequence[int]) -> Tuple[AdoptedFacts, ...]:
        """데려갈 자식들의 지금 사실 — 판정은 :mod:`~lncontext.body.draft_adoption` 이 한다.

        현행은 자식 셈과 같은 «검색 가능 현행»이고, head revision 번호는 판 열의 현행 판이다.
        같은 번호가 두 번 오면 사실도 한 번이다(겹침은 판정이 따로 말한다).
        """
        facts: List[AdoptedFacts] = []
        for node_no in dedup(node_nos):
            head = self._items.head(node_no)
            is_current = (
                head is not None
                and self._projection.current_of(node_no) is not None
                and not self._projection.is_withdrawn(node_no)
            )
            if not is_current or head is None:
                facts.append(AdoptedFacts(node_no=node_no, is_current=False))
                continue
            facts.append(AdoptedFacts(
                node_no=node_no,
                is_current=True,
                parent_no=self._projection.current_parent_of(node_no),
                stage_tag=self._projection.stage_tag_of(node_no),
                revision_ordinal=head.ordinal,
            ))
        return tuple(facts)

    def same_stage_children(self, parent_no: int, stage_tag: str) -> Tuple[int, ...]:
        """부모 아래 *stage_tag* 인 검색 가능 현행 자식 — 상한이 세는 것, 번호 차례."""
        return tuple(
            child for child in self._searchable_children(parent_no)
            if self._projection.stage_tag_of(child) == stage_tag
        )

    def _searchable_children(self, parent_no: int) -> Tuple[int, ...]:
        """현재 부모 축의 자식 가운데 검색 가능 현행인 것 — 번호 차례."""
        return tuple(
            child
            for child in sorted(self._edges.children_current(parent_no))
            if self._projection.current_of(child) is not None
            and not self._projection.is_withdrawn(child)
        )

    # ------------------------------------------------------------ 전이 표

    def transition_refusal(
        self, parent_no: int, stage_tag: str, argument_name: str
    ) -> Optional[Refusal]:
        """전이 표 조회 하나 — 값이 **그 부모에서 허용되는 전이 전량**이다.

        사다리 결손·종단(매듭) 아래 파생·자기 전이가 전부 이 문 앞에서 죽는다 —
        산술식도 깊이 계산도 매듭 특례도 없다.

        부모의 층 태그를 못 읽는 자리는 요청의 병이 아니라 **저장 위배**라
        응대가 갈린다(고칠 인자가 없다).
        """
        if not self._process.is_known(stage_tag):
            return None  # 어휘 밖은 층 어휘 검사가 이미 말했다(중복 거절 금지).
        parent_tag = self._projection.stage_tag_of(parent_no)
        if parent_tag is None or not self._process.is_known(parent_tag):
            logger.error(
                "structural violation — stage tag of parent %d is "
                "unreadable (missing add revision, read %r)",
                parent_no,
                parent_tag,
            )
            return Refusal(
                case="store_inconsistent",
                values={
                    "reason_tag": REASON_STORE_INCONSISTENT,
                    "node_no": parent_no,
                },
            )
        if self._process.allows(parent_tag, stage_tag):
            return None
        return fix_argument(
            "stage_cannot_follow_parent",
            argument_name,
            # 물러난 stage 는 새로 쓸 수 없으므로 갈 자리로 내지 않는다.
            expected=[
                one for one in self._process.allowed_from(parent_tag)
                if self._process.takes_new_writes(one, parent_tag)
            ],
            actual=stage_tag,
            parent_no=parent_no,
            parent_stage_tag=parent_tag,
        )

    # ---------------------------------------------------------- 병립 조건

    def parallel_target_refusal(
        self,
        target: int,
        stage_tag: str,
        parent_no: Optional[int],
        argument_name: str,
    ) -> Optional[Refusal]:
        """병립(보완) 대상의 적격 — 실재·현행 ∧ 같은 태그 ∧ 같은 현재 부모.

        조건이 깨졌을 때 실리는 것은 **대상의 자리와 이 요청의 자리** 둘이다 —
        둘을 보면 «대상을 옮길 것인가, 이 요청의 자리를 고칠 것인가»가 정해진다.
        """
        current = self._items.current(target)
        if current is None:
            return self.absence_refusal(target, argument_name)
        target_tag = self._projection.stage_tag_of(target)
        target_parent = self._projection.current_parent_of(target)
        if target_tag == stage_tag and target_parent == parent_no:
            return None
        return fix_argument(
            "complement_target_mismatch",
            argument_name,
            node_no=target,
            expected={"stage_tag": target_tag, "parent_no": target_parent},
            actual={"stage_tag": stage_tag, "parent_no": parent_no},
        )

    # ----------------------------------------------------------------- CAS

    def cas_refusal(
        self,
        item_no: int,
        submitted_body: str,
        head_ordinal: int,
        argument_name: str,
    ) -> Optional[Refusal]:
        """CAS — 읽기 강제 + 낙관적 잠금.

        정규화 **없음**: 정규화를 끼우면 «읽은 것과 같은가»가 «비슷한가»로
        조용히 바뀐다. 값은 셋이다 — 현행 본문(그대로 다시 보내면 지난다) ·
        현행 판 서수 · 제출 본문이 맞은 판의 서수(``null`` = 어느 판과도 아님).
        뒤의 둘이 «옛 판을 읽었다»와 «읽지 않고 지어냈다»를 가른다.

        결정이 있는 chain 의 닫음 node 는 본문을 싣지 않는다 — 그 본문은 그것이 선 결정·설계와 함께만
        나가므로 축을 나르는 문으로 보내고, 어느 판이었는지는 글로 말한다.
        """
        submitted = ItemStore.digest_of(submitted_body)
        head = self._items.head(item_no)
        if head is not None and head.body_digest == submitted:
            return None
        read_revision = self._items.revision_by_digest(item_no, submitted)
        stage = self._projection.stage_tag_of(item_no)
        if stage is not None and self._process.is_known(stage) and self._process.closes_decisions(stage):
            read = "no revision of it" if read_revision is None else f"its revision {read_revision.ordinal}"
            return Refusal(case="closing_body_unread", values={
                "tool": TOOL_GET_NODES,
                "arguments": {"node_nos": [item_no]},
                "detail": f"{argument_name} of node {item_no}, now at revision {head_ordinal}: the text sent is {read}",
            })
        # ``matched_revision_ordinal`` 은 **명시 null** 로 선다: 키의 부재가
        # 아니라 «어느 판과도 안 맞았다»는 판정 자체가 그 자리의 답이다.
        return Refusal(
            case="body_mismatch",
            values={
                "argument_name": argument_name,
                "node_no": item_no,
                "expected": None if head is None else head.body,
                "revision_ordinal": head_ordinal,
                "matched_revision_ordinal": (
                    None if read_revision is None else read_revision.ordinal
                ),
            },
        )
