"""ReserveOp — 추가 2스텝의 첫 스텝.

한 op 안에서 넷이 일어난다: 검증 → **번호 발급** → ``reservation.opened`` →
**대면** → ``confrontation.presented``. 순서가 규율이다:

- **검증이 발급보다 먼저다** — 거절된 예약은 번호를 태우지 않는다(번호는
  재사용되지 않으므로 §1, 거절마다 구멍이 생기면 번호 열이 거절의 이력이 된다).
- ``opened`` 가 **대면보다 먼저다** — 대면은 바깥 검색을 부르는 긴 일이고, 그
  전에 예약이 열려 있어야 만료 창의 기점이 선다.
- ``presented`` 는 **저장 필수분**이다 — 이게 없으면 등록에서 «본 적 없는
  번호에 관계를 선언»하는 경로가 막히지 않는다(R10).

★**형제를 따로 싣는 몫은 없다**. 대면이 모으는 것은 검색 한
벌의 세 몫(벡터·축어·사슬)뿐이고 **형제도 같은 눈금으로 경쟁한다** — 대면의
보증은 «전문 전달»이 아니라 «도달»이다. 유사도에 안 걸린 형제는 **경계의 진술이
계수로 알리고**(«형제 N»), 전수 조망은 계층구조의 몫이며, 그렇게 안 뜬 형제에
병립을 놓는 길은 등록의 명시 병립 지정(``complements``)이다.

계수의 모집단에서 빠지는 것은 물러난 형제다(«물러남 → recall·대면: 제외») —
후계가 그 자리의 정본으로 서기 때문이고, 물러난 몸체로는 병립 간선·핀포인트·
연결관계도로 도달한다.

★**예약 내용은 코퍼스에 넣지 않는다**(마지막) — 취소·만료가 1급 동사라
색인하면 취소분이 코퍼스에 남고, 확정 본문은 등록에서 다시 온다.

★**예약 내용은 원장에도 넣지 않는다**(구현 국소 · :class:`~lncontext.body.
reserved_drafts.ReservedDrafts`). 사건 열에 눕는 것은 계산이 읽는 저장 필수분
뿐이고(``opened`` = 만료 시각·상위 후보 · ``presented`` = 제시 번호 집합),
확정 재료인 요지·본문·층 태그는 **커밋 뒤에** 초안 장부에 앉는다. 커밋 뒤인 것이
규율이다 — 롤백된 예약의 초안이 남으면 원장에 없는 번호의 본문을 들고 있게 된다.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.confrontation_seam import Confrontation
from lncontext.body.notice import Notice
from lncontext.body.open_draft_notice import open_drafts_notice
from lncontext.body.request_form import FormRequest
from lncontext.body.reservation_ledger import ADOPTED_KEY, REPLACES_KEY, STRUCTURED_SPEC_KEY
from lncontext.body.reserve_outcome import AdoptedNode, ReserveOutcome
from lncontext.body.refusal import Refusal
from lncontext.body.write_checks import fix_argument
from lncontext.body.reserved_drafts import ReservedDraft
from lncontext.body.structured_spec_rules import StructuredSpecRules, parsed_spec, takes_structured_specs
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import TOOL_CREATE_DRAFT
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

SURFACE = TOOL_CREATE_DRAFT


class ReserveOp:
    """번호 발급 + 정본 대면을 한 응답으로 융합하는 쓰기 op."""

    def __init__(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_no: int,
        confrontation: Confrontation,
        now: float,
        expiry_window: float,
        actor: Optional[str] = None,
        *, receipt: FormRequest | None = None,
        replaces_no: Optional[int] = None,
        adopted_child_nos: Sequence[int] = (),
        structured_spec: Optional[Tuple[str, str]] = None,
        body_max_chars: Optional[int] = None,
        surface: str = SURFACE,
    ) -> None:
        """*expiry_window* 는 인자다 — §13.1의 **잔여 자리표**(계측 후 확정)라
        상수로 박지 않는다. *now* 도 주입이다: 순서는 시각이 아니라 큐가 정하고
       , 시각 칸은 기록일 뿐이라 표면이 찍어 보낸다.
        """
        self._gist = gist
        self._body = body
        self._stage_tag = stage_tag
        self._parent_no = parent_no
        self._confrontation = confrontation
        self._now = now
        self._receipt = receipt
        self._expiry_window = expiry_window
        self._actor = actor
        # 이 초안이 대체할 node — 장부에 남아 확정의 판정이 읽는다.
        self._replaces_no = replaces_no
        # 이 초안이 세울 concept이 데려갈 자식 — 장부에 판 번호와 함께 남는다.
        self._adopted_child_nos = tuple(adopted_child_nos)
        # 명사·컨셉 전용 문의 명세 ``(kind_tag, spec_json)`` — 있으면 요지·본문은 명세가 렌더하고,
        # 명세는 장부에 남아 확정이 읽는다. *body_max_chars* 는 렌더한 본문을 견줄 이 저장소의 본문 상한이다.
        self._structured_spec = structured_spec
        self._body_max_chars = body_max_chars
        # 이 초안을 연 문 — 장부의 요청 양식과 거절이 이 이름을 단다(명사·컨셉 전용 문).
        self._surface = surface

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> ReserveOutcome:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, self._surface)
        try:
            refusals = body_ctx.validator().validate_reservation(
                self._stage_tag, self._parent_no, self._replaces_no, self._adopted_child_nos
            )
            if self._structured_spec is not None:
                refusals = self._parent_refusals(body_ctx, refusals)
            refusals = (*refusals, *self._structured_refusals(body_ctx))
            if refusals:
                raise WriteRejection(self._surface, refusals)
            parent_no = self._parent_no
            reservation_no = body_ctx.issue_item_number()
            expires_at = self._now + self._expiry_window
            opened: Dict[str, Any] = {
                "parent_ref": parent_no,
                "expires_at": expires_at,
                "actor": self._actor,
            }
            if self._replaces_no is not None:
                opened[REPLACES_KEY] = self._replaces_no
            if self._structured_spec is not None:
                kind_tag, spec_json = self._structured_spec
                opened[STRUCTURED_SPEC_KEY] = {"kind_tag": kind_tag, "spec_json": spec_json}
            adopted = self._adopted_nodes(body_ctx)
            if adopted:
                opened[ADOPTED_KEY] = {str(one.node_no): one.revision_ordinal for one in adopted}
            body_ctx.reservations().append(
                reservation_no, "opened", self._now, opened
            )
            result, notices = self._confront(body_ctx, parent_no)
            result, notices = self._with_open_drafts(body_ctx, reservation_no, result)
            body_ctx.reservations().append(
                reservation_no, "presented", self._now, result.presented_payload()
            )
            form.commit()
            body_ctx.drafts().seat(
                reservation_no,
                ReservedDraft(
                    gist=self._gist,
                    body=self._body,
                    stage_tag=self._stage_tag,
                ),
            )
            logger.debug(
                "draft opened — number %d · parent %d · %d hits shown · "
                "expires at %s",
                reservation_no,
                parent_no,
                len(result.numbers()),
                expires_at,
            )
            return ReserveOutcome(
                reservation_no=reservation_no,
                expires_at=expires_at,
                confrontation=result,
                notices=notices,
                adopted=adopted,
            )
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise

    # ------------------------------------------------------------ 내부

    def _parent_refusals(self, ctx: BodyContext, refusals: Tuple[Refusal, ...]) -> Tuple[Refusal, ...]:
        """전용 문에는 stage 인자가 없다 — 전이 거절을 부모 인자의 거절로 옮긴다.

        expected 는 이 문의 stage 가 설 수 있는 부모의 stage 들이고, actual 은 받은 부모의 stage 다.
        """
        process = ctx.process_definition()
        moved = []
        for one in refusals:
            if one.case != "stage_cannot_follow_parent":
                moved.append(one)
                continue
            parents = [tag for tag in process.names() if process.allows(tag, self._stage_tag)]
            moved.append(fix_argument("structured_parent_not_allowed", "parent_no", expected=parents,
                                      actual=one.values.get("parent_stage_tag"), parent_no=self._parent_no))
        return tuple(moved)

    def _structured_refusals(self, ctx: BodyContext) -> Tuple[Refusal, ...]:
        """명세가 가리키는 node와 렌더한 글의 판정 — 통과하면 요지·본문을 렌더한 글로 바꾼다."""
        if self._structured_spec is None:
            return ()
        process = ctx.process_definition()
        if not takes_structured_specs(process):
            return (Refusal(case="structured_specs_not_taken", values={"reason_tag": "structured_specs_not_taken"}),)
        if self._body_max_chars is None:
            raise ValueError("a structured draft needs the store's body limit to check the rendered body against")
        kind_tag, spec_json = self._structured_spec
        spec = parsed_spec(kind_tag, spec_json)
        rules = StructuredSpecRules(process, ctx.projection(), ctx.items())
        refusals = rules.refusals(spec)
        if refusals:
            return refusals
        (self._gist, self._body), too_long = rules.rendered(kind_tag, spec, self._body_max_chars)
        logger.debug("structured draft rendered — kind %s · summary %r", kind_tag, self._gist)
        return too_long

    def _adopted_nodes(self, ctx: BodyContext) -> Tuple[AdoptedNode, ...]:
        """데려갈 자식들의 지금 판 — 번호 차례.

        검증을 지났으므로 자식마다 현행 판이 있다. 판이 없으면 검증과 이 읽기 사이에 같은
        트랜잭션 안에서 저장소가 어긋난 것이라 크게 멈춘다.
        """
        nodes = []
        for node_no in sorted(set(self._adopted_child_nos)):
            head = ctx.items().head(node_no)
            if head is None:
                raise RuntimeError(
                    f"adopted child {node_no} has no current revision after the draft check passed; "
                    "the store changed inside one transaction"
                )
            nodes.append(AdoptedNode(
                node_no=node_no,
                summary_text=head.gist,
                body_text=head.body,
                body_state=head.body_state,
                revision_ordinal=head.ordinal,
            ))
        if nodes:
            logger.debug(
                "draft adopts — %s",
                [(one.node_no, one.revision_ordinal) for one in nodes],
            )
        return tuple(nodes)

    def _confront(
        self, ctx: BodyContext, parent_no: int
    ) -> Tuple[ConfrontationResult, Tuple[Notice, ...]]:
        """검색 한 벌 그대로 + 경계의 진술에 **형제 계수**(4~5항).

        히트는 손대지 않는다 — 검색 한 벌이 문턱∧최소∧상한으로 고른 것이 곧
        대면이다. 이 op이 더하는 것은 그 창이 **못 실은 것의 크기**뿐이다.
        """
        if not ctx.process_definition().stage_confronts(self._stage_tag):
            skipped = ConfrontationResult(
                hits=(),
                above_threshold=0,
                boundary={
                    "population": 0,
                    "above_threshold_count": 0,
                    "is_everything_flag": True,
                    "confrontation_skipped": True,
                },
            )
            counted = self._counted_boundary(skipped.boundary, ctx, parent_no)
            return skipped.with_boundary(counted, ()), ()
        result = self._confrontation.search(
            self._gist, self._body, self._stage_tag, parent_no
        )
        notices: Tuple[Notice, ...] = result.notices
        if not result.hits and not result.boundary:
            # 구조 위배의 관측이라 응답이 아니라 **로그**의 자리다 — 부르는 쪽이
            # 고칠 수 있는 것이 아무것도 없다(우리 층의 병이다).
            logger.error(
                "zero hits shown and no boundary values — the search seam "
                "did not say what came to zero"
            )
        counted = self._counted_boundary(result.boundary, ctx, parent_no)
        return result.with_boundary(counted, notices), notices

    def _with_open_drafts(
        self, ctx: BodyContext, own_no: int, result: ConfrontationResult
    ) -> Tuple[ConfrontationResult, Tuple[Notice, ...]]:
        """대면 고지 끝에 열린 초안 고지 하나를 더한다.

        열린 초안은 아직 node가 아니라 검색에 걸리지 않는다 — 제시 번호 집합은
        그대로 두고 고지로만 싣는다.
        """
        ledger = ctx.reservations()
        notice = open_drafts_notice(
            own_no,
            ledger.open_reservations(),
            ledger.opened_payload,
            ctx.drafts().of,
            self._now,
        )
        if notice is None:
            return result, result.notices
        notices = (*result.notices, notice)
        return result.with_boundary(result.boundary, notices), notices

    def _counted_boundary(
        self,
        boundary: Dict[str, Any],
        ctx: BodyContext,
        parent_no: int,
    ) -> Dict[str, Any]:
        """경계의 값에 «형제 수» 한 칸 — 대면이 못 실은 것을 계수가 말한다.

        형제가 유사도에 안 걸려 안 실렸을 때 그 사실이 **침묵이 되지 않게**
        하는 자리다(«0건은 거절이 아니라 경계의 진술»의 같은 결). 상위는
        언제나 실려 오므로(뿌리 특례가 없다) 모집단도 언제나 있다:
        루트 아래에 세우는 요청이면 그 형제가 루트의 현행 자식들이다.
        """
        count = self._sibling_population(ctx, parent_no)
        logger.debug(
            "sibling count — parent %d has %d searchable current children",
            parent_no,
            count,
        )
        return {**boundary, "sibling_count": count}

    @staticmethod
    def _sibling_population(ctx: BodyContext, parent_no: int) -> int:
        """상위 후보의 현재-자식 중 **검색 가능 현행**의 수.

        계수의 모집단이 검색의 모집단과 같아야 «N 중 몇이 실렸나»가 읽힌다 —
        물러난 형제는 검색에도 없으므로 여기서도 빠진다.
        """
        projection = ctx.projection()
        return sum(
            1
            for child in ctx.edges().children_current(parent_no)
            if projection.current_of(child) is not None
            and not projection.is_withdrawn(child)
        )
