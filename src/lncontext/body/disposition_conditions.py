"""처분의 조건 — legacy 닫기와 이어받기를 세우기 전의 판정.

처분은 원장 하나(:mod:`~lncontext.body.work_ledger_store`)에 눕지만, 그것이 설 수 있는지는
트리와 세대가 정한다. 이 모듈이 그 판정 한 벌이다. 이어받기가 서는 자리는 둘이다 — 새로
쓰는 node의 ``taken_over_nos`` 와, 이미 누운 인용에 다는 ``mark_citation_as_takeover``.
두 자리가 같은 조건을 지고 같은 사유 태그로 거절한다.

- **세대 소속** — node에서 현재 부모 축을 올라 처음 만나는 generation이다. legacy 세대는
  takeover 처분이 걸린 generation이고, 활성 세대는 그 밖의 generation이다.
- **이어받기**(S가 T를 이어받는다) — S·T 둘 다 현행이다 · S의 번호가 T보다 크다 · S가 T를
  인용한다(세대끼리는 인용이 필요 없다) · S·T가 둘 다 generation이거나 둘 다
  작업 축 node다 · 작업 축이면 S는 활성 세대,
  T는 legacy 세대 안이고 T나 그 아래에 대기가 남았다. T의 처분 유무는 op이 먼저 본다(같은
  처분이면 무변경 성공, 다른 처분이면 거절 — generation은 같은 후계의 것만 견준다).
- **legacy 닫기** — node가 현행이다 · 작업 축 stage이거나 reflection이다 · 그 node나
  그 아래에 대기가 남았다 ·
  legacy 세대 안이다 · 사유 글이 비지 않는다.

★**«대기 남음»은 트리의 열림이 아니다** — 그 node가 속한 세대 하나를
범위로 일을 계산해, 그 node와 그 아래에 어느 층이든(설계·구현·리뷰·재설계) 대기가 있는지
본다. 그래서 트리에서 닫혔어도 덮이지 않은 옛 node는 정리할 수 있고, 대기가 하나도 없는
node는 정리할 일이 없어 ``nothing_waits`` 로 거절한다. 활성 세대의 node는 거절하고, expected가 그 자리의 길(reflection과
  supersede)을 말한다.

★**계산은 요청마다 한다** — 세대의 활성·legacy는 처분 원장에서 계산되는 값이라, 재료를
한 번 읽어(:func:`~lncontext.body.work_material.read_work_material`) 순수 계산
(:mod:`~lncontext.body.work_computation`)으로 답한다.

모듈 경계: 재료 읽기·순수 계산·공용 거절 꼴을 빌려 쓰고, 쓰지 않는다. op와 확정 문이 이
모듈을 부른다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.reflection_closure import closable_stage_tags, work_stage_tags
from lncontext.body.refusal import Refusal
from lncontext.body.work_computation import (
    WorkMaterial,
    active_generation_nos,
    compute_work_state,
    generation_of,
)
from lncontext.body.work_ledger_store import WorkDisposition
from lncontext.body.work_material import read_work_material
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import (
    REASON_CITATION_ABSENT,
    REASON_GENERATION_NOT_ACTIVE,
    REASON_GENERATION_NOT_LEGACY,
    REASON_NODE_NOT_CURRENT,
    REASON_NOT_WORK_STAGE,
    REASON_NOTHING_WAITS,
    REASON_TAKEOVER_KIND_MISMATCH,
    REASON_TAKEOVER_NOT_NEWER,
    STATE_SUPERSEDED,
)

logger = logging.getLogger(__name__)

# 활성 세대의 node를 legacy로 닫으려 할 때 expected가 말하는 길.
# 대기 없는 node를 처분하려 한 거절의 expected — 무엇을 넣으면 되는가.
WAITING_WORK_PATH = "a node with open work at or under it (get_waiting_work lists them)"
ACTIVE_GENERATION_PATH = (
    "a node in a legacy generation; in an active generation close work with a "
    "reflection and supersede_node_by_newer_leaf"
)


class DispositionConditions:
    """처분 조건의 판정 — 전수 수집, 쓰지 않는다."""

    def __init__(self, body: BodyContext) -> None:
        self._body = body
        self._material: Optional[WorkMaterial] = None
        self._active: Tuple[int, ...] = ()

    # ------------------------------------------------------------ legacy 닫기

    def legacy_close_refusals(
        self, node_no: int, reason_text: Optional[str], argument: str = "node_no"
    ) -> Tuple[Refusal, ...]:
        material = self._read()
        node = material.nodes.get(node_no)
        if node is None or node.state == STATE_SUPERSEDED:
            return (fix_argument("node_not_current", argument, reason_tag=REASON_NODE_NOT_CURRENT, node_no=node_no, expected="a current node"),)
        refusals: List[Refusal] = []
        # legacy 닫기는 작업 축에 열린 reflection을 더한 층이 받는다.
        closable = closable_stage_tags(self._body.process_definition())
        if node.stage_tag not in closable:
            refusals.append(
                fix_argument("legacy_not_work_stage", argument, reason_tag=REASON_NOT_WORK_STAGE, node_no=node_no,
                             expected=list(closable), actual=node.stage_tag)
            )
        generation = generation_of(node_no, material.nodes, material.generation_stage_tags)
        if not self._waits_under(node_no, generation):
            refusals.append(
                fix_argument("legacy_nothing_waits", argument, reason_tag=REASON_NOTHING_WAITS, node_no=node_no,
                             expected=WAITING_WORK_PATH, actual=node.state)
            )
        if generation is None or generation in self._active:
            refusals.append(
                fix_argument("legacy_generation_not_legacy", argument, reason_tag=REASON_GENERATION_NOT_LEGACY, node_no=node_no,
                             expected=ACTIVE_GENERATION_PATH, actual=generation)
            )
        if not (reason_text and reason_text.strip()):
            refusals.append(
                fix_argument("legacy_reason_text_blank", "reason_text", expected="non-empty text", actual=reason_text)
            )
        return tuple(refusals)

    # ------------------------------------------------------------ 이어받기

    def takeover_refusals(
        self,
        successor_no: int,
        successor_stage: Optional[str],
        successor_parent: Optional[int],
        target_no: int,
        cites_target: bool,
        argument: str,
    ) -> Tuple[Refusal, ...]:
        """S(*successor_no*)가 T(*target_no*)를 이어받는 조건 — S는 아직 안 누웠을 수 있다.

        확정 문은 S를 눕히기 전에 판정하므로 S의 stage·부모를 따로 받는다. S의 세대는
        그 부모에서 계산한다(S가 generation이면 S 자신이 세대다).
        """
        material = self._read()
        target = material.nodes.get(target_no)
        if target is None or target.state == STATE_SUPERSEDED:
            return (fix_argument("node_not_current", argument, reason_tag=REASON_NODE_NOT_CURRENT, node_no=target_no, expected="a current node"),)
        refusals: List[Refusal] = []
        if successor_no <= target_no:
            refusals.append(
                fix_argument("takeover_not_newer", argument, reason_tag=REASON_TAKEOVER_NOT_NEWER, node_no=target_no,
                             expected={"successor_no": successor_no})
            )
        generations = material.generation_stage_tags
        work = self._work_stages()
        successor_is_generation = successor_stage in generations
        target_is_generation = target.stage_tag in generations
        # 세대끼리의 이어받기는 인용을 요구하지 않는다 — 이어받기 표시가 곧
        # «새 판이 옛 판을 잇는다»의 근거다. 작업 축 쌍은 인용이 무엇을 잇는지를 나른다.
        generation_pair = successor_is_generation and target_is_generation
        if not cites_target and not generation_pair:
            refusals.append(
                fix_argument("takeover_citation_absent", argument, reason_tag=REASON_CITATION_ABSENT, node_no=target_no,
                             expected={"cited_nos": [target_no]})
            )
        same_kind = (successor_is_generation and target_is_generation) or (
            successor_stage in work and target.stage_tag in work
        )
        if not same_kind:
            refusals.append(
                fix_argument("takeover_kind_mismatch", argument, reason_tag=REASON_TAKEOVER_KIND_MISMATCH, node_no=target_no,
                             expected=successor_stage, actual=target.stage_tag)
            )
        elif not successor_is_generation:
            successor_generation = (
                None if successor_parent is None
                else generation_of(successor_parent, material.nodes, generations)
            )
            if successor_generation not in self._active:
                refusals.append(
                    fix_argument("takeover_generation_not_active", argument, reason_tag=REASON_GENERATION_NOT_ACTIVE,
                                 node_no=successor_no, expected=sorted(self._active),
                                 actual=successor_generation)
                )
            target_generation = generation_of(target_no, material.nodes, generations)
            if target_generation is None or target_generation in self._active:
                refusals.append(
                    fix_argument("takeover_generation_not_legacy", argument, reason_tag=REASON_GENERATION_NOT_LEGACY,
                                 node_no=target_no, expected=ACTIVE_GENERATION_PATH,
                                 actual=target_generation)
                )
            if not self._waits_under(target_no, target_generation):
                refusals.append(
                    fix_argument("takeover_nothing_waits", argument, reason_tag=REASON_NOTHING_WAITS, node_no=target_no,
                                 expected=WAITING_WORK_PATH, actual=target.state)
                )
        logger.debug(
            "takeover check — %d takes over %d · generation pair %s (citation %s) · "
            "violations %s",
            successor_no,
            target_no,
            generation_pair,
            "not required" if generation_pair else ("present" if cites_target else "absent"),
            [one.values.get("reason_tag") for one in refusals],
        )
        return tuple(refusals)

    # ------------------------------------------------------------ 내부

    def _read(self) -> WorkMaterial:
        if self._material is None:
            body = self._body
            self._material = read_work_material(
                body.process_definition(), body.items(), body.edges(),
                body.tree_state(), body.work_ledgers(),
            )
            self._active = active_generation_nos(self._material)
        return self._material

    def _waits_under(self, node_no: int, generation: Optional[int]) -> bool:
        """그 node나 그 아래에 어느 층이든 대기가 남았나 — 그 세대 하나를 걸어 본다."""
        if generation is None:
            return False
        state = compute_work_state(self._read(), (generation,))
        waits = state.has_waiting_under(node_no)
        logger.debug(
            "disposition check — node %d in generation %d · waiting at or under it: %s",
            node_no, generation, waits,
        )
        return waits

    def _work_stages(self) -> Sequence[str]:
        return work_stage_tags(self._body.process_definition())


def standing_disposition(
    body_ctx: BodyContext, node_no: int, successor_no: Optional[int]
) -> Optional[WorkDisposition]:
    """새 처분과 견줄 이미 선 처분 — generation이면 같은 후계의 이어받기만.

    generation은 후계 여럿이 이어받을 수 있으므로 다른 후계의 이어받기는 견줄 것이
    아니다. 작업 축 node는 처분이 하나라 선 것 그대로다.
    """
    ledgers = body_ctx.work_ledgers()
    stage = body_ctx.projection().stage_tag_of(node_no)
    if stage in body_ctx.process_definition().generation_tags():
        return next(
            (
                one for one in ledgers.dispositions_of(node_no)
                if one.successor_no == successor_no
            ),
            None,
        )
    return ledgers.disposition_of(node_no)
