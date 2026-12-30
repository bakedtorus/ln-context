"""SupersedeWithExistingOp — 이미 선 항목을 후계로 물리는 **유일한 대체 문**.

**왜 이 문이 하나인가**: 대체는 오래 두 길이었다 — 등록
문에 실려 오는 «대체 인자»(후계가 지금 쓰는 새 글 · 자식 자동 이행)와 이 문(후계가
이미 선 잎 · 이행 0). 같은 관계를 눕히는 두 문이 성립 조건을 달리 지고 있었고, 그
탓에 부르는 쪽은 «어느 문으로 왔는가»에 따라 다른 규칙을 만났다. 정정본이 이미
있으면 그 글을 한 번 더 새 항목으로 써야 했던 것도(코퍼스가 자기 자신과 중복되는
자리) 같은 갈림의 대가였다. 지금은 이 문 하나가 진다: **후계는 언제나 이미 선
항목**이고, 후계로 세울 글이 아직 없으면 **먼저 잎으로 등록한 뒤** 이 문을 부른다.

성립 조건과 그 근거는 :mod:`~lncontext.body.supersession_validation` 이 든다.
여기서 붙드는 것은 성공의 저장이고, 그것은 **한 트랜잭션**이다:

- 병립(대체) 간선 — 후계 → 대상 · 근거 매듭 동반(저장 형태의 CHECK가
  근거 결손을 이중으로 막는다).
- **대상의 현행 자식 전부를 후계 아래로 이행** — 자식마다 이행 사건 하나(사유
  «대체이행» · 근거 = 이 대체 간선의 두 끝점)이고 **생성 부모는 불변**이다. 자식이
  0이면 이행 사건을 지어내지 않는다 — 안 한 일과 0건 한 일은 다른 사실이다.
- **대상의 색인 철거** — 이행과 **같은 트랜잭션**이다: 비동기면 «후계와
  구 노드가 함께 검색되는 창»이 생기고 그 창의 대면이 물러난 것을 정본으로
  제시한다. 구 노드는 삭제되지 않고 현행에 공존하며, 사라지는 것은 검색 표면의
  자리뿐이다(도달은 병립 간선·핀포인트·연결관계도).
- **파생 상태 표** — 영향 노드가 **둘**이다: 대상은
  물러났고 후계는 자식을 받았으므로 두 사슬 다 루트까지 되세운다. 한쪽만 되세우면
  자식을 받은 쪽의 «열린 잎인가·자식 매듭 몇»이 조용히 낡는다.
- **판 0** — 두 항목의 내용이 하나도 안 바뀌었다. 바뀐 것은 둘 사이의 관계이고,
  관계는 간선의 것이다(재배치가 판을 안 세우는 것과 같은 결).

★**후계 재사용을 막는 조항을 두지 않는다.** 같은 후계·같은 매듭으로 여럿을 차례로
물리는 것이 **다대일 대체**이고, 그것은 정상 사용이다 — 흩어져 있던 여러 자리를 한
정본이 대신하게 됐다는 사실 그대로다. (두 번째 대체부터는 후계가 첫 대상의 자식을
받아 서 있을 수 있어 «후계에 자식 없음» 조건에 걸린다 — 잎만 물려 온 다대일이
막힘없이 도는 자리이고, 가지를 데려온 뒤라면 그 사실이 loud로 말해진다.) 막는 것은
반대 방향뿐이다: 한 대상에 후계 둘(검증의 «이미 물러났다»).
"""

from __future__ import annotations

import logging
from typing import Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.corpus_seam import CorpusIndexer
from lncontext.body.request_form import FormRequest
from lncontext.body.supersede_outcome import SupersedeOutcome
from lncontext.body.supersession_write import write_supersession
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

SURFACE = TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF

# 승격의 재배치 사유는 쓰기 한 벌과 함께 :mod:`~lncontext.body.supersession_write` 에 산다.
__all__ = ["SURFACE", "SupersedeWithExistingOp"]


class SupersedeWithExistingOp:
    """검증 전수 → 대체 간선 + 자식 이행 + 색인 철거, 한 트랜잭션."""

    def __init__(
        self,
        target_no: int,
        successor_no: int,
        target_current_body: str,
        successor_current_body: str,
        knot_no: int,
        corpus: CorpusIndexer,
        now: float,
        actor: Optional[str] = None,
        *, receipt: FormRequest | None = None,
    ) -> None:
        """두 본문 다 **읽은 그대로의 현행**이다(계약 «공통 성질»).

        읽기 강제가 양 끝에 서는 것이 이 문의 특징이다 — 눕는 관계의 두 끝이
        모두 이미 선 글이라, 어느 쪽도 «안 읽고» 물릴 수 없다.

        *actor* 는 판에 실리지 않는다 — 이 문은 판을 세우지 않기 때문이다.
        로그의 자리로만 산다(부모만 옮기는 재배치와 같은 처지).

        *knot_no* 는 선언상 필수라 결손이 여기 오지 않는다 — 그
        판정은 형식층이 지고, 이 층이 묻는 것은 자격뿐이다.
        """
        self._target_no = target_no
        self._successor_no = successor_no
        self._target_current_body = target_current_body
        self._successor_current_body = successor_current_body
        self._knot_no = knot_no
        self._corpus = corpus
        self._now = now
        self._receipt = receipt
        self._actor = actor

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> SupersedeOutcome:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, SURFACE)
        try:
            faults = body_ctx.validator().validate_existing_supersession(
                self._target_no,
                self._successor_no,
                self._target_current_body,
                self._successor_current_body,
                self._knot_no,
            )
            if faults:
                raise WriteRejection(SURFACE, faults)
            # 쓰기 한 벌은 확정의 밝힌 대체와 나눠 쓴다.
            written = write_supersession(
                body_ctx,
                self._corpus,
                self._target_no,
                self._successor_no,
                self._knot_no,
                self._now,
            )
            form.commit(node_nos=(self._target_no, self._successor_no,))
            outcome = SupersedeOutcome(
                target_no=self._target_no,
                successor_no=self._successor_no,
                ground_knot_no=self._knot_no,
                migrated_children=written.migrated_children,
                kept_child_no=written.kept_child_no,
            )
            logger.debug(
                "supersession — node %d retired by node %d on reason %d, "
                "%d children migrated",
                outcome.target_no,
                outcome.successor_no,
                outcome.ground_knot_no,
                outcome.migrated_children,
                extra={"actor": self._actor},
            )
            return outcome
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise
