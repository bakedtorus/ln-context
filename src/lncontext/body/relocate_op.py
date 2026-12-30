"""RelocateOp — 아직 결론 나지 않은 가지의 이사.

**왜 이 문이 있는가**: 상위 구조가 바뀌면(층 어휘의 확장, 세대의 신설) 이미 누운
가지가 제자리를 잃는다. 그때까지 있던 길은 둘뿐이었다 — 대체(근거 매듭 필수)와
삭제(잠긴 문). 둘 다 «아직 아무 결론도 안 난 가지를 옮기고 싶다»에는 과했다.
그래서 **잘못 매단 것은 지우는 게 아니라 옮긴다**(계약 §2.3의 «등록하지 말았어야
할 자식» 미결이 상당 부분 이 문으로 흡수된다 — 남는 것은 «아예 없었어야 할 것»
뿐이다).

**성립 근거**: 역행 금지는 «열린 항목을 기준으로 그 사슬의 **상위 단계를 수정**
하는 것»의 금지이지(컨셉), 열린 항목 자체의 이동이 아니다. 그리고 「수정은 매듭
필수」는 *내용*의 수정이다. 남는 조건 하나 — **닫힌 것은 역사가 되어 못 옮기고
열린 것은 아직 진행 중이라 옮길 수 있다**(2026-08-13 결정).

검증 넷은 WriteValidator가 진다 — CAS · 서브트리 매듭 0 · 전이 표 정합 ·
비순환(자기 아님·후손 아님·제자리 아님).

성공의 저장은 **간선 하나**다:

- 현재 부모 갱신 + 이행 사건 하나(``cause=재배치`` · 근거 두 칸 NULL · **사유**).
- **판을 만들지 않는다** — 내용이 안 바뀌므로 판을 세우면 «본문이 같은 판»이
  이력에 쌓여 판 열이 구조 변경을 내용 변경처럼 말하게 된다. 구조 변경은 이행
  사건 열이 나르고, 이력열람 1단계가 둘을 시각 축으로 병합해 답한다.
- **색인은 건드리지 않는다** — 검색 대상은 내용이고 내용이 안 변했다.
- **파생 상태 표는 옛 부모와 새 부모만** 되세운다 — 옮긴 항목
  자신의 서브트리는 안 바뀌어 그 행이 그대로다.

★**바꾸는 것은 «부모»가 아니라 «자리 = (부모, 층 태그)»다**.
작업 중 «아직 어디에 속하는지 모르는 것»은 컨셉으로 세워 두는데(컨셉 = 아무것에도
대하지 않는 추상 논의), 나중에 제자리가 밝혀지면 — 「이건 컨셉인 줄 알았는데 항목
N에 대한 **구조설계**였다」 — 부모만 옮겨서는 전이 표가 *옛 태그*로 돌아 R20에
막힌다. 태그를 바꿀 다른 문도 없다(수정 동사는 매듭 필수에 용도 미결로 잠김).
그래서 이 문이 태그까지 진다. 조건 셋(사용자):

1. 태그 변경은 **자식이 없는 경우에 한해서만**(자식이 있으면 그들과의 전이 정합이
   깨진다 — 판정은 WriteValidator).
2. **사유가 필수**이고 **자유 산문**이다. 집계가 필요한 「어떤 오분류가 흔한가」는
   옛→새 태그 쌍이 이미 말하므로, 남는 「왜 그렇게 봤었나」를 닫힌 어휘로 가두면
   정보만 준다.
3. ★**사유는 두 갈래 모두 필수다**. 처음에는 태그를 바꿀 때만 물었는데,
   부모만 옮기는 이사에도 «왜 여기가 아니라 저기인가»라는 답이 있고 그것이 없으면
   이력이 «누가 언제 옮겼다»까지만 말한다. 태그를 바꾸면 그 사유가 재분류 판의
   ``note`` 에 함께 실리고, 부모만 옮기면 실릴 판이 없으므로 **이행 사건 열의
   ``reason`` 칸**이 그것을 나른다 — 그래서 사유는 언제나 사건에 남고, 판은 태그가
   바뀔 때만 한 줄 더 선다.

★**그때만 판이 하나 선다 — 정직한 예외다.** 층 태그는 간선이 아니라 **판에** 살아서
판을 세우지 않고는 바꿀 수 없다. 부모만 옮길 땐 정말 아무 속성도 안 바뀌지만
태그가 바뀌면 **항목 자신이 달라진 것**이라, 위의 «판을 만들지 않는다»가 여기서만
깨지는 것이 옳다. 그 판은 ``verb="retag"`` · 요지·본문·digest는 현행 승계 ·
``stage_tag`` 는 새 태그 · **사유가 이 판에 실린다**(``note``).

★**색인은 그때도 안 건드린다** — 내용이 안 바뀌었으므로. 태그는 스코프 필터의
재료이지 색인 본문이 아니고, 스코프가 읽는 태그는 저장된 사본이 아니라 판 열의
계산이다(:meth:`~lncontext.body.projection.Projection.stage_tag_of`) — 그래서
재분류 판이 눕는 순간 스코프도 함께 새 태그를 본다(사본이 없으니 낡을 것도 없다).

★한 번의 태그 변경 재배치가 이력 1단계에 **두 줄**로 선다(이행 사건 + 재분류 판).
둘이 시각 축에서 나란히 «어쩌다 여기 매달렸고 왜 성격이 바뀌었나»를 함께 답한다.

★**안 바뀌는 것은 안 쓴다**. 부모가 같으면 이행 사건을 안 눕히고,
태그가 같으면 재분류 판을 안 세운다 — 둘 다 같으면 아무것도 안 쓰고 성공한다.
앞 판은 그 자리를 거절로 답했는데, 그러면 «부모는 같고 태그만 바꾸는 이사»가
아예 불가능했다(제자리 검사가 태그를 안 보고 먼저 막았다). 성공으로 답하면서도
빈 사건이 이력에 거짓을 남기지 않는 길은 **거절이 아니라 무기록**이고, 무엇이
실제로 눕었는지는 응답의 두 플래그가 말한다.
"""

from __future__ import annotations

import logging
from typing import Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.relocate_outcome import RelocateOutcome
from lncontext.body.request_form import FormRequest
from lncontext.body.schema import VERB_RETAG
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import TOOL_MOVE_SUBTREE_IF_NONE_RESOLVED
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

# 이동의 기본 문 이름 — 부르는 문이 둘이라 **어느 문이었나는 인자로 온다**.
# 거절이 «어느 문에서 났나»를 그 값 하나로만 말하므로, 한 이름을 고정하면
# 층까지 옮기는 요청의 거절이 부모만 옮기는 문의 것으로 읽힌다.
DEFAULT_SURFACE = TOOL_MOVE_SUBTREE_IF_NONE_RESOLVED


class RelocateOp:
    """검증 넷 → 현재 부모 갱신 + 이행 사건 하나, 한 트랜잭션."""

    def __init__(
        self,
        item_no: int,
        current_body: str,
        new_parent_ref: int,
        now: float,
        actor: Optional[str] = None,
        new_stage_tag: Optional[str] = None,
        reason: Optional[str] = None,
        surface: str = DEFAULT_SURFACE,
        *, receipt: FormRequest | None = None,
        caller_key: Optional[str] = None,
    ) -> None:
        """*current_body* = 행위자가 **읽은 그대로의 현행 본문**(계약 «공통 성질»).

        재배치도 쓰기이므로 읽기 강제를 함께 진다 — 안 읽고는 요청을 조립할 수
        없고, 부수 효과로 낙관적 잠금이 선다. 내용을 바꾸지 않는 행위인데도 요구
        하는 이유는, «무엇을 옮기는지 모르고 옮기는 일»이 구조에서는 내용을 모르고
        고치는 것만큼 위험하기 때문이다.

        *new_stage_tag* 를 주면 «자리 = (부모, 층 태그)» 갈래다(모듈 도크). 없으면
        현행 태그를 그대로 두고 부모만 옮긴다.

        ★**사유는 두 갈래 모두 필수다** — 이 이사의 «왜»는 어느
        갈래에서도 잃을 수 없다. 부모만 옮기면 이행 사건의 ``reason`` 칸에,
        태그까지 바꾸면 그 위에 재분류 판의 ``note`` 에도 실린다. 여기
        ``ValueError`` 는 표면을 우회한 **배선 사고**의 최후 보루다 — 사용자
        입력의 병이 아니므로 거절이 아니라 raise다(:class:`~lncontext.body.
        history_event.HistoryEvent` · :meth:`~lncontext.body.edge_store.
        EdgeStore.add_parallel` 와 같은 결). 사용자 입력의 결손은 표면이 «무엇이·
        왜·다음 문»을 실은 거절로 먼저 답한다.

        *caller_key* 는 이 이동을 부른 호출의 호출자 key 이고 재분류 판에만 실린다
        — op 은 라이터 스레드에서 돌므로 문이 요청 스레드에서 읽어 넘긴다.
        """
        if reason is None or not reason.strip():
            raise ValueError(
                f"relocation of node {item_no} carries no reason: a reason "
                "is required on both branches (parent only, and parent plus "
                "stage tag). Pass a non-empty reason at the call site."
            )
        self._item_no = item_no
        self._current_body = current_body
        self._new_parent_ref = new_parent_ref
        self._now = now
        self._receipt = receipt
        self._actor = actor
        self._caller_key = caller_key
        self._new_stage_tag = new_stage_tag
        self._reason = reason
        self._surface = surface

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> RelocateOutcome:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, self._surface)
        try:
            faults = body_ctx.validator().validate_relocation(
                self._item_no,
                self._current_body,
                self._new_parent_ref,
                self._new_stage_tag,
            )
            if faults:
                raise WriteRejection(self._surface, faults)
            moved = len(body_ctx.projection().descendants(self._item_no))
            current_parent = self._current_parent(body_ctx)
            current_tag = body_ctx.projection().stage_tag_of(self._item_no)
            moves = current_parent != self._new_parent_ref
            retags = (
                self._new_stage_tag is not None
                and self._new_stage_tag != current_tag
            )
            old_parent = current_parent
            if moves:
                old_parent = body_ctx.edges().relocate(
                    self._item_no,
                    self._new_parent_ref,
                    self._reason,
                    self._now,
                )
            old_tag, ordinal = (
                self._retag(body_ctx) if retags else (None, None)
            )
            # 영향 노드는 옛 부모와 새 부모다 — 옮긴 항목 자신의
            # 서브트리는 안 바뀌어 그 행이 그대로다.
            # ★층이 바뀌면 옮긴 항목 자신도 영향 노드다: 그 항목이
            # 어떤 reflection의 결론을 이어받은 후속이면 층이 인수의 유효성을
            # 정하므로, 표의 영향 노드 확장이 그 reflection을 이 항목에서 찾는다.
            affected = [old_parent, self._new_parent_ref] if moves else []
            if retags:
                affected.append(self._item_no)
            if affected:
                body_ctx.tree_state().refresh_chains(affected)
            form.commit(node_nos=(self._item_no,))
            logger.debug(
                "relocation — node %d: %d -> %d (descendants moved along "
                "%d · stage tag %r -> %r · revision %s · reason %r · index "
                "unchanged)",
                self._item_no,
                old_parent,
                self._new_parent_ref,
                moved,
                old_tag,
                self._new_stage_tag,
                "0" if ordinal is None else f"{ordinal} (retag)",
                self._reason,
                extra={"actor": self._actor},
            )
            return RelocateOutcome(
                item_no=self._item_no,
                old_parent=old_parent,
                new_parent=self._new_parent_ref,
                moved_subtree=moved,
                old_stage_tag=old_tag,
                new_stage_tag=self._new_stage_tag if retags else None,
                retag_ordinal=ordinal,
                moved_flag=moves,
                stage_changed_flag=retags,
            )
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise

    def _current_parent(self, body_ctx: BodyContext) -> int:
        """지금 이 항목이 매달린 부모 — 파생 행이 없으면 구조 위배다."""
        pair = body_ctx.edges().derivation_of(self._item_no)
        if pair is None:  # 검증이 이미 막았다 — 여기 오면 구조 위배.
            raise RuntimeError(
                f"node {self._item_no} to relocate has no derivation row — "
                "validation was bypassed"
            )
        return pair.current_parent

    def _retag(
        self, body_ctx: BodyContext
    ) -> Tuple[Optional[str], Optional[int]]:
        """재분류 판 하나 — **태그가 실제로 달라질 때만** 불린다.

        ★**옛 태그를 판보다 먼저 읽는다**: 판이 누우면
        :meth:`~lncontext.body.projection.Projection.stage_tag_of` 가 곧바로 새
        태그를 답하므로(태그를 실은 마지막 판을 읽는다) 순서가 뒤집히면 «옛 →
        새»가 «새 → 새»가 되어 이력이 아무 말도 안 하게 된다.

        요지·본문·digest는 **현행 승계**다 — 내용은 바뀌지 않았고, 여기서 새로
        지으면 재분류가 조용한 내용 변경이 된다.
        """
        old_tag = body_ctx.projection().stage_tag_of(self._item_no)
        head = body_ctx.items().head(self._item_no)
        if head is None:  # 검증이 이미 막았다 — 여기 오면 구조 위배.
            raise RuntimeError(
                f"node {self._item_no} to relocate does not exist — "
                "validation was bypassed"
            )
        revision = body_ctx.items().append_revision(
            birth=body_ctx.birth_issuer().issue(),
            item_no=self._item_no,
            verb=VERB_RETAG,
            gist=head.gist,
            body=head.body,
            body_digest=head.body_digest,
            captured_at=self._now,
            actor=self._actor,
            stage_tag=self._new_stage_tag,
            note=self._reason,
            caller_key=self._caller_key,
        )
        return old_tag, revision.ordinal
