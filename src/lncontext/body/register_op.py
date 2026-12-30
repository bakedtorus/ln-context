"""RegisterOp — 추가 2스텝의 둘째 스텝.

**한 트랜잭션이다.** 부분 성공은 «번호는 소모됐는데 항목이 없다»라 금지이고
, 그래서 검증도 이 op 안에서 돈다 — 큐 밖 사전 검증은 검증이 지키려는
창을 다시 연다.

통과하면 눕는 것과 **그 순서**(마지막):

1. ``item.added`` 판 1(태그·처분 포함)
2. 파생 간선(생성 = 현재 = 파생 참조)
3. 근거 인용 간선들 — 명시 인용(``cited_nos``) · **그때-판 스탬프** · related 답은 제 표의
   related 연결로 따로 눕는다(137의 «관련은 인용 간선으로»를 바꿨다) — 그리고
   ``followed_up_reflections`` 의 대상마다 그 인용의 **결론 인수 역할 사건**(새 간선이 아니다)
4. 병립(보완) 간선들 — «보완» 응답 ∪ 명시 병립 지정(중복 접기)
5. ``confrontation.answered``(응답한 것만) · ``reservation.committed`` — 확정 사건은 쓰는 이가
   넘긴 ``cited_nos`` 를 싣는다(옛 확정과 가르는 표식)
6. 색인 편입
7. **파생 상태 표의 되세우기** — 새 항목의 사슬을 루트까지.
   사건과 같은 트랜잭션이라 폼이 되돌아가면 표도 함께 되돌아간다.
   결론을 이어받힌 reflection의 사슬도 함께 선다 — 표의 영향 노드 확장이 새
   항목에서 그 reflection을 찾는다.

★**이 문은 남의 자리를 물리지 않는다**: 일반 대체 인자가 걷혀, 이미 선
잎으로 물리는 대체는 대체 문(:mod:`~lncontext.body.supersede_op`)의 것이다. 그래서 영향
노드는 보통 새 항목 하나다. 예외는 둘이다. 하나는 같은 세션이 한 시간 안에 쓴 자식 없는
같은 stage의 node를, 그것을 인용한 이 확정이 제 자신을 근거로 물리는 길이다(:mod:`~lncontext.body.recent_own_supersession`). 그 node는 자식이 없어 이행이 없다. 다른
하나는 초안이 밝힌 대체 node를 reflection 근거로 물리는 길이다(:mod:`~lncontext.body.declared_replacement`). 그 쓰기는 대체 문과 같은 한 벌
(:func:`~lncontext.body.supersession_write.write_supersession`)이고, 대상의 자식이 새 node
아래로 옮겨진다. 밝힌 대체는 그 node를 이 트랜잭션에서 물리지 않고는 확정되지 않는다.

★**편입을 커밋 앞에 둔다**(국소 결정 · 보고 대상): 정본이 편입을 «통과하면 눕는
것»에 함께 적었고, 커밋 뒤로 빼면 색인 실패가 «성공했다는 응답 + 안 검색되는
항목»이 되어 부분 성공 금지와 어긋난다. 색인은 파생 상태라 롤백돼도 사건 열이
진실이다.

★**«예약본 그대로 확정»(``as_reserved``)의 갈아끼움도 이 안이다**(사용자
2026-08-12). 요지·본문·층 태그를 **초안 장부**에서 떠 오는 일이 **op 진입에서 한
번** 일어나고, 그 뒤로는 검증도 눕히기도 재대면도 전부 그 요청을
본다 — **갈아끼워진 같은 요청**이다(두 자리에서 각자 떠 오면 둘이 갈린다). 표면에서 미리 읽지 않는 이유는 §0의
결 그대로다 — 큐 밖에서 예약을 읽으면 읽은 시점과 이 트랜잭션 사이에 취소·만료가
눕는 창이 열린다. 여기서는 라이터의 전순서 위라 그 창이 없다. 재료가 없으면
갈아끼우지 않고 원본대로 둔다 — 무엇이 병인지는 검증이 말한다(예약이 닫혔으면
R4~R7, 예약은 살아 있는데 초안이 없으면 ``RESERVED_DRAFT_ABSENT``).

★**확정 재료는 저장된 사실이 아니라 이 서버 수명의 메모리다**(:class:`~lncontext.
body.reserved_drafts.ReservedDrafts`). 그래서 이 op이 초안 장부에 지는 몫이 셋
이다: 가) 확정에 성공하면 **지운다** 나) 형제 프로세스가 먼저 닫은 예약을 만나도
**지운다**(누수 방지 — 장부 크기가 열린 예약에 유계여야 한다) 다) 표류 거절의
재대면이 제출 본문을 **새 기준으로 앉힌다**.

★**표류 거절만은 거절하면서 사건 하나를 남긴다.** 확정 내용으로 재대면한 결과를
거절에 동반하고 **예약은 살려 두는데**, 그 재대면의 ``presented`` 를 눕히지 않으면
다음 시도에서 «방금 보여 준 번호»에 답하는 길이 제시 집합 검사로 막힌다. 정본이
여러 대면의 **합집합**을 제시 집합으로 읽는 것도 재대면이 저장된다는 전제 위에 서
있다. 나머지 모든 거절은 저장 사건을 0으로 남긴다.

★**재대면은 제출 본문을 baseline으로 무조건 다시 앉힌다**(버그 고침).
앞 판은 초안이 살아 있으면 앉히지 않았는데, 표면의 표류 계량은 **앉아 있는 초안
본문**과 재므로 같은 본문으로 다시 부르면 같은 표류로 또 거절됐다 — 거절이 가리킨
«그대로 다시»가 MCP 경로에서 영영 성립하지 않는 자리였다. 앉히면 표류 문턱이
스스로 따라간다는 우려는 이 자리에 해당하지 않는다: 재대면이 곧 «이 내용이 정본과
마주쳤다»는 사건이고, 문턱이 지키려는 것은 «대면 없이 다른 글이 눕는 것»이지 «두
번 대면한 글»이 아니다.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.confrontation_seam import Confrontation
from lncontext.body.corpus_seam import CorpusIndexer
from lncontext.body.declared_replacement import (
    ReplacingCommit,
    as_replacement_reason_refusal,
    declared_replacement_refusals,
)
from lncontext.body.draft_adoption import adoption_refusals_at_commit
from lncontext.body.followup_validation import citation_to_mark
from lncontext.body.hit_response import RELATED
from lncontext.body.related_link_split import EXPLICIT_CITATIONS_KEY
from lncontext.body.item_store import ItemStore
from lncontext.body.recent_own_supersession import (
    SupersededCandidate,
    SupersedingCommit,
    recent_own_supersession_refusals,
)
from lncontext.body.reflection_closure import FOLLOWUP_ROLE
from lncontext.body.refusal import Refusal
from lncontext.body.register_outcome import RegisterOutcome
from lncontext.body.supersession_write import write_supersession
from lncontext.body.register_request import RegisterRequest
from lncontext.body.request_form import FormRequest, RequestForm
from lncontext.body.reservation_ledger import DECISION_RELEVANCE_KEY, STATE_OPEN
from lncontext.body.reserved_drafts import ReservedDraft
from lncontext.body.structured_spec_rules import (STAGE_OF_KIND, StructuredSpecRules, parsed_spec, spec_citations,
                                                  structured_door_refusal, takes_structured_specs)
from lncontext.body.disposition_conditions import (
    DispositionConditions,
    standing_disposition,
)
from lncontext.body.work_ledger_validation import WorkLedgerValidation
from lncontext.body.write_checks import WriteChecks, fix_argument
from lncontext.body.work_queries import (
    is_completion_stage,
    next_work_rows,
    read_work_state,
)
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    REASON_DISPOSED_OTHERWISE,
    WORK_DISPOSITION_TAKEOVER,
    PARALLEL_COMPLEMENTS,
    PARALLEL_SUPERSEDES,
    REFUSAL_RETRY_SAME,
    RELOCATION_REASON_ADOPTED,
    TOOL_COMMIT_DRAFT,
)
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

# 확정의 기본 문 이름 — 부르는 문이 넷이라 **어느 문이었나는 인자로 온다**.
# 거절 응답이 «어느 문에서 났나»를 그 값 하나로만 말하게 됐으므로, 여기서
# 한 이름을 고정하면 고쳐서 확정한 요청의 거절이 «그대로 확정»의 것으로 읽힌다.
DEFAULT_SURFACE = TOOL_COMMIT_DRAFT
# 확정 문의 이어받기 인자 이름.
TAKEN_OVER_ARGUMENT = "taken_over_nos"


class RegisterOp:
    """검증 전수 → 항목 판 + 간선들 + 색인, 전부 한 트랜잭션."""

    def __init__(
        self,
        request: RegisterRequest,
        corpus: CorpusIndexer,
        confrontation: Confrontation,
        now: float,
        surface: str = DEFAULT_SURFACE,
        *, receipt: FormRequest | None = None,
        caller_key: Optional[str] = None,
        session_of: Optional[Callable[[str], str]] = None,
        body_max_chars: Optional[int] = None,
    ) -> None:
        """*caller_key* 는 이 확정을 부른 호출의 호출자 key 다.

        op 은 라이터 스레드에서 돌아 호출 귀속의 ContextVar 가 비어 있으므로, 문이
        요청 스레드에서 읽어 *receipt* 처럼 명시 인자로 넘긴다. 귀속되지 않은 호출은
        ``None`` 이고 판의 칸이 그대로 비어 «귀속 미상»을 말한다.

        *session_of* 는 호출자 key에서 세션 부분을 떼는 함수다 — 세션 key의
        꼴은 호출 귀속이 정하므로 문이 넘긴다. ``supersedes_own_recent_no`` 가 온 확정에만
        쓰이고, 그때 없으면 배선 결함이라 크게 멈춘다.
        """
        self._request = request
        self._caller_key = caller_key
        self._session_of = session_of
        self._corpus = corpus
        self._confrontation = confrontation
        self._now = now
        self._receipt = receipt
        self._surface = surface
        # 고쳐서 확정하는 명사·컨셉 문이 렌더한 본문을 견줄 이 저장소의 본문 상한.
        self._body_max_chars = body_max_chars

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> RegisterOutcome:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, self._surface)
        # 예약본 갈아끼움은 **여기 한 번**이고, 그 뒤 소비처 전량이 같은
        # 요청을 본다.
        self._request = self._reserved_text(body_ctx, self._request)
        request = self._request
        try:
            request, spec_refusals = self._with_structured_spec(body_ctx, request)
            self._request = request
            refusals = (*spec_refusals, *body_ctx.validator().validate_registration(request))
            refusals = (*refusals, *self._claim_refusals(body_ctx))
            refusals = (*refusals, *self._takeover_refusals(body_ctx))
            refusals = (*refusals, *self._recent_own_refusals(body_ctx))
            refusals = (*refusals, *self._declared_replacement_refusals(body_ctx))
            refusals = (*refusals, *self._adoption_refusals(body_ctx))
            if refusals:
                self._reject(body_ctx, refusals, form)
            outcome = self._lay(body_ctx, request.derivation_ref)
            if request.structured_spec is not None:
                # 명세는 이 판의 것이다 — 판과 같은 트랜잭션에 눕는다.
                kind_tag, spec_json = request.structured_spec
                body_ctx.items().put_structured_spec(outcome.item_no, outcome.revision_ordinal, kind_tag, spec_json)
            # 파생 상태 표는 사건과 **같은 트랜잭션**에서 따라 선다
            # 영향 노드는 새 항목 하나다(대체는 이 문의
            # 일이 아니다).
            body_ctx.tree_state().refresh_chains([outcome.item_no])
            outcome = self._claim(body_ctx, outcome)
            outcome = self._take_over_old_work(body_ctx, outcome)
            outcome = self._supersede_recent_own(body_ctx, outcome)
            outcome = self._retire_declared_on_reason(body_ctx, outcome)
            outcome = self._adopt_children(body_ctx, outcome)
            form.commit(node_nos=(outcome.item_no, *outcome.adopted_child_nos))
            # 확정이 곧 초안의 종결이다 — 커밋 뒤에 지운다(롤백된 확정이 재료를
            # 앗아가면 다음 시도가 프로세스 경계 거절을 만난다).
            body_ctx.drafts().release(request.reservation_no)
            logger.debug(
                "commit laid — number %d · stage tag %r · %d citations · "
                "%d complements",
                outcome.item_no,
                outcome.stage_tag,
                outcome.citation_count(),
                outcome.complement_count(),
            )
            return outcome
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise

    # ------------------------------------------------- 예약본 그대로 확정

    @staticmethod
    def _reserved_text(
        ctx: BodyContext, request: RegisterRequest
    ) -> RegisterRequest:
        """``as_reserved`` 면 요지·본문·층 태그를 **초안 장부에서** 갈아끼운다.

        이 갈아끼움이 트랜잭션 안(라이터 큐 위)이라 «떠 온 예약»과 «검증이 보는
        예약»이 같은 것이 보장된다 — 표면에서 미리 읽으면 그 사이에 취소·만료가
        눕는 창이 열린다(«경합·만료 경계는 시각 비교가 아니라 큐 순서로»).
        초안 장부도 라이터 스레드의 것이라 같은 전순서 위에 있다.

        초안이 없으면 **원본 그대로 둔다** — 여기서 «내용 결손»으로 바꿔 말하면
        진짜 병(예약 상태 R4~R7 ∪ ``RESERVED_DRAFT_ABSENT``)이 형식 위반의
        그림자에 가려진다.
        """
        if not request.as_reserved:
            return request
        draft = ctx.drafts().of(request.reservation_no)
        if draft is None:
            logger.debug(
                "commit as drafted — the draft of %d is not in this "
                "process (validation will say why)",
                request.reservation_no,
            )
            return request
        replaced = replace(
            request,
            gist=draft.gist,
            body=draft.body,
            stage_tag=draft.stage_tag,
        )
        logger.debug(
            "commit as drafted — laying the summary, body and stage tag "
            "(%r) of draft %d as they are",
            replaced.stage_tag,
            replaced.reservation_no,
        )
        return replaced

    # ------------------------------------------------- 구조화 명세

    def _with_structured_spec(
        self, ctx: BodyContext, request: RegisterRequest
    ) -> Tuple[RegisterRequest, Tuple[Refusal, ...]]:
        """명세를 실은 확정 — 실린 명세나 초안 장부의 명세로 그 node가 눕힐 인용을 채운다.

        고쳐서 확정하는 전용 문이 실은 명세면 요지·본문도 명세가 렌더한다. 명세가 가리키는 node가 서지 않으면 그
        거절만 내고 인용은 채우지 않는다 — 같은 번호가 인용의 거절로 다시 서지 않게 한다. 명세 없는 초안은 그대로다.
        """
        declared = request.structured_spec or ctx.reservations().declared_structured_spec(request.reservation_no)
        if declared is None:
            return request, ()
        kind_tag, spec_json = declared
        process = ctx.process_definition()
        if not takes_structured_specs(process):
            return request, (Refusal(case="structured_specs_not_taken",
                                     values={"reason_tag": "structured_specs_not_taken"}),)
        opened_kind = ctx.reservations().declared_structured_spec(request.reservation_no)
        if opened_kind is not None and opened_kind[0] != kind_tag:
            # 다른 kind 의 전용 문으로 온 확정 — 그 초안을 연 kind 의 문으로 보낸다.
            return request, (structured_door_refusal(opened_kind[0], request.reservation_no),)
        if request.stage_tag != STAGE_OF_KIND[kind_tag]:
            logger.warning("structured draft %d committed on stage %r, not %r — refused to its own door",
                           request.reservation_no, request.stage_tag, STAGE_OF_KIND[kind_tag])
            return request, (structured_door_refusal(kind_tag, request.reservation_no),)
        spec = parsed_spec(kind_tag, spec_json)
        rules = StructuredSpecRules(process, ctx.projection(), ctx.items())
        refusals = rules.refusals(spec)
        if refusals:
            return replace(request, structured_spec=declared), refusals
        if request.structured_spec is not None and not request.as_reserved:
            if self._body_max_chars is None:
                raise ValueError("an edited structured commit needs the store's body limit")
            (gist, body), too_long = rules.rendered(kind_tag, spec, self._body_max_chars)
            request = replace(request, gist=gist, body=body)
            refusals = too_long
        return replace(request, structured_spec=declared, spec_citations=spec_citations(spec)), refusals

    # ------------------------------------------------------------ 거절

    def _reject(
        self, ctx: BodyContext, refusals: Tuple[Refusal, ...], form: RequestForm
    ) -> None:
        """거절 — 표류면 재대면 결과를 동반하고 그 대면만 저장한다.

        ★**닫힌 예약을 만나면 초안을 지운다**: 취소·만료·확정은 형제 프로세스가
        눕혔을 수 있고, 그 사건은 내 메모리에 안 온다. 이 자리가 그 사실을 처음
        보는 곳이라 여기서 정리하지 않으면 초안이 영영 남는다(장부의 크기는 열린
        예약에 유계여야 한다).
        """
        drifted = any(
            one.code == REFUSAL_RETRY_SAME for one in refusals
        )
        open_still = (
            ctx.reservations().state(self._request.reservation_no)
            == STATE_OPEN
        )
        if drifted and open_still:
            refusals, reseat = self._reconfront(ctx, refusals)
            error = WriteRejection(self._surface, refusals)
            form.refuse(error, retain_observation=True)
            ctx.drafts().seat(self._request.reservation_no, reseat)
        else:
            error = WriteRejection(self._surface, refusals)
            form.refuse(error)
            if not open_still:
                ctx.drafts().release(self._request.reservation_no)
        raise error

    def _reconfront(
        self, ctx: BodyContext, refusals: Tuple[Refusal, ...]
    ) -> Tuple[Tuple[Refusal, ...], ReservedDraft]:
        """확정 내용으로 다시 대면하고 그 결과를 표류 거절의 값에 얹는다.

        **벌이 아니라 한 바퀴 더 도는 문이다** — 예약은 살아 있고, 재대면에서 본
        번호는 다음 시도에서 응답 가능해야 하므로 ``presented`` 가 한 번 더
        눕는다(제시 집합은 합집합).

        ★**제출 내용이 언제나 새 기준이 된다**(둘째 반환값 — 앉히는 것은 커밋
        뒤라 :meth:`_reject` 가 한다). 그래야 거절이 가리킨 «같은 호출을 그대로
        다시»가 실제로 성립한다: 표면의 계량은 앉아 있는 초안 본문과 재므로,
        앉히지 않으면 같은 본문이 같은 표류로 영원히 거절된다(모듈 도크의 버그).
        """
        request = self._request
        opened = ctx.reservations().opened_payload(request.reservation_no)
        parent_ref = None if opened is None else opened.get("parent_ref")
        result = self._confrontation.search(
            request.gist,
            request.body,
            request.stage_tag,
            None if parent_ref is None else int(parent_ref),
        )
        ctx.reservations().append(
            request.reservation_no,
            "presented",
            self._now,
            {**result.presented_payload(), "reconfrontation": True},
        )
        reseat = ReservedDraft(
            gist=request.gist,
            body=request.body,
            stage_tag=request.stage_tag,
        )
        logger.error(
            "commit drift refused — draft %d is still open, %d re-shown "
            "hits are attached and the submitted body is now the baseline",
            request.reservation_no,
            len(result.numbers()),
        )
        reloaded: List[Refusal] = []
        for one in refusals:
            if one.code != REFUSAL_RETRY_SAME:
                reloaded.append(one)
                continue
            reloaded.append(
                Refusal(
                    case=one.case,
                    values={
                        **one.values,
                        # 제시 번호 전량을 node 인덱스로 — 집합이다.
                        "similar_nodes": result.node_indexes(result.numbers()),
                        "scope": result.scope.as_dict(),
                    },
                )
            )
        return tuple(reloaded), reseat

    # ------------------------------------------------------------ 성공

    def _lay(self, ctx: BodyContext, parent_no: int) -> RegisterOutcome:
        request = self._request
        item_no = request.reservation_no
        items = ctx.items()
        edges = ctx.edges()
        laid = items.append_revision(
            birth=ctx.birth_issuer().issue(),
            item_no=item_no,
            verb="add",
            gist=request.gist,
            body=request.body,
            body_digest=ItemStore.digest_of(request.body),
            captured_at=self._now,
            actor=request.actor,
            stage_tag=request.stage_tag,
            disposition=request.disposition,
            caller_key=self._caller_key,
        )
        edges.add_derivation(child=item_no, parent=parent_no)
        citations = self._cite(ctx, item_no)
        related = self._relate(ctx, item_no)
        followed_up = self._take_over(ctx, item_no)
        # 명시 지정 ∪ «보완» 응답 — 합집합은 요청 한 자리가 소유한다.
        complements = request.complement_targets()
        for target in complements:
            edges.add_parallel(
                from_no=item_no,
                to_no=target,
                attr=PARALLEL_COMPLEMENTS,
                ground_knot=None,
                at=self._now,
            )
        if request.hit_responses or request.decision_fits or request.decision_relevance_tag is not None:
            answered: Dict[str, Any] = {
                "numbers": sorted(request.hit_responses),
                "responses": {
                    str(number): word
                    for number, word in sorted(request.hit_responses.items())
                },
            }
            if request.decision_fits:
                # 리뷰어의 상류 concept 적합 답 — 관계 답과 다른 칸이다.
                answered["decision_fit"] = {
                    str(number): word for number, word in sorted(request.decision_fits.items())
                }
            if request.decision_relevance_tag is not None:
                # 열린 reflection 의 결정 관련도 — 할 일의 차례가 읽는다.
                answered[DECISION_RELEVANCE_KEY] = {
                    "tag": request.decision_relevance_tag,
                    "decision_no": request.relevance_decision_no,
                }
            ctx.reservations().append(item_no, "answered", self._now, answered)
        ctx.reservations().append(
            item_no,
            "committed",
            self._now,
            {"item_no": item_no, EXPLICIT_CITATIONS_KEY: list(citations)},
        )
        # 색인 조각 수는 응답에 싣지 않는다 — 한 node에 여러 점이라는 신호는 본문 상한이
        # 진다.
        self._corpus.admit(item_no, request.gist, request.body)
        return RegisterOutcome(
            item_no=item_no,
            stage_tag=request.stage_tag,
            citations_laid=citations,
            complements_laid=complements,
            related_laid=related,
            revision_ordinal=laid.ordinal,
            followed_up_laid=followed_up,
        )

    def _claim_refusals(self, ctx: BodyContext) -> Tuple[Refusal, ...]:
        """확정과 함께 온 덮임 신고의 판정 — node를 눕히기 **전에** 한다.

        눕힌 뒤 거절하면 검색 색인에 들인 본문이 트랜잭션과 함께 되돌아가지 않는다. 그래서
        주체의 stage·부모는 이 확정의 값(갈아끼운 초안)으로 판정한다.
        """
        request = self._request
        if request.covers_parent_tag is None and not request.remaining_sibling_nos:
            return ()
        return WorkLedgerValidation(
            ctx.process_definition(), ctx.projection()
        ).validate_coverage_claim_at(
            request.reservation_no,
            request.stage_tag,
            request.derivation_ref,
            request.covers_parent_tag,
            request.remaining_sibling_nos,
        )

    def _takeover_refusals(self, ctx: BodyContext) -> Tuple[Refusal, ...]:
        """확정과 함께 온 이어받기의 판정 — node를 눕히기 **전에** 한다."""
        request = self._request
        if not request.taken_over_nos:
            return ()
        conditions = DispositionConditions(ctx)
        found: List[Refusal] = []
        for target in dict.fromkeys(request.taken_over_nos):
            # generation은 후계 여럿이 이어받는다 — 견주는 것은 같은 후계의 것뿐.
            existing = standing_disposition(ctx, target, request.reservation_no)
            if existing is not None:
                found.append(
                    fix_argument(
                        "taken_over_disposed_otherwise",
                        TAKEN_OVER_ARGUMENT,
                        reason_tag=REASON_DISPOSED_OTHERWISE,
                        node_no=target,
                        expected="a node not yet closed as legacy or taken over",
                        actual={
                            "disposition_tag": existing.disposition_tag,
                            "successor_no": existing.successor_no,
                        },
                    )
                )
                continue
            found.extend(
                conditions.takeover_refusals(
                    request.reservation_no,
                    request.stage_tag,
                    request.derivation_ref,
                    target,
                    target in request.citation_targets(),
                    TAKEN_OVER_ARGUMENT,
                )
            )
        return tuple(found)

    def _take_over_old_work(
        self, ctx: BodyContext, outcome: RegisterOutcome
    ) -> RegisterOutcome:
        """이어받기 처분을 같은 트랜잭션에 눕히고 옛 node들의 사슬을 되세운다."""
        targets = tuple(dict.fromkeys(self._request.taken_over_nos))
        if not targets:
            return outcome
        ledgers = ctx.work_ledgers()
        for target in targets:
            ledgers.append_disposition(
                target, WORK_DISPOSITION_TAKEOVER, None, outcome.item_no, self._now
            )
            logger.info(
                "commit — node %d takes over node %d", outcome.item_no, target
            )
        ctx.tree_state().refresh_chains(targets)
        return replace(outcome, taken_over_laid=targets)

    def _recent_own_refusals(self, ctx: BodyContext) -> Tuple[Refusal, ...]:
        """방금 쓴 제 node를 물리는 길의 판정 — node를 눕히기 **전에** 한다.

        X의 세션과 시각은 첫 판이 답한다 — 그 node를 처음 확정한 호출과 그 시각이다.
        """
        request = self._request
        target = request.supersedes_own_recent_no
        if target is None:
            return ()
        if self._session_of is None:
            raise ValueError(
                "supersedes_own_recent_no reached RegisterOp without session_of — "
                "the commit door must pass how a caller key names its session"
            )
        projection = ctx.projection()
        first = ctx.items().revision_at(target, 1)
        is_current = (
            first is not None
            and projection.current_of(target) is not None
            and not projection.is_withdrawn(target)
        )
        candidate = (
            SupersededCandidate(
                node_no=target,
                is_current=True,
                stage_tag=projection.stage_tag_of(target),
                child_count=len(ctx.edges().children_current(target)),
                first_caller_key=first.caller_key,
                first_captured_at=first.captured_at,
            )
            if is_current and first is not None
            else SupersededCandidate(node_no=target, is_current=False)
        )
        return recent_own_supersession_refusals(
            candidate,
            SupersedingCommit(
                node_no=request.reservation_no,
                parent_no=request.derivation_ref,
                stage_tag=request.stage_tag,
                caller_key=self._caller_key,
                cited_nos=request.citation_targets(),
                now=self._now,
            ),
            self._session_of,
        )

    def _supersede_recent_own(
        self, ctx: BodyContext, outcome: RegisterOutcome
    ) -> RegisterOutcome:
        """판정을 지난 X를 같은 트랜잭션에서 물린다 — 근거는 새 node 자신이다.

        X는 자식이 없으므로 이행할 것이 없다. 사슬은 대체의 문과 같이 두 끝을 되세운다 —
        새 node의 사슬은 눕힐 때 이미 섰지만 대체 간선이 그 뒤에 눕기 때문이다.
        """
        target = self._request.supersedes_own_recent_no
        if target is None:
            return outcome
        ctx.edges().add_parallel(
            from_no=outcome.item_no,
            to_no=target,
            attr=PARALLEL_SUPERSEDES,
            ground_knot=outcome.item_no,
            at=self._now,
        )
        self._corpus.retract(target)
        ctx.tree_state().refresh_chains([target, outcome.item_no])
        logger.info(
            "commit — node %d supersedes node %d (why=recent_own_supersession)",
            outcome.item_no,
            target,
        )
        return replace(outcome, superseded_no=target)

    def _declared_replacement_refusals(self, ctx: BodyContext) -> Tuple[Refusal, ...]:
        """초안이 밝힌 대체의 판정 — node를 눕히기 **전에** 한다.

        선언은 예약 장부가 답한다. 예약이 열려 있지 않으면 그 병은 등록 검증이 이미
        말했으므로 여기서 보지 않는다. 근거 자격은 대체 문의 규칙을 그대로 부르고, 그
        거절은 인자 이름만 replacement_reason_no로 바꿔 낸다.
        """
        request = self._request
        ledger = ctx.reservations()
        if ledger.state(request.reservation_no) != STATE_OPEN:
            return ()
        declared_no = ledger.declared_replacement(request.reservation_no)
        checks = WriteChecks(
            ctx.process_definition(), ctx.projection(), ctx.items(), ctx.edges()
        )
        declared = None if declared_no is None else checks.replaced_facts(declared_no)
        found = list(
            declared_replacement_refusals(
                declared,
                ReplacingCommit(
                    parent_no=request.derivation_ref,
                    stage_tag=request.stage_tag,
                    supersedes_own_recent_no=request.supersedes_own_recent_no,
                    replacement_reason_no=request.replacement_reason_no,
                ),
            )
        )
        reason_no = request.replacement_reason_no
        if (
            declared is not None
            and declared.is_current
            and reason_no is not None
            and request.supersedes_own_recent_no is None
        ):
            found.extend(
                as_replacement_reason_refusal(one)
                for one in ctx.validator().validate_replacement_reason(
                    declared.node_no, request.reservation_no, reason_no
                )
            )
        return tuple(found)

    def _adoption_refusals(self, ctx: BodyContext) -> Tuple[Refusal, ...]:
        """초안이 데려갈 자식의 확정 판정 — node를 눕히기 **전에** 한다.

        데려가기는 예약 장부가 답한다. 예약이 열려 있지 않으면 그 병은 등록 검증이 이미 말했으므로
        여기서 보지 않는다. 판정은 잎 :mod:`~lncontext.body.draft_adoption` 이 한다.
        """
        request = self._request
        ledger = ctx.reservations()
        if ledger.state(request.reservation_no) != STATE_OPEN:
            return ()
        recorded = ledger.declared_adoption(request.reservation_no)
        if not recorded:
            return ()
        draft_parent = ledger.opened_parent(request.reservation_no)
        if draft_parent is None:
            raise RuntimeError(
                f"draft {request.reservation_no} records adopted children but no opening parent"
            )
        checks = WriteChecks(
            ctx.process_definition(), ctx.projection(), ctx.items(), ctx.edges()
        )
        return adoption_refusals_at_commit(
            recorded,
            checks.adopted_facts(sorted(recorded)),
            draft_parent_no=draft_parent,
            commit_parent_no=request.derivation_ref,
            commit_stage_tag=request.stage_tag,
            concept_tags=checks.concept_stage_tags(),
            supersedes_own_recent_no=request.supersedes_own_recent_no,
        )

    def _adopt_children(
        self, ctx: BodyContext, outcome: RegisterOutcome
    ) -> RegisterOutcome:
        """판정을 지난 데려가기를 같은 트랜잭션에서 쓴다.

        자식마다 번호 차례로 재배치 이행 사건 하나를 남기고(생성 부모·판·색인은 그대로), 옛 부모와
        새 node의 사슬을 되세운다. 옮겨 온 닫힌 가지는 새 node보다 번호가 작아 새 node를 닫지
        못하므로 새 concept은 열린 채 선다(설계의 접기). 사유 글은 카탈로그 토큰이다.
        """
        recorded = ctx.reservations().declared_adoption(self._request.reservation_no)
        if not recorded:
            return outcome
        parent_no = self._request.derivation_ref
        reason = RELOCATION_REASON_ADOPTED.format(node_no=outcome.item_no, parent_no=parent_no)
        moved: List[int] = []
        subtree = 0
        for child in sorted(recorded):
            subtree += len(ctx.projection().descendants(child))
            ctx.edges().relocate(child, outcome.item_no, reason, self._now)
            moved.append(child)
        ctx.tree_state().refresh_chains([parent_no, outcome.item_no])
        logger.info(
            "commit — concept %d adopted %s from %d with %d descendants (why=adoption)",
            outcome.item_no,
            moved,
            parent_no,
            subtree,
        )
        return replace(outcome, adopted_child_nos=tuple(moved))

    def _retire_declared_on_reason(
        self, ctx: BodyContext, outcome: RegisterOutcome
    ) -> RegisterOutcome:
        """밝힌 대체를 근거 reflection으로 같은 트랜잭션에서 물린다.

        가벼운 길(supersedes_own_recent_no)은 :meth:`_supersede_recent_own` 이 이미 졌다.
        판정을 지났으므로 선언은 현행이고, 새 node는 막 서서 자식이 없다.
        """
        reason_no = self._request.replacement_reason_no
        if reason_no is None:
            return outcome
        target = ctx.reservations().declared_replacement(self._request.reservation_no)
        if target is None:
            raise RuntimeError(
                f"draft {self._request.reservation_no} carries replacement_reason_no "
                "without a declared replacement — validation was bypassed"
            )
        written = write_supersession(
            ctx, self._corpus, target, outcome.item_no, reason_no, self._now
        )
        logger.info(
            "commit — node %d supersedes declared node %d on reason %d, "
            "%d children migrated, kept %s (why=declared_replacement)",
            outcome.item_no,
            target,
            reason_no,
            written.migrated_children,
            written.kept_child_no,
        )
        return replace(
            outcome,
            superseded_no=target,
            migrated_children=written.migrated_children,
            kept_child_no=written.kept_child_no,
        )

    def _claim(self, ctx: BodyContext, outcome: RegisterOutcome) -> RegisterOutcome:
        """덮임 신고를 같은 트랜잭션에 눕히고, 완료 신고면 다음 대상 행을 싣는다."""
        request = self._request
        if request.covers_parent_tag is None:
            return outcome
        ctx.work_ledgers().append_coverage_claim(
            request.derivation_ref,
            outcome.item_no,
            request.covers_parent_tag,
            request.remaining_sibling_nos,
            self._now,
        )
        logger.info(
            "commit — node %d covers its parent %d (%s · remaining %s)",
            outcome.item_no,
            request.derivation_ref,
            request.covers_parent_tag,
            request.remaining_sibling_nos,
        )
        rows = None
        if is_completion_stage(ctx, outcome.stage_tag):
            rows = next_work_rows(
                ctx, read_work_state(ctx), request.derivation_ref, owed_stage_tags=request.todo_stage_tags
            )
        return replace(outcome, covered_no=request.derivation_ref, next_work_rows=rows)

    def _take_over(self, ctx: BodyContext, item_no: int) -> Tuple[int, ...]:
        """결론을 이어받는 reflection마다 방금 누운 인용에 역할 사건을 단다.

        인용은 바로 위 :meth:`_cite` 가 대상의 현행 판으로 새겼으므로 판이 언제나
        맞는다 — 맞는 인용이 없으면 검증을 우회한 것이라 raise 한다.
        """
        laid: List[int] = []
        roles = ctx.citation_roles()
        for reflection_no in self._request.followed_up_reflections:
            if reflection_no in laid:
                continue
            head = ctx.items().head(reflection_no)
            link = (
                None
                if head is None
                else citation_to_mark(
                    roles.citations_between(item_no, reflection_no),
                    head.ordinal,
                )
            )
            if link is None:
                raise RuntimeError(
                    f"node {item_no} has no citation of reflection "
                    f"{reflection_no} at its current revision — validation "
                    "was bypassed"
                )
            roles.append(link.seq, FOLLOWUP_ROLE, self._now)
            laid.append(reflection_no)
            logger.debug(
                "commit — node %d takes over the conclusion of reflection "
                "%d (citation seq %d)",
                item_no,
                reflection_no,
                link.seq,
            )
        return tuple(laid)

    def _cite(self, ctx: BodyContext, item_no: int) -> Tuple[int, ...]:
        """명시 인용(``cited_nos``)만 — 중복 접고 **그때-판 스탬프**를 찍는다.

        대면의 related 답은 여기 들지 않는다 — :meth:`_relate` 가 제 표에 눕힌다.

        스탬프는 대상의 **현행 판 서수**다 — 판은 노드가 아니므로 대상이
        개정돼도 그래프 위상이 바뀌지 않는다. 대상이 삭제된 번호면 그 삭제 판이
        곧 그때-판이다.
        """
        request = self._request
        laid: List[int] = []
        # probe·reason 답도 같은 근거 인용이다 — 명시가 먼저, 중복은 한 행.
        for target in request.citation_targets():
            if target in laid:
                continue
            ctx.edges().add_citation(
                from_no=item_no,
                to_no=target,
                target_ordinal=self._head_ordinal(ctx, target),
                at=self._now,
            )
            laid.append(target)
        # probe·reason 답은 그 인용 행에 역할을 단다 — 같은 근거 인용이 어느 답으로 누웠는지 남는다.
        roles = ctx.citation_roles()
        for target, role in request.citation_roles():
            for link in roles.citations_between(item_no, target):
                roles.append(link.seq, role, self._now)
        return tuple(laid)

    def _relate(self, ctx: BodyContext, item_no: int) -> Tuple[int, ...]:
        """대면의 related 답 — related 연결로 눕히고 **그때-판 스탬프**를 찍는다.

        같은 대상을 ``cited_nos`` 에도 넣었으면 근거 인용과 related 연결이 한 행씩 선다 —
        두 사실이 다르기 때문이다(근거로 삼았다 ⊥ 의미가 닿는다고 판정했다).
        """
        laid: List[int] = []
        for target in self._request.responded(RELATED):
            if target in laid:
                continue
            ctx.edges().add_related(
                from_no=item_no,
                to_no=target,
                target_ordinal=self._head_ordinal(ctx, target),
                at=self._now,
            )
            laid.append(target)
        return tuple(laid)

    @staticmethod
    def _head_ordinal(ctx: BodyContext, target: int) -> int:
        head = ctx.items().head(target)
        if head is None:  # 검증이 이미 막았다 — 여기 오면 구조 위배.
            raise RuntimeError(
                f"citation target {target} does not exist - validation "
                "was bypassed"
            )
        return head.ordinal
