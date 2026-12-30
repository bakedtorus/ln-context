"""SplitOp — 과다하거나 섞인 node X를 node 둘로 가르는 문.

**왜 이 문이 있는가**: 같은 stage 자식이 상한에 찼는데 그것들이 X를 덮지 못해 더 써야
하는 node, 그리고 버릴 항목과 남길 항목이 섞인 node는 X′를 옆에 세우는 것으로는 못 고친다
— X의 문면이 그대로 남아 과다·혼합이 그대로다. 그래서 X의 문면을 두 part로 **글자 단위로**
가르고(:mod:`~lncontext.body.chunk_partition`), 각 part를 추가설명과 함께 새 node로 세우며,
X의 자식을 전수 두 node에 배정한다. 첫 part(N1)가 X의 후계(대체 효과)이고 둘째(N2)는 X의
부모 아래 새 형제다.

성립 조건은 :mod:`~lncontext.body.split_validation` 이 든다. 여기서 붙드는 것은 성공의
저장이고 그것은 **한 트랜잭션**이다:

- N1·N2를 X와 같은 stage로 X의 부모 P 아래 세운다(판 하나씩 · 본문 = 추가설명, 줄바꿈,
  청크를 이은 글). 두 새 node는 **대면을 지나지 않는다** — 글이 X의 것이기 때문이다.
- 간선 셋: N1→X 대체(ground_knot N1 — 분할의 근거는 완전 동치 검사이고 그 결과가 N1
  자신이다), N2→N1 보완, N1·N2→X 인용.
- 자식은 part대로 간다: N1 몫은 supersession 이행 사건으로, N2 몫은 cause 재배치와 사유
  «split of node X»의 재배치 사건으로 옮긴다. 생성 부모는 불변이다.
- X의 색인 철거 — 이행과 같은 트랜잭션이다(대체와 같은 이유).
- X·N1·N2의 사슬 되세우기.

모듈 경계: 이 op은 검증 모듈과 잎·저장소 seam만 부른다. 상한 거절의 안내 문면은 카탈로그
(:mod:`~lncontext.interface_text`)와 :mod:`~lncontext.body.child_cap` 의 몫이다.
"""

from __future__ import annotations

import logging
from typing import Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.corpus_seam import CorpusIndexer
from lncontext.body.item_store import ItemStore
from lncontext.body.request_form import FormRequest
from lncontext.body.split_outcome import SplitOutcome
from lncontext.body.split_part import SplitPart
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    PARALLEL_COMPLEMENTS,
    PARALLEL_SUPERSEDES,
    TOOL_SPLIT_NODE_BY_CHUNKS,
)
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

SURFACE = TOOL_SPLIT_NODE_BY_CHUNKS

# N2 몫 자식의 재배치 사유 — 재배치 사건은 사유가 필수이고, 이 이동을 부른
# 것은 행위자의 선언이 아니라 분할 자체다.
SPLIT_RELOCATION_REASON = "split of node {target_no}"


class SplitOp:
    """검증 전수 → node 둘 + 간선 셋 + 자식 배치 + 색인 철거, 한 트랜잭션."""

    def __init__(
        self,
        target_no: int,
        target_current_body: str,
        successor: SplitPart,
        sibling: SplitPart,
        corpus: CorpusIndexer,
        now: float,
        actor: Optional[str] = None,
        *,
        receipt: FormRequest | None = None,
        caller_key: Optional[str] = None,
    ) -> None:
        """*target_current_body* 는 읽은 그대로의 현행이다(CAS) — 분할의 원문이기도 하다."""
        self._target_no = target_no
        self._target_current_body = target_current_body
        self._successor = successor
        self._sibling = sibling
        self._corpus = corpus
        self._now = now
        self._actor = actor
        self._receipt = receipt
        self._caller_key = caller_key

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> SplitOutcome:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, SURFACE)
        try:
            faults = body_ctx.validator().validate_split(
                self._target_no,
                self._target_current_body,
                self._successor,
                self._sibling,
            )
            if faults:
                raise WriteRejection(SURFACE, faults)
            outcome = self._write(body_ctx)
            form.commit(
                node_nos=(self._target_no, outcome.successor_no, outcome.sibling_no)
            )
            logger.info(
                "split — node %d divided into successor %d and sibling %d "
                "(%d children migrated · %d relocated)",
                outcome.target_no,
                outcome.successor_no,
                outcome.sibling_no,
                outcome.migrated_children,
                outcome.relocated_children,
                extra={"actor": self._actor},
            )
            return outcome
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise

    # ------------------------------------------------------------------ 쓰기

    def _write(self, body_ctx: BodyContext) -> SplitOutcome:
        edges = body_ctx.edges()
        target_head = body_ctx.items().head(self._target_no)
        parent_no = body_ctx.projection().current_parent_of(self._target_no)
        stage_tag = body_ctx.projection().stage_tag_of(self._target_no)
        if target_head is None or parent_no is None or stage_tag is None:
            raise RuntimeError(
                f"split target {self._target_no} lost its revision, parent or stage "
                "between validation and write"
            )
        # 번호는 하나씩 발급한다 — 발급기는 저장된 최대를 읽으므로 N1의 판이 눕기 전에
        # N2를 발급하면 같은 번호가 난다.
        successor_no, successor_ordinal = self._lay(body_ctx, self._successor, parent_no, stage_tag)
        sibling_no, sibling_ordinal = self._lay(body_ctx, self._sibling, parent_no, stage_tag)
        for new_no in (successor_no, sibling_no):
            edges.add_citation(new_no, self._target_no, target_head.ordinal, self._now)
        edges.add_parallel(
            from_no=sibling_no,
            to_no=successor_no,
            attr=PARALLEL_COMPLEMENTS,
            ground_knot=None,
            at=self._now,
        )
        edges.add_parallel(
            from_no=successor_no,
            to_no=self._target_no,
            attr=PARALLEL_SUPERSEDES,
            ground_knot=successor_no,
            at=self._now,
        )
        migrated = 0
        if self._successor.child_nos:
            migrated = edges.migrate_children(
                old_parent=self._target_no,
                new_parent=successor_no,
                ground_from=successor_no,
                ground_to=self._target_no,
                at=self._now,
                except_nos=self._sibling.child_nos,
            )
        reason = SPLIT_RELOCATION_REASON.format(target_no=self._target_no)
        for child in self._sibling.child_nos:
            edges.relocate(child, sibling_no, reason, self._now)
        self._corpus.retract(self._target_no)
        # 새 node 둘의 행을 먼저 세운다 — X의 사슬을 먼저 되세우면 P의 자식 N1·N2에
        # 행이 없어 표가 그것을 구조 위배로 읽는다(등록 op도 새 node부터 되세운다).
        body_ctx.tree_state().refresh_chains(
            [successor_no, sibling_no, self._target_no]
        )
        return SplitOutcome(
            target_no=self._target_no,
            successor_no=successor_no,
            sibling_no=sibling_no,
            stage_tag=stage_tag,
            successor_ordinal=successor_ordinal,
            sibling_ordinal=sibling_ordinal,
            migrated_children=migrated,
            relocated_children=len(self._sibling.child_nos),
        )

    def _lay(
        self, body_ctx: BodyContext, part: SplitPart, parent_no: int, stage_tag: str
    ) -> Tuple[int, int]:
        """part 하나를 node로 — 판 하나, 파생 간선 하나, 색인 편입. (번호, 그 판의 서수)를 돌려준다."""
        item_no = body_ctx.issue_item_number()
        body = part.body_text()
        laid = body_ctx.items().append_revision(
            birth=body_ctx.birth_issuer().issue(),
            item_no=item_no,
            verb="add",
            gist=part.summary_text,
            body=body,
            body_digest=ItemStore.digest_of(body),
            captured_at=self._now,
            actor=self._actor,
            stage_tag=stage_tag,
            caller_key=self._caller_key,
        )
        body_ctx.edges().add_derivation(child=item_no, parent=parent_no)
        self._corpus.admit(item_no, part.summary_text, body)
        logger.debug(
            "split laid node %d under %d on stage %r (%d chunks · %d children assigned)",
            item_no,
            parent_no,
            stage_tag,
            len(part.chunk_texts),
            len(part.child_nos),
        )
        return item_no, laid.ordinal


__all__ = ["SPLIT_RELOCATION_REASON", "SURFACE", "SplitOp"]
