"""대체의 문 — 이미 선 두 항목 사이에 «물러남»을 눕히기 전의 판정.

**대체의 문은 하나다.** 후계는 언제나 **이미 선 항목**이고, 대상의 자식은
**여기서** 이행한다.

지키는 것 다섯, 이 차례로 값이 선다:

1. **두 CAS** — 눕는 관계의 양 끝이 모두 이미 선 글이라 어느 쪽도 «안 읽고» 물릴
   수 없다. 거절이 인자 이름을 실어야 어느 본문을 다시 읽을지 안다.
2. **둘 다 현행이고 안 물러남** — 대상 쪽이면 후계가 둘이 되고, 후계 쪽이면 이미
   물러난 것을 정본의 자리에 세우는 것이 된다.
3. **후계에 지금 자식이 없다** — 이 문이 대상의 자식을 후계 아래로 옮기므로,
   후계가 이미 제 사슬을 갖고 있으면 두 해석의 자식이 한 부모 아래 섞인다. 그때
   응대는 «새 잎을 먼저 눕히고 그 번호를 후계로»라 코드가 갈린다.
4. **후계 번호 > 대상 번호** — 대체는 «뒤에 온 것이 앞의 것을 물린다»이고, 번호의
   대소가 그 시간을 대신한다. 자기가 자기 후계인 경우도 이 조건 하나에 든다.
5. **근거는 chain 의 닫음이 선 자리다** — 실재·현행 ∧ 안 물러남 ∧ 대상의 chain 이나
   후계의 chain 의 닫음 node(기본 chain 의 reflection)이거나, 대상의 자손인 증명 node(integration)이고,
   근거 번호 < 후계 번호다. verdict는 있든 없든·값이 무엇이든 읽지 않는다 — 근거는 «왜
   갈아 세우는가»를 말한 reflection이고, 후계는 그 reflection이 요구한 것을 담으므로 그 뒤에 쓰인다.
   층이 어긋나면 응대는 «그 reflection을 먼저 눕혀라»(``COMMIT_FIRST`` · 인자 ``reason_no``)이고, 순서가
   어긋나면 «근거 뒤에 새 잎을 눕혀라»(``COMMIT_FIRST`` · 인자 ``leaf_no``)다. 모든 chain 이 이 규칙
   하나를 쓴다.

★**형제 조건(같은 층 태그 ∧ 같은 현재 부모)을 걸지 않는다**: 대체는 자리를 바꾸는
일이라 «후계가 지금 어디에 서 있는가»가 조건이 될 수 없다. 형제 조건은
**보완(complement)** 간선에만 남는다.

★**후계가 대상의 자손이면 거절한다** — 후계에 자식이 없다는 조건만으로는 순환이
막히지 않는다. 후계가 대상 아래 어딘가(자식·손자…)에 서 있으면, 대상의 자식을
후계 아래로 옮기는 순간 후계의 조상이 후계의 자식이 된다. 자손 후계는 언제나
«대상의 subtree 밖에 후계를 먼저 눕혀라»라 ``COMMIT_FIRST`` 이고, ``requirements``
는 그 후계가 설 자리(대상의 층 태그·대상의 현재 부모)다.

★**이 문 자신의 조건이 깨진 거절은 ``explanation_text`` 를 싣는다**
— 후계 무자식 · 후계 번호 > 대상 · 후계 번호 > 근거 · 후계가 대상
subtree 밖 · 근거의 자격. 도구 설명은 이 조건들을 풀어 쓰지 않고 이름에 맡기므로,
어긴 순간의 응답이 무엇이 어긋났고 왜이며 무엇을 넣으라는지를 말한다. 문장의
정본은 카탈로그(:func:`~lncontext.interface_text.text`)이고 여기서는 번호만 채운다.
본문 대조·부재·물러남 같은 공용 거절에는 싣지 않는다.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.projection import Projection
from lncontext.body.refusal import Refusal
from lncontext.body.write_checks import WriteChecks, fix_argument
from lncontext.interface_text import (
    NODE_STATE_SUPERSEDED,
    REASON_REASON_NOT_UNDER_TARGET,
    REASON_STORE_INCONSISTENT,
    REFUSAL_EXPLANATION_KEY,
    TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF,
    text,
)

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리».
TARGET_ARGUMENT = "node_no"
SUCCESSOR_ARGUMENT = "leaf_no"
TARGET_BODY_ARGUMENT = "target_expected_body_text"
SUCCESSOR_BODY_ARGUMENT = "successor_expected_body_text"
REASON_ARGUMENT = "reason_no"

# 문 자신의 조건 — 카탈로그의 설명 문면 키.
_EXPLAIN_SUCCESSOR_HAS_CHILDREN = "refusal.supersede.successor_has_children"
_EXPLAIN_SUCCESSOR_NOT_AFTER_TARGET = (
    "refusal.supersede.successor_not_after_target"
)
_EXPLAIN_SUCCESSOR_NOT_AFTER_REASON = (
    "refusal.supersede.successor_not_after_reason"
)
_EXPLAIN_SUCCESSOR_INSIDE_TARGET = "refusal.supersede.successor_inside_target"
_EXPLAIN_REASON_NOT_REFLECTION = "refusal.supersede.reason_not_reflection"
_EXPLAIN_REASON_NOT_UNDER_TARGET = "refusal.supersede.reason_not_under_target"


def _reason_requirements(
    required_stage: Optional[str], proof_stage: Optional[str], target_no: int
) -> Dict[str, Any]:
    """근거 층 거절의 requirements — 처분 층과, 증명 층이 있는 chain이면 그 alternative.

    첫 칸은 어디에나 설 수 있는 길(처분 층)이고, alternative는 대상의 자손으로 서야 하는 다른 길(증명 층)이다.
    증명 층이 없는 chain(창고 갈래)에는 다른 길이 없으므로 alternative를 싣지 않는다.
    """
    requirements: Dict[str, Any] = {"stage_name": required_stage}
    if proof_stage is not None:
        requirements["alternative"] = {"stage_name": proof_stage, "descendant_of_no": target_no}
    return requirements


def _own_refusal(
    case: str, values: Dict[str, Any], explanation_key: str, **params: Any
) -> Refusal:
    """이 문 자신의 조건이 깨진 거절 하나 — 값에 설명 문장 한 칸을 더한다.

    문장은 카탈로그에서 꺼내고(키·자리표시자 어긋남은 거기서 loud raise),
    거절은 낸 문을 밝혀 그 문에만 허용된 설명 칸을 싣는다.
    """
    explanation = text(explanation_key, **params)
    logger.debug(
        "supersession refusal %s explained by %r", case, explanation_key
    )
    return Refusal(
        case=case,
        values={**values, REFUSAL_EXPLANATION_KEY: explanation},
        issuing_tool=TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF,
    )


class SupersessionValidation:
    """대체 검증 — 판정만 한다. 이행도 간선도 op의 몫이다."""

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

    def validate_existing_supersession(
        self,
        target_no: int,
        successor_no: int,
        target_current_body: str,
        successor_current_body: str,
        knot_no: int,
    ) -> Tuple[Refusal, ...]:
        """대체 검증 — 전수 수집.

        앞의 둘(대상 실재·후계 실재)은 **조기 종료**다: 그 자리에서는 뒤의
        검사들이 판정할 재료 자체를 못 읽어, 함께 말하면 거짓 위반이 섞인다.
        """
        refusals: List[Refusal] = []
        target_absent = self._checks.absence_refusal(
            target_no, TARGET_ARGUMENT
        )
        if target_absent is not None:
            return (target_absent,)
        successor_absent = self._checks.absence_refusal(
            successor_no, SUCCESSOR_ARGUMENT
        )
        if successor_absent is not None:
            return (successor_absent,)
        target_head = self._items.head(target_no)
        successor_head = self._items.head(successor_no)
        assert target_head is not None and successor_head is not None
        cas_target = self._checks.cas_refusal(
            target_no,
            target_current_body,
            target_head.ordinal,
            TARGET_BODY_ARGUMENT,
        )
        if cas_target is not None:
            refusals.append(cas_target)
        cas_successor = self._checks.cas_refusal(
            successor_no,
            successor_current_body,
            successor_head.ordinal,
            SUCCESSOR_BODY_ARGUMENT,
        )
        if cas_successor is not None:
            refusals.append(cas_successor)
        refusals.extend(
            self._withdrawal_refusals(target_no, TARGET_ARGUMENT)
        )
        refusals.extend(
            self._withdrawal_refusals(successor_no, SUCCESSOR_ARGUMENT)
        )
        refusals.extend(
            self._successor_place_refusals(target_no, successor_no)
        )
        refusals.extend(self._order_refusals(target_no, successor_no))
        refusals.extend(
            self._reason_refusals(target_no, successor_no, knot_no)
        )
        logger.debug(
            "supersession check — %d <- %d · violations %s",
            target_no,
            successor_no,
            [one.code for one in refusals],
        )
        return tuple(refusals)

    def validate_reason(
        self, target_no: int, successor_no: int, reason_no: int
    ) -> Tuple[Refusal, ...]:
        """근거의 자격만 — 확정이 밝힌 대체를 같은 트랜잭션에서 물릴 때.

        후계는 아직 서지 않은 초안 번호이고 대상은 그 초안을 열 때 밝혔으므로, 두 CAS와
        후계 쪽 검사(실재·무자식·자리·순서)는 묻지 않는다. 대상이 현행인지는 부르는 쪽이
        먼저 본다. 근거와 후계의 순서도 묻지 않는다 — 확정의 길에서는 이 초안을 연 뒤 커밋된
        node도 근거가 된다. 근거가 서 있다는 것은 그것이 이 확정보다 먼저
        커밋됐다는 뜻이다.
        """
        return self._reason_refusals(target_no, successor_no, reason_no, order_checked=False)

    def _reason_refusals(
        self, target_no: int, successor_no: int, reason_no: int, *, order_checked: bool = True
    ) -> Tuple[Refusal, ...]:
        """근거의 자격 — 규칙은 하나다.

        대상의 층 태그를 못 읽는 자리는 요청의 병이 아니라 저장 위배라 응대가 갈린다.
        """
        stage_tag = self._projection.stage_tag_of(target_no)
        if stage_tag is None or not self._process.is_known(stage_tag):
            logger.error(
                "structural violation — stage tag of supersession target %d "
                "is unreadable (read %r), so the rule for its reason cannot "
                "be chosen",
                target_no,
                stage_tag,
            )
            return (
                Refusal(
                    case="store_inconsistent",
                    values={
                        "reason_tag": REASON_STORE_INCONSISTENT,
                        "node_no": target_no,
                    },
                ),
            )
        return self._work_reason_refusals(target_no, successor_no, reason_no, order_checked=order_checked)

    def _work_reason_refusals(
        self, target_no: int, successor_no: int, reason_no: int, *, order_checked: bool = True
    ) -> Tuple[Refusal, ...]:
        """작업 축 대상의 근거 — 결론 층의 현행 node, 후계보다 앞선 번호, 대상의 자손.

        층은 둘이다: 대상의 chain 이나 후계의 chain 의 닫음
        (reflection)이거나, 대상의 chain 의 증명(integration — 재검토 사슬의 증명)이다. verdict는 읽지 않는다: 없어도·
        done이어도·옛 저장의 changed여도 근거가 된다. reflection 근거는
        대상 밖에 서도 된다 — 한 reflection이 여러 대상을 물리는 merge.
        리뷰 없이 쓴 integration 근거만 대상의 현재 축 자손이어야 한다 —
        재검토 사슬은 바꾸는 원인·대상인 자식 아래에 서고, 그 가지가 대상 아래 남아
        이행의 기록이 된다. 부재·물러남은 공용 거절 그대로이고(설명 칸 없음), 층·
        순서·자리는 이 문 자신의 조건이라 설명을 싣는다. 응대가 다르므로 함께 깨지면
        모두 말한다.
        """
        absence = self._checks.absence_refusal(reason_no, REASON_ARGUMENT)
        if absence is not None:
            return (absence,)
        withdrawn = self._withdrawal_refusals(reason_no, REASON_ARGUMENT)
        if withdrawn:
            return withdrawn
        refusals: List[Refusal] = []
        reason_stage = self._projection.stage_tag_of(reason_no)
        target_tag = self._projection.stage_tag_of(target_no)
        closings = self._closings_of(target_tag, self._projection.stage_tag_of(successor_no))
        required_stage = closings[0] if closings else None
        proof_stage = None if target_tag is None else self._process.proof_tag_of(target_tag)
        qualifies = reason_stage is not None and (
            reason_stage in closings or reason_stage == proof_stage
        )
        if not qualifies:
            logger.debug(
                "supersession reason %d refused for target %d — stage %r "
                "is neither the verdict stage %r nor the proof stage %r",
                reason_no,
                target_no,
                reason_stage,
                required_stage,
                proof_stage,
            )
            refusals.append(
                _own_refusal(
                    "reason_not_reflection",
                    {
                        "argument_name": REASON_ARGUMENT,
                        "reason_no": reason_no,
                        "node_no": target_no,
                        # 두 길을 함께 싣는다: 첫 칸은 어디에나 설 수 있는
                        # 처분 층(reflection), alternative는 대상의 자손으로 서야 하는
                        # 증명 층(integration)이다 — requirements만 읽는 쪽도 두 길을 본다.
                        "requirements": _reason_requirements(required_stage, proof_stage, target_no),
                    },
                    _EXPLAIN_REASON_NOT_REFLECTION,
                    reason_no=reason_no,
                    actual_stage_tag=self._name(reason_stage),
                    required_stage_tag=self._name(required_stage),
                    proof_stage_tag=self._name(proof_stage),
                    node_no=target_no,
                )
            )
        elif (
            reason_stage == proof_stage
            and target_no not in self._edges.ancestors_current(reason_no)
        ):
            # 리뷰 없이 쓴 integration 근거는 대상의 원인·대상인 자식 아래에 서야 한다.
            # reflection 근거는 대상 밖에 서도 된다 — 574의 merge.
            target_stage = self._projection.stage_tag_of(target_no)
            child_stage = (
                self._child_stage_of(target_stage)
                if target_stage is not None and self._process.is_known(target_stage)
                else None
            )
            logger.debug(
                "supersession reason %d refused for target %d — it is not a "
                "descendant of the target",
                reason_no,
                target_no,
            )
            refusals.append(
                _own_refusal(
                    "reason_not_under_target",
                    {
                        "argument_name": REASON_ARGUMENT,
                        "reason_tag": REASON_REASON_NOT_UNDER_TARGET,
                        "reason_no": reason_no,
                        "node_no": target_no,
                        "requirements": {
                            "stage_name": child_stage,
                            "parent_no": target_no,
                        },
                    },
                    _EXPLAIN_REASON_NOT_UNDER_TARGET,
                    reason_no=reason_no,
                    node_no=target_no,
                    child_stage_tag=self._name(child_stage),
                )
            )
        if order_checked and not reason_no < successor_no:
            logger.debug(
                "supersession successor %d refused — it is not numbered "
                "after reason %d",
                successor_no,
                reason_no,
            )
            refusals.append(
                _own_refusal(
                    "successor_not_after_reason",
                    {
                        "argument_name": SUCCESSOR_ARGUMENT,
                        "node_no": successor_no,
                        "reason_no": reason_no,
                        "requirements": self._successor_requirements(
                            successor_no
                        ),
                    },
                    _EXPLAIN_SUCCESSOR_NOT_AFTER_REASON,
                    leaf_no=successor_no,
                    reason_no=reason_no,
                )
            )
        if not refusals:
            logger.debug(
                "supersession reason %d qualifies — a %r node numbered "
                "before successor %d",
                reason_no,
                reason_stage,
                successor_no,
            )
        return tuple(refusals)

    def _closings_of(
        self, target_tag: Optional[str], successor_tag: Optional[str]
    ) -> Tuple[str, ...]:
        """근거가 설 닫음 stage 들 — 대상의 chain 과 후계의 chain 의 것.

        대상의 것이 먼저 선다(거절이 세울 층으로 말하는 것이 그 첫째다). 후계가 아직 초안이면
        층을 읽지 못하므로 대상의 것만 본다.
        """
        found: List[str] = []
        for tag in (target_tag, successor_tag):
            if tag is None or not self._process.is_known(tag):
                continue
            closing = self._process.closing_tag_of(tag)
            if closing is not None and closing not in found:
                found.append(closing)
        return tuple(found)

    def _name(self, stage_tag: Optional[str]) -> Optional[str]:
        """설명 글이 적는 stage 의 지금 이름 — 값 칸은 식별자 그대로 나른다."""
        # 거절의 설명 글을 짓는 출구다.
        return None if stage_tag is None else self._process.name_of(stage_tag)

    def _successor_requirements(self, successor_no: int) -> Dict[str, Any]:
        """새 후계 잎이 설 자리 — 넣은 후계와 같은 층·같은 현재 부모."""
        return {
            "stage_name": self._projection.stage_tag_of(successor_no),
            "parent_no": self._projection.current_parent_of(successor_no),
        }

    def _child_stage_of(self, stage_tag: str) -> Optional[str]:
        """대상 아래 설 자식의 층 — 자기 중첩이면 같은 층, 아니면 첫 허용 전이.

        자식을 못 받는 층(전이 0)이면 근거를 세울 자리가 없다. 그 사실을 ``None`` 으로
        싣고 loud로 남긴다 — 지어낸 층을 요구하지 않는다.
        """
        allowed = [
            one for one in self._process.allowed_from(stage_tag) if self._process.takes_new_writes(one, stage_tag)
        ]
        if stage_tag in allowed:
            return stage_tag
        if allowed:
            return allowed[0]
        logger.error(
            "stage %r takes no children, so no node can ground a supersession "
            "of a node on it",
            stage_tag,
        )
        return None

    def _successor_place_refusals(
        self, target_no: int, successor_no: int
    ) -> Tuple[Refusal, ...]:
        """후계가 설 자리 — 대상의 자손이면 순환 거절, 아니면 자식 유무 검사.

        자손 후계에 자식 검사의 ``requirements``(후계 자신의 층·부모)를 실으면 그
        응대가 다시 대상의 subtree 안에 잎을 세워 같은 순환으로 돌아온다. 그래서
        자손이면 이 거절 하나만 말한다.
        """
        if self._is_strict_descendant(successor_no, target_no):
            logger.debug(
                "supersession successor %d refused — it stands inside the "
                "subtree of target %d, so migrating the target's children "
                "under it would make it its own ancestor",
                successor_no,
                target_no,
            )
            return (
                _own_refusal(
                    "successor_inside_target",
                    {
                        "argument_name": SUCCESSOR_ARGUMENT,
                        "node_no": successor_no,
                        "requirements": {
                            "stage_name": self._projection.stage_tag_of(
                                target_no
                            ),
                            "parent_no": self._projection.current_parent_of(
                                target_no
                            ),
                        },
                    },
                    _EXPLAIN_SUCCESSOR_INSIDE_TARGET,
                    leaf_no=successor_no,
                    node_no=target_no,
                ),
            )
        return self._successor_leaf_refusals(target_no, successor_no)

    def _is_strict_descendant(self, item_no: int, ancestor_no: int) -> bool:
        """*item_no* 의 현재 부모 사슬을 올라가 *ancestor_no* 를 만나는가.

        이미 순환이 선 저장이면 사슬이 끝나지 않는다 — 조용히 돌지 않고 loud로
        남기고 «자손 아님»으로 접지도 않는다(그 저장에서 이행은 더 위험하다):
        자손으로 답해 쓰기를 막는다.
        """
        seen = {item_no}
        parent = self._projection.current_parent_of(item_no)
        while parent is not None:
            if parent == ancestor_no:
                return True
            if parent in seen:
                logger.error(
                    "structural violation — the current-parent chain of node "
                    "%d loops at node %d, so supersession treats it as inside "
                    "the target's subtree",
                    item_no,
                    parent,
                )
                return True
            seen.add(parent)
            parent = self._projection.current_parent_of(parent)
        return False

    def _successor_leaf_refusals(
        self, target_no: int, successor_no: int
    ) -> Tuple[Refusal, ...]:
        """후계에 **지금** 자식이 있으면 거절 — 이행이 두 사슬을 섞는다.

        고칠 인자가 없다: 후계로 세울 만한 다른 글이 아직 없으므로 응대는 «새
        잎을 먼저 눕히고 그 번호를 여기 넣어라»다. 값의 ``requirements`` 가 그
        잎이 설 자리(대상의 층 태그·대상의 부모)이고 ``child_nos`` 가 왜 이
        번호로는 안 되는지의 사실이다.
        """
        children = self._edges.children_current(successor_no)
        if not children:
            return ()
        return (
            _own_refusal(
                "successor_has_children",
                {
                    "argument_name": SUCCESSOR_ARGUMENT,
                    "node_no": successor_no,
                    "child_nos": list(children),
                    "requirements": self._successor_requirements(successor_no),
                },
                _EXPLAIN_SUCCESSOR_HAS_CHILDREN,
                leaf_no=successor_no,
                child_nos=", ".join(str(child) for child in children),
                node_no=target_no,
            ),
        )

    def _order_refusals(
        self, target_no: int, successor_no: int
    ) -> Tuple[Refusal, ...]:
        """후계 번호 > 대상 번호 — 번호의 대소가 시간을 대신한다.

        자기가 자기 후계로 온 자리도 여기 든다(같은 번호는 «나중»이 아니다).
        """
        if successor_no > target_no:
            return ()
        return (
            _own_refusal(
                "successor_not_after_target",
                {
                    "argument_name": SUCCESSOR_ARGUMENT,
                    "expected": {"min": target_no + 1},
                    "actual": successor_no,
                },
                _EXPLAIN_SUCCESSOR_NOT_AFTER_TARGET,
                leaf_no=successor_no,
                node_no=target_no,
            ),
        )

    def _withdrawal_refusals(
        self, item_no: int, argument_name: str
    ) -> Tuple[Refusal, ...]:
        """이미 물러난 끝점은 새 병립을 못 받는다.

        대상 쪽이면 후계가 둘이 되어 저장이 «어느 것이 그 자리인가»를 못 답하고,
        후계 쪽이면 **이미 물러난 것을 정본의 자리에** 세우는 것이 된다. 지금
        그 자리에 선 번호가 ``expected`` 로 실려 사슬을 따라갈 수 있다.
        """
        successor = self._projection.successor_of(item_no)
        if successor is None:
            return ()
        return (
            fix_argument(
                "node_superseded",
                argument_name,
                node_no=item_no,
                node_state=NODE_STATE_SUPERSEDED,
                expected=successor,
            ),
        )
