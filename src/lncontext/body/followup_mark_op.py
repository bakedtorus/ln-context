"""MarkCitationAsReflectionFollowupOp — 이미 누운 인용에 결론 인수 역할을 다는 문.

후속이 이미 확정돼 있고 그 후속이 대상 reflection을 이미 인용했을 때, 그 인용이
«대상의 결론을 전량 이어받는다»는 역할 사건 하나를 더한다. **새 간선이 아니다**
— 인용의 두 끝·새긴 판·이웃은 그대로이고, ``citation`` 표도 안
바뀐다. 사건은 :class:`~lncontext.body.citation_role_store.CitationRoleStore` 에
눕고 지워지지 않는다.

**한 트랜잭션이다**: 검증 → 역할 사건 → 파생 상태 표의 영향 사슬(대상 reflection과
그 조상들) → commit. 어느 자리에서든 실패하면 전부 되돌아간다(중단 원자성).

★**같은 관계·같은 판의 재호출은 무변경 성공이다**: 조건이 전부 맞고
그 인용에 이미 같은 역할이 누워 있으면 아무것도 안 쓰고 성공하며, 응답의
``already_marked_flag`` 가 그 사실을 말한다. 다른 판·없는 인용은 무변경 거절이다.

★**본문도 verdict도 안 바뀐다**: 판을 세우지 않으므로 색인도 그대로다. 닫힘은 대상
reflection의 *파생 상태*가 바뀌는 것이고(후속 인수에 의한 resolved), 후속의 완료를
뜻하지 않는다 — 후속은 제 자리에서 열린 채 남는다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.followup_validation import citation_to_mark
from lncontext.body.reflection_closure import FOLLOWUP_ROLE
from lncontext.body.request_form import FormRequest
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import TOOL_MARK_CITATION_AS_REFLECTION_FOLLOWUP
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

SURFACE = TOOL_MARK_CITATION_AS_REFLECTION_FOLLOWUP


@dataclass(frozen=True)
class FollowupMarkOutcome:
    """표시의 결과 — 대상·후속·이번에 눕혔는가·대상의 지금 닫힘."""

    reflection_no: int
    followup_no: int
    already_marked: bool
    close_basis: Optional[str]
    followup_nos: Tuple[int, ...]


class MarkCitationAsReflectionFollowupOp:
    """검증 → 역할 사건 + 영향 사슬, 한 트랜잭션."""

    def __init__(
        self,
        reflection_no: int,
        followup_no: int,
        reflection_current_body: str,
        followup_current_body: str,
        now: float,
        actor: Optional[str] = None,
        *, receipt: FormRequest | None = None,
    ) -> None:
        """두 본문 다 **읽은 그대로의 현행**이다(CAS 두 번).

        *actor* 는 판에 실리지 않는다 — 이 문은 판을 세우지 않는다. 로그의
        자리로만 산다(대체·부모만 옮기는 재배치와 같은 처지).
        """
        self._reflection_no = reflection_no
        self._followup_no = followup_no
        self._reflection_body = reflection_current_body
        self._followup_body = followup_current_body
        self._now = now
        self._receipt = receipt
        self._actor = actor

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> FollowupMarkOutcome:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, SURFACE)
        try:
            faults = body_ctx.validator().validate_followup_mark(
                self._reflection_no,
                self._followup_no,
                self._reflection_body,
                self._followup_body,
            )
            if faults:
                raise WriteRejection(SURFACE, faults)
            head = body_ctx.items().head(self._reflection_no)
            assert head is not None  # 검증이 부재를 이미 걸렀다.
            roles = body_ctx.citation_roles()
            links = roles.citations_between(
                self._followup_no, self._reflection_no
            )
            link = citation_to_mark(links, head.ordinal)
            if link is None:
                raise RuntimeError(
                    f"no citation from {self._followup_no} to "
                    f"{self._reflection_no} at revision {head.ordinal} — "
                    "validation was bypassed"
                )
            already = any(
                roles.has_role(one.seq, FOLLOWUP_ROLE)
                for one in links
                if one.target_ordinal == head.ordinal
            )
            if already:
                form.commit(node_nos=(self._reflection_no, self._followup_no))
                logger.debug(
                    "follow-up mark — %d already takes over reflection %d "
                    "(no change)",
                    self._followup_no,
                    self._reflection_no,
                )
            else:
                roles.append(link.seq, FOLLOWUP_ROLE, self._now)
                # 영향 노드는 대상 reflection 하나다 — 그 사슬을 루트까지 되세운다.
                # 후속 쪽은 아무것도 안 바뀌었다(후속의 상태는 재료가 아니다).
                body_ctx.tree_state().refresh_chains([self._reflection_no])
                form.commit(node_nos=(self._reflection_no, self._followup_no))
                logger.info(
                    "follow-up mark — node %d takes over the conclusion of "
                    "reflection %d (citation seq %d · actor %r)",
                    self._followup_no,
                    self._reflection_no,
                    link.seq,
                    self._actor,
                )
            projection = body_ctx.projection()
            return FollowupMarkOutcome(
                reflection_no=self._reflection_no,
                followup_no=self._followup_no,
                already_marked=already,
                close_basis=projection.close_basis_of(self._reflection_no),
                followup_nos=projection.followup_nos_of(self._reflection_no),
            )
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise
