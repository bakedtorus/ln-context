"""예약의 문 — 아직 아무것도 눕지 않은 자리의 판정.

지키는 것 셋: 층 태그가 이 저장소의 어휘 안인가 · 파생 상위가 실재·현행인가 ·
그 상위에서 이 층으로 가는 전이가 표에 있는가.

★**내용의 꼴은 여기 없다**: 요지·본문의 공백과 상한은 저장소를 안
봐도 참인 조건이라 **선언**(:class:`~lncontextservice.surface.request_shape.Field`)이
지고, 그 자리는 본체에 도달하지 않는다.

★**뿌리 특례가 없다**: 파생 상위는 언제나 실려 오고, 최상위에 세울
때 부르는 쪽이 적는 값이 프로젝트 루트 번호(:data:`~lncontext.interface_text.
ROOT_NODE_NO`)다 — «안 주면 뿌리»가 사라져 «침묵 뿌리화»라는 물음 자체가 없다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Sequence, Tuple

from lncontext.body.declared_replacement import replaced_sibling_refusal
from lncontext.body.draft_adoption import ADOPTED_ARGUMENT, adoption_refusals_at_draft
from lncontext.body.refusal import Refusal
from lncontext.body.write_checks import WriteChecks

logger = logging.getLogger(__name__)

# 이 문이 거절할 때 가리키는 인자 이름 — 부르는 쪽이 고칠 자리의 이름이다.
STAGE_TAG_ARGUMENT = "stage_name"
PARENT_ARGUMENT = "parent_no"


class ReservationValidation:
    """예약 검증 — 판정만 한다."""

    def __init__(self, checks: WriteChecks) -> None:
        self._checks = checks

    def validate_reservation(
        self,
        stage_tag: str,
        parent_no: int,
        replaces_no: Optional[int] = None,
        adopted_child_nos: Sequence[int] = (),
    ) -> Tuple[Refusal, ...]:
        """예약 검증 — 층 어휘 · 상위 실재 · 전이 표 · 밝힌 대체 또는 자식 상한.

        *replaces_no* 는 이 초안이 대체할 node다. 그 node가 parent_no의
        같은 stage 현행 자식이면 대체는 자식 수를 늘리지 않으므로 상한 판정을 부르지 않는다.
        """
        refusals: List[Refusal] = []
        vocabulary = self._checks.stage_tag_refusal(
            STAGE_TAG_ARGUMENT, stage_tag
        )
        if vocabulary is not None:
            refusals.append(vocabulary)
        parent = self._checks.parent_absence_refusal(
            parent_no, PARENT_ARGUMENT
        )
        if parent is not None:
            refusals.append(parent)
        else:
            # 종속: 상위가 실재할 때만 전이를 물을 수 있다(부모 태그가 필요).
            transition = self._checks.transition_refusal(
                parent_no, stage_tag, STAGE_TAG_ARGUMENT
            )
            if transition is not None:
                refusals.append(transition)
        if not refusals and adopted_child_nos:
            # 새 concept이 데려갈 자식 — 대체와 함께 오면 그 겹침도 여기서 말한다.
            refusals.extend(self._adoption_refusals(
                stage_tag, parent_no, replaces_no, adopted_child_nos
            ))
        elif not refusals and replaces_no is not None:
            # 밝힌 대체 — 맞으면 상한을 지나치고, 틀리면 상한은 보지 않는다.
            replaced = replaced_sibling_refusal(
                self._checks.replaced_facts(replaces_no), parent_no, stage_tag
            )
            if replaced is not None:
                refusals.append(replaced)
        elif not refusals:
            # 자식 상한 — 앞 판정이 다 통과해야 재료가 뜻을 갖는다.
            cap = self._checks.child_cap_refusal(
                parent_no, stage_tag, PARENT_ARGUMENT
            )
            if cap is not None:
                refusals.append(cap)
        logger.debug(
            "draft check — stage tag %r · parent %d · replaces %r · adopts %s · violations %s",
            stage_tag,
            parent_no,
            replaces_no,
            list(adopted_child_nos),
            [one.code for one in refusals],
        )
        return tuple(refusals)

    def _adoption_refusals(
        self,
        stage_tag: str,
        parent_no: int,
        replaces_no: Optional[int],
        adopted_child_nos: Sequence[int],
    ) -> Tuple[Refusal, ...]:
        """데려갈 자식의 판정 다섯과, 그것이 다 통과하면 데려갈 자식을 뺀 상한.

        없거나 지워진 번호는 지금의 node 거절이고, 나머지는 잎 :mod:`~lncontext.body.draft_adoption` 이 판정한다.
        """
        found: List[Refusal] = []
        present: List[int] = []
        for node_no in dict.fromkeys(adopted_child_nos):
            absence = self._checks.absence_refusal(node_no, ADOPTED_ARGUMENT)
            if absence is None:
                present.append(node_no)
            else:
                found.append(absence)
        found.extend(adoption_refusals_at_draft(
            adopted_child_nos,
            self._checks.adopted_facts(present),
            parent_no=parent_no,
            stage_tag=stage_tag,
            concept_tags=self._checks.concept_stage_tags(),
            replaces_no=replaces_no,
        ))
        if found:
            return tuple(found)
        cap = self._checks.child_cap_refusal(
            parent_no, stage_tag, PARENT_ARGUMENT, excluded_nos=frozenset(adopted_child_nos)
        )
        return () if cap is None else (cap,)
