"""반성 결론 인수의 문 — 연결을 세우기 전의 판정.

결론 인수 연결이 서는 자리는 둘이다: 후속을 확정하는 네 commit 문의
``followed_up_reflection_nos`` 와, 이미 누운 인용에 역할을 다는
``mark_citation_as_reflection_followup``. 두 자리가 **같은 조건**을 지고 같은 사유
태그로 거절한다 — 조건이 갈리면 «어느 길로 연결했나»가 연결의 성립을 정하게 된다.

조건: 대상이 현행 reflection이다 · 후속이 대상보다 새 번호다 · 후속의
층이 설계 층이거나 후속이 verdict 있는 reflection이다 · 그 인용이 새긴 판이 대상의
현행 판이다 · 연결이 파생 순환(후속이 대상의 조상 또는 후손)을 만들지 않는다. 등록
쪽에는 하나가 더 붙는다 — 이어받을 번호는 같은 호출의 ``cited_nos`` 에 있어야 한다.

★**도구는 형식·관계·판 일치만 본다**: 후속 본문이 그 결론과 후속
범위를 정말 전량 받아들였는가는 작성자의 판단이다. 이 모듈은 본문을 읽지 않는다.

★**사유 태그가 응대를 가른다**: 같은 인자에 여러 조건이 걸려 인자
이름만으로는 «무엇을 고치나»가 안 갈린다. 그래서 거절마다 ``reason_tag`` 가 서고,
고칠 인자가 없는 자리(인용이 없다 · 인용이 옛 판을 새겼다)는 «새 후속 기록으로
이어라»(``USE_OTHER_TOOL`` → ``create_draft``)로 간다.

모듈 경계: 공용 검사 어휘(:class:`~lncontext.body.write_checks.WriteChecks`)와 종결
술어의 층 판정(:mod:`~lncontext.body.reflection_closure`)을 빌려 쓰고, 쓰지 않는다.
쓰기 검증 입구(:class:`~lncontext.body.write_validator.WriteValidator`)가 이 모듈을
얇게 부른다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Sequence, Tuple

from lncontext.body import product_stage_ids as ids
from lncontext.body.citation_role_store import CitationLink, CitationRoleStore
from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.projection import Projection
from lncontext.body.reflection_closure import (
    is_reflection_stage,
    work_stage_tags,
)
from lncontext.body.refusal import Refusal
from lncontext.body.register_request import RegisterRequest
from lncontext.body.write_checks import WriteChecks, dedup, fix_argument
from lncontext.interface_text import (
    NODE_STATE_SUPERSEDED,
    REASON_CITATION_ABSENT,
    REASON_DERIVATION_CYCLE,
    REASON_FOLLOWUP_NOT_NEWER,
    REASON_FOLLOWUP_STAGE_NOT_ELIGIBLE,
    REASON_REFLECTION_NOT_CURRENT,
    REASON_TARGET_ORDINAL_MISMATCH,
    TOOL_CREATE_DRAFT,
)

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리».
FOLLOWED_UP_ARGUMENT = "followed_up_reflection_nos"
CITED_ARGUMENT = "cited_nos"
REFLECTION_ARGUMENT = "reflection_no"
FOLLOWUP_ARGUMENT = "followup_no"
REFLECTION_BODY_ARGUMENT = "reflection_expected_body_text"
FOLLOWUP_BODY_ARGUMENT = "followup_expected_body_text"


def citation_to_mark(
    links: Sequence[CitationLink], reflection_ordinal: int
) -> Optional[CitationLink]:
    """역할을 달 인용 하나 — 대상의 현행 판을 새긴 것 중 가장 나중 것.

    같은 두 끝 사이의 인용이 여럿일 수 있다(복구 병합이 옮겨 온 이력 등). 판이 맞는
    것만 결론 인수가 될 수 있고, 그중 하나면 충분하다. 맞는 것이
    없으면 ``None`` 이다 — 부르는 쪽이 «없음»과 «옛 판»을 *links* 의 유무로 가른다.
    """
    matching = [link for link in links if link.target_ordinal == reflection_ordinal]
    return matching[-1] if matching else None


class FollowupValidation:
    """결론 인수 연결의 판정 — 등록과 사후 표시가 같은 조건을 쓴다."""

    def __init__(
        self,
        checks: WriteChecks,
        process_definition: ProcessDefinition,
        projection: Projection,
        item_store: ItemStore,
        role_store: CitationRoleStore,
    ) -> None:
        self._checks = checks
        self._process = process_definition
        self._projection = projection
        self._items = item_store
        self._roles = role_store

    # ------------------------------------------------------------ 등록

    def validate_registration(
        self, request: RegisterRequest
    ) -> Tuple[Refusal, ...]:
        """확정이 싣고 온 ``followed_up_reflection_nos`` 의 판정 — 전수 수집.

        후속은 지금 태어나는 항목(초안 번호)이다. 그 인용은 같은 트랜잭션에서
        대상의 현행 판을 새기므로 판 불일치는 이 자리에서 생기지 않는다.
        """
        refusals: List[Refusal] = []
        followup_no = request.reservation_no
        # probe·reason 답도 근거 인용이다.
        cited = set(request.citation_targets())
        for reflection_no in dedup(request.followed_up_reflections):
            if reflection_no not in cited:
                refusals.append(
                    fix_argument(
                        "followup_citation_absent",
                        FOLLOWED_UP_ARGUMENT,
                        reason_tag=REASON_CITATION_ABSENT,
                        node_no=reflection_no,
                        expected={CITED_ARGUMENT: reflection_no},
                        actual=list(request.citation_targets()),
                    )
                )
            target = self._reflection_refusal(
                reflection_no, FOLLOWED_UP_ARGUMENT
            )
            if target is not None:
                refusals.append(target)
                continue  # 대상이 서지 않으면 나머지 조건은 판정할 재료가 없다.
            refusals.extend(
                self._order_refusals(
                    reflection_no, followup_no, FOLLOWED_UP_ARGUMENT
                )
            )
            if self._process.is_known(request.stage_tag):
                # 층 어휘 밖은 등록 검증이 이미 말한다(중복 거절 금지).
                refusals.extend(
                    self._stage_refusals(
                        reflection_no,
                        request.stage_tag,
                        request.disposition is not None,
                        FOLLOWED_UP_ARGUMENT,
                    )
                )
            parent = request.derivation_ref
            lineage = (parent, *self._projection.ancestors(parent))
            if reflection_no in lineage:
                refusals.append(
                    fix_argument(
                        "followup_derivation_cycle",
                        FOLLOWED_UP_ARGUMENT,
                        reason_tag=REASON_DERIVATION_CYCLE,
                        node_no=reflection_no,
                        expected="a reflection that is not this node's parent or ancestor",
                        parent_no=parent,
                    )
                )
        if request.followed_up_reflections:
            logger.debug(
                "follow-up registration check — node %d takes over %s · "
                "violations %s",
                followup_no,
                list(request.followed_up_reflections),
                [one.code for one in refusals],
            )
        return tuple(refusals)

    # ------------------------------------------------------------ 사후 표시

    def validate_mark(
        self,
        reflection_no: int,
        followup_no: int,
        reflection_current_body: str,
        followup_current_body: str,
    ) -> Tuple[Refusal, ...]:
        """이미 누운 인용에 결론 인수 역할을 달기 전의 판정 — 전수 수집.

        앞의 둘(대상·후속의 실재)은 조기 종료다: 그 자리에서는 뒤의 검사들이 판정할
        재료(현행 판·층)를 못 읽는다. 같은 관계가 이미 표시돼 있는지는 여기서 보지
        않는다 — 조건이 전부 맞으면 그 재호출은 무변경 성공이고, 그 판정은 op의
        몫이다.
        """
        refusals: List[Refusal] = []
        target = self._reflection_refusal(reflection_no, REFLECTION_ARGUMENT)
        if target is not None:
            return (target,)
        followup = self._followup_refusal(followup_no)
        if followup is not None:
            return (followup,)
        reflection_head = self._items.head(reflection_no)
        followup_head = self._items.head(followup_no)
        assert reflection_head is not None and followup_head is not None
        for item_no, body, ordinal, argument in (
            (
                reflection_no,
                reflection_current_body,
                reflection_head.ordinal,
                REFLECTION_BODY_ARGUMENT,
            ),
            (
                followup_no,
                followup_current_body,
                followup_head.ordinal,
                FOLLOWUP_BODY_ARGUMENT,
            ),
        ):
            cas = self._checks.cas_refusal(item_no, body, ordinal, argument)
            if cas is not None:
                refusals.append(cas)
        refusals.extend(
            self._order_refusals(reflection_no, followup_no, FOLLOWUP_ARGUMENT)
        )
        followup_current = self._items.current(followup_no)
        assert followup_current is not None
        refusals.extend(
            self._stage_refusals(
                reflection_no,
                self._projection.stage_tag_of(followup_no),
                followup_current.disposition is not None,
                FOLLOWUP_ARGUMENT,
            )
        )
        if followup_no in self._projection.ancestors(
            reflection_no
        ) or followup_no in self._projection.descendants(reflection_no):
            refusals.append(
                fix_argument(
                    "mark_derivation_cycle",
                    FOLLOWUP_ARGUMENT,
                    reason_tag=REASON_DERIVATION_CYCLE,
                    node_no=followup_no,
                    expected={REFLECTION_ARGUMENT: reflection_no},
                )
            )
        refusals.extend(
            self._citation_refusals(
                reflection_no, followup_no, reflection_head.ordinal
            )
        )
        logger.debug(
            "follow-up mark check — %d takes over %d · violations %s",
            followup_no,
            reflection_no,
            [one.code for one in refusals],
        )
        return tuple(refusals)

    # ------------------------------------------------------------ 내부

    def _reflection_refusal(
        self, reflection_no: int, argument_name: str
    ) -> Optional[Refusal]:
        """대상이 현행 reflection인가 — 부재·삭제·물러남·층 밖을 한 사유로."""
        absence = self._checks.absence_refusal(reflection_no, argument_name)
        if absence is not None:
            return Refusal(
                case=(
                    "reflection_absent"
                    if absence.case == "node_absent"
                    else "reflection_deleted"
                ),
                values={
                    **absence.values,
                    "reason_tag": REASON_REFLECTION_NOT_CURRENT,
                },
            )
        successor = self._projection.successor_of(reflection_no)
        if successor is not None:
            return fix_argument(
                "reflection_superseded",
                argument_name,
                reason_tag=REASON_REFLECTION_NOT_CURRENT,
                node_no=reflection_no,
                node_state=NODE_STATE_SUPERSEDED,
                expected=successor,
            )
        stage = self._projection.stage_tag_of(reflection_no)
        if stage is None or not is_reflection_stage(self._process, stage):
            return fix_argument(
                "reflection_not_reflection_stage",
                argument_name,
                reason_tag=REASON_REFLECTION_NOT_CURRENT,
                node_no=reflection_no,
                expected=list(self._process.disposition_tags()),
                actual=stage,
            )
        return None

    def _followup_refusal(self, followup_no: int) -> Optional[Refusal]:
        """후속의 실재·현행 ∧ 물러나지 않음 — 물러난 후속은 인수를 못 진다."""
        absence = self._checks.absence_refusal(followup_no, FOLLOWUP_ARGUMENT)
        if absence is not None:
            return absence
        successor = self._projection.successor_of(followup_no)
        if successor is not None:
            return fix_argument(
                "followup_superseded",
                FOLLOWUP_ARGUMENT,
                node_no=followup_no,
                node_state=NODE_STATE_SUPERSEDED,
                expected=successor,
            )
        return None

    @staticmethod
    def _order_refusals(
        reflection_no: int, followup_no: int, argument_name: str
    ) -> Tuple[Refusal, ...]:
        """후속 번호 > 대상 번호 — 번호의 대소가 시간을 대신한다(자기 인용도 여기)."""
        if followup_no > reflection_no:
            return ()
        return (
            fix_argument(
                "followup_not_newer",
                argument_name,
                reason_tag=REASON_FOLLOWUP_NOT_NEWER,
                node_no=reflection_no,
                expected={"min": reflection_no + 1},
                actual=followup_no,
            ),
        )

    def _stage_refusals(
        self,
        reflection_no: int,
        stage_tag: Optional[str],
        has_verdict: bool,
        argument_name: str,
    ) -> Tuple[Refusal, ...]:
        """New marks only. Existing marks keep their historical closure semantics."""
        # Match stable product IDs independently of names and caller roles. Preserve other domains.
        design = tuple(tag for tag in work_stage_tags(self._process)
                       if tag not in (ids.IMPLEMENTATION_ID, ids.INTEGRATION_ID))
        verdicts = tuple(tag for tag in self._process.disposition_tags()
                         if tag == ids.REFLECTION_ID or tag not in ids.PRODUCT_STAGE_IDS)
        if stage_tag in design or (has_verdict and stage_tag in verdicts):
            return ()
        return (
            fix_argument(
                "followup_stage_not_eligible",
                argument_name,
                reason_tag=REASON_FOLLOWUP_STAGE_NOT_ELIGIBLE,
                node_no=reflection_no,
                expected={
                    "stage_tags": list(design),
                    "verdict_stage_tags": list(verdicts),
                },
                actual=stage_tag,
            ),
        )

    def _citation_refusals(
        self, reflection_no: int, followup_no: int, reflection_ordinal: int
    ) -> Tuple[Refusal, ...]:
        """후속 → 대상 인용이 있고 그 판이 대상의 현행 판인가.

        둘 다 인자로 못 고친다 — 인용은 사후에 더할 수 없고 새긴 판도
        바뀌지 않는다. 그래서 응대는 «새 후속 기록으로 이어라»다: 대상을
        ``cited_nos`` 와 ``followed_up_reflection_nos`` 에 함께 실은 새 항목.
        """
        links = self._roles.citations_between(followup_no, reflection_no)
        if not links:
            return (
                Refusal(
                    case="mark_citation_absent",
                    values={
                        "tool": TOOL_CREATE_DRAFT,
                        "reason_tag": REASON_CITATION_ABSENT,
                        "expected": {
                            CITED_ARGUMENT: [reflection_no],
                            FOLLOWED_UP_ARGUMENT: [reflection_no],
                        },
                    },
                ),
            )
        if citation_to_mark(links, reflection_ordinal) is None:
            return (
                Refusal(
                    case="target_ordinal_mismatch",
                    values={
                        "tool": TOOL_CREATE_DRAFT,
                        "reason_tag": REASON_TARGET_ORDINAL_MISMATCH,
                        "expected": {
                            "revision_ordinal": reflection_ordinal,
                            CITED_ARGUMENT: [reflection_no],
                            FOLLOWED_UP_ARGUMENT: [reflection_no],
                        },
                    },
                ),
            )
        return ()
