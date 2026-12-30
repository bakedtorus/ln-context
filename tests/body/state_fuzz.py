"""무작위 폼 열의 무대 — 파생 상태 표 등가 검증의 재료.

«임의의 폼 열을 돌린 뒤 표 전량과 루트 후위 훑기가 같다»가 이 표의 첫 검증이다.
그 «임의»를 시험이 손으로 고르면 고른 사람이 아는 자리만
지나므로, 여기서 **씨앗 있는 난수**로 폼을 섞는다 — 실패하면 씨앗 하나가 재현의
전부다.

폼마다 성립 조건이 다르므로(대체는 근거 매듭·재배치는 서브트리 매듭 0) 각 수는
**후보가 있을 때만** 돈다. 후보 판정은 장부를 따로 들지 않고 언제나 저장소에
되묻는다 — 시험이 제 기억으로 후보를 고르면 그 기억이 곧 둘째 진실이 되고, 표의
등가 대신 시험의 장부를 검사하게 된다.

★**삭제와 정정은 이 열에 없다**: 두 문이 도구 목록에서 내려와 저장을
바꾸는 폼이 아니게 됐다.

★**다층 컨셉의 두 수도 이 열에 선다**: 컨셉 아래 컨셉의 등록과,
안쪽 매듭과 무관하게 컨셉을 subtree째 다른 컨셉이나 세대 아래로 옮기는 수. 닫힌
가지가 옮겨 다니므로 옛·새 조상 사슬의 되세우기가 전량 재계산과 같은지를 잰다.

★**반성 결론 인수의 두 길도 이 열에 선다**: verdict 없는 reflection을
세우는 수, 그 결론을 확정과 함께 이어받는 수, 이미 누운 인용에 나중에 역할을 다는
수. 대체·재배치 수가 후속을 건드리면 그 reflection의 행이 같은 트랜잭션에서 다시
서야 하므로, 증분과 전량의 등가가 바로 그 자리를 잰다.
"""

from __future__ import annotations

import random
from typing import Callable, List, Optional, Tuple

from write_stage import CONCEPT, REFLECTION, WriteStage

from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
from lncontext.body.concept_move_op import ConceptMoveOp
from lncontext.body.followup_mark_op import MarkCitationAsReflectionFollowupOp
from lncontext.body.product_stage_ids import IMPLEMENTATION_ID, INTEGRATION_ID
from lncontext.body.reflection_closure import work_stage_tags
from lncontext.body.register_request import RegisterRequest
from lncontext.body.relocate_op import RelocateOp
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.supersede_op import SupersedeWithExistingOp
from lncontext.body.tree_survey import TreeSurvey
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import REASON_CHILDREN_AT_CAP

# 한 노드의 «상태»로 비교하는 여섯 칸(설계 검증 첫 항 + 닫힘의 근거).
StateTuple = Tuple[str, Optional[int], bool, int, Optional[int], Optional[str]]


class StateFuzz:
    """씨앗 하나로 재현되는 폼 열 — 각 수는 후보가 있을 때만 돈다."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.stage = WriteStage()
        self.generation = self.stage.generation()
        self.planted: List[int] = [self.generation]
        self.moves: List[str] = []

    # ------------------------------------------------------------------ 실행

    def run(self, steps: int) -> None:
        """폼을 *steps* 번 돌린다 — 후보가 없는 수는 조용히 건너뛴다."""
        doors: Tuple[Callable[[], bool], ...] = (
            self._register_child,
            self._register_concept,
            self._knot,
            self._supersede_with_new,
            self._supersede_with_existing,
            self._relocate,
            self._register_nested_concept,
            self._move_concept,
            self._reflection,
            self._takeover_on_commit,
            self._takeover_marked_later,
        )
        for _ in range(steps):
            door = self.rng.choice(doors)
            if self._applied(door):
                self.moves.append(door.__name__)

    @staticmethod
    def _applied(door: Callable[[], bool]) -> bool:
        """자식 상한에 걸린 수는 적용되지 않은 수다 — 다른 거절은 그대로 터진다."""
        try:
            return door()
        except WriteRejection as rejection:
            if all(
                one.values.get("reason_tag") == REASON_CHILDREN_AT_CAP
                for one in rejection.refusals()
            ):
                return False
            raise

    # ------------------------------------------------------------------ 대조

    def table_rows(self) -> "dict[int, StateTuple]":
        """파생 상태 표 전량 — 번호 → 다섯 칸."""
        return {
            row.item_no: (
                row.state,
                row.close_no,
                row.is_open_leaf,
                row.child_knot_count,
                row.successor_no,
                row.close_basis,
            )
            for row in self.stage.ctx.tree_state().each()
        }

    def survey_rows(self) -> "dict[int, StateTuple]":
        """루트 후위 훑기 전량 — 같은 다섯 칸(상한 없이 돈다)."""
        survey: TreeSurvey = self.stage.ctx.projection().tree_survey(
            ROOT_ITEM_NO
        )
        return {
            state.item_no: (
                state.state,
                state.close_no,
                state.is_open_leaf,
                state.child_knot_count,
                state.successor_no,
                state.close_basis,
            )
            for state in survey.each()
        }

    # ------------------------------------------------------------------ 후보

    def _current(self) -> List[int]:
        """세운 것 중 현행인 번호들 — 중복 없이(같은 수가 두 번 실린 자리 방지)."""
        projection = self.stage.ctx.projection()
        return [
            number
            for number in sorted(set(self.planted))
            if projection.current_of(number) is not None
        ]

    def _open_targets(self) -> List[int]:
        """매듭을 매달 수 있는 것들 — 현행·안 물러남·매듭 아님·종단 아님."""
        projection = self.stage.ctx.projection()
        process = self.stage.ctx.process_definition()
        found: List[int] = []
        for number in self._current():
            if projection.is_knot(number) or projection.is_withdrawn(number):
                continue
            tag = projection.stage_tag_of(number)
            if tag is None or process.is_terminal(tag):
                continue
            if not process.can_reach_disposition(tag):
                continue
            found.append(number)
        return found

    def _knottable(self) -> List[int]:
        """매듭길을 놓을 수 있는 것들 — 종단까지 **사다리 칸이 남은** 자리.

        :meth:`~write_stage.WriteStage.knot_under` 는 종단 직전까지 사다리를
        채우고 그 끝에 매듭을 세우므로, 다음 칸이 이미 종단이면 놓을 사다리가
        없다. 무대의 그 성질을 여기서 지고 간다(무대를 고치면 다른 시험의 무대가
        함께 흔들린다).
        """
        projection = self.stage.ctx.projection()
        process = self.stage.ctx.process_definition()
        found: List[int] = []
        for number in self._open_targets():
            tag = projection.stage_tag_of(number)
            assert tag is not None
            following = [
                child
                for child in process.allowed_from(tag)
                if child != tag and process.can_reach_disposition(child)
            ]
            if following and not process.is_terminal(following[0]):
                found.append(number)
        return found

    def _pick(self, candidates: List[int]) -> Optional[int]:
        return self.rng.choice(candidates) if candidates else None

    # ------------------------------------------------------------------ 폼

    def _register_concept(self) -> bool:
        """세대 아래 컨셉 하나 — 트리의 폭을 넓히는 수."""
        self.planted.append(
            self.stage.plant(
                f"컨셉 {len(self.planted)}", CONCEPT, self._concept_host()
            )
        )
        return True

    def _concept_host(self) -> int:
        """세대에 자리가 있으면 세대, 차면 자리가 남은 컨셉 — 자식 상한."""
        for host in (self.generation, *self._concepts()):
            if self._concept_children(host) < SAME_STAGE_CHILDREN_MAX:
                return host
        return self.generation

    def _concept_children(self, host: int) -> int:
        projection = self.stage.ctx.projection()
        return sum(
            1
            for child in self.stage.ctx.edges().children_current(host)
            if projection.stage_tag_of(child) == CONCEPT
            and not projection.is_withdrawn(child)
        )

    def _register_nested_concept(self) -> bool:
        """컨셉 아래 컨셉 하나 — 다층 컨셉."""
        host = self._pick(self._concepts())
        if host is None:
            return False
        self.planted.append(
            self.stage.plant(f"하위 컨셉 {len(self.planted)}", CONCEPT, host)
        )
        return True

    def _concepts(self) -> List[int]:
        """현행이고 물러나지 않은 컨셉들."""
        projection = self.stage.ctx.projection()
        return [
            number
            for number in self._current()
            if projection.stage_tag_of(number) == CONCEPT
            and not projection.is_withdrawn(number)
        ]

    def _move_concept(self) -> bool:
        """컨셉 이동 — 안쪽 매듭과 무관하게 다른 컨셉이나 세대 아래로."""
        projection = self.stage.ctx.projection()
        target = self._pick(self._concepts())
        if target is None:
            return False
        inside = set(projection.descendants(target)) | {target}
        hosts = [
            number
            for number in [self.generation, *self._concepts()]
            if number not in inside
            and number != projection.current_parent_of(target)
        ]
        host = self._pick(hosts)
        if host is None:
            return False
        ConceptMoveOp(
            concept_no=target,
            current_body=self.stage.body_of(target),
            new_parent_ref=host,
            reason=f"무작위 열의 컨셉 이동 — {target}을 {host} 아래로",
            now=self.stage.tick(),
        ).apply(self.stage.ctx)
        return True

    def _register_child(self) -> bool:
        """전이 표가 허락하는 자식 하나 — 트리의 깊이를 늘리는 수."""
        projection = self.stage.ctx.projection()
        process = self.stage.ctx.process_definition()
        parent = self._pick(self._open_targets())
        if parent is None:
            return False
        tag = projection.stage_tag_of(parent)
        assert tag is not None
        following = [
            child
            for child in process.allowed_from(tag)
            if child != tag and process.can_reach_disposition(child)
        ]
        if not following:
            return False
        self.planted.append(
            self.stage.plant(
                f"칸 {len(self.planted)}", following[0], parent
            )
        )
        return True

    def _knot(self) -> bool:
        """사다리를 채우고 종단에 매듭 하나 — 사슬을 닫는 수."""
        target = self._pick(self._knottable())
        if target is None:
            return False
        before = set(self.stage.ctx.projection().descendants(target))
        knot = self.stage.knot_under(
            target, prefix=f"매듭길{len(self.planted)}"
        )
        self.planted.extend(
            sorted(
                set(self.stage.ctx.projection().descendants(target)) - before
            )
        )
        self.planted.append(knot)
        return True

    def _supersede_with_new(self) -> bool:
        """대체 — 새로 세운 잎이 후계로 서고 **자식이 이행한다**."""
        projection = self.stage.ctx.projection()
        target = self._pick(self._knottable())
        if target is None:
            return False
        parent = projection.current_parent_of(target)
        tag = projection.stage_tag_of(target)
        if parent is None or tag is None or parent == ROOT_ITEM_NO:
            return False
        knot = self.stage.knot_under(
            target, prefix=f"대체길{len(self.planted)}"
        )
        self.planted.extend(
            sorted(set(projection.descendants(target)) - {knot})
        )
        self.planted.append(knot)
        gist = f"후계 {len(self.planted)}"
        successor = self.stage.plant(gist, tag, parent)
        self.planted.append(successor)
        self.stage.supersede(target, successor, knot)
        return True

    def _supersede_with_existing(self) -> bool:
        """대체 — 자식 없는 잎을 이미 선 형제가 물린다(이행 0의 갈래)."""
        knot = self._elsewhere_knot()
        concept = self.stage.plant(
            f"잎 컨셉 {len(self.planted)}", CONCEPT, self._concept_host()
        )
        self.planted.append(concept)
        process = self.stage.ctx.process_definition()
        tag = process.allowed_from(CONCEPT)[0]
        target = self.stage.plant(
            f"잎 A {len(self.planted)}", tag, concept, body="A의 본문"
        )
        successor = self.stage.plant(
            f"잎 B {len(self.planted)}", tag, concept, body="B의 본문"
        )
        self.planted.extend([target, successor])
        SupersedeWithExistingOp(
            target_no=target,
            successor_no=successor,
            target_current_body="A의 본문",
            successor_current_body="B의 본문",
            knot_no=knot,
            corpus=self.stage.corpus,
            now=self.stage.tick(),
        ).apply(self.stage.ctx)
        return True

    def _relocate(self) -> bool:
        """재배치 — 아직 안 닫힌 잎이 다른 부모 아래로 간다."""
        projection = self.stage.ctx.projection()
        process = self.stage.ctx.process_definition()
        movable = [
            number
            for number in self._open_targets()
            if not projection.descendants(number)
        ]
        target = self._pick(movable)
        if target is None:
            return False
        tag = projection.stage_tag_of(target)
        old_parent = projection.current_parent_of(target)
        if tag is None or old_parent is None:
            return False
        hosts = [
            number
            for number in self._current()
            if number != target
            and number != old_parent
            and not projection.is_withdrawn(number)
            and (projection.stage_tag_of(number) or "") in process.chain_order()
            and process.allows(
                projection.stage_tag_of(number) or "", tag
            )
        ]
        host = self._pick(hosts)
        if host is None:
            return False
        current = projection.current_of(target)
        assert current is not None
        RelocateOp(
            item_no=target,
            current_body=current.body,
            new_parent_ref=host,
            now=self.stage.tick(),
            reason=f"무작위 열의 이사 — {target}을 {host} 아래로",
        ).apply(self.stage.ctx)
        return True

    # ------------------------------------------------------ 반성 결론 인수

    def _reflection(self) -> bool:
        """verdict 없는 reflection 하나 — 반성 층 바로 앞 칸의 열린 자리 아래."""
        projection = self.stage.ctx.projection()
        process = self.stage.ctx.process_definition()
        hosts = [
            number
            for number in self._open_targets()
            if REFLECTION in process.allowed_from(
                projection.stage_tag_of(number) or ""
            )
        ]
        host = self._pick(hosts)
        if host is None:
            return False
        self.planted.append(
            self.stage.plant(f"기록 {len(self.planted)}", REFLECTION, host)
        )
        return True

    def _open_reflections(self) -> List[int]:
        """verdict 없고 물러나지 않은 reflection들 — 결론 인수의 대상 후보."""
        projection = self.stage.ctx.projection()
        return [
            number
            for number in self._current()
            if projection.stage_tag_of(number) == REFLECTION
            and not projection.is_knot(number)
            and not projection.is_withdrawn(number)
        ]

    def _followup_host(self) -> Optional[Tuple[int, str]]:
        """후속이 설 자리 — 다음 칸이 설계 층인 열린 노드와 그 칸의 층. 구현과 통합은 결론을 이어받지 못한다."""
        projection = self.stage.ctx.projection()
        process = self.stage.ctx.process_definition()
        design = set(work_stage_tags(process)) - {IMPLEMENTATION_ID, INTEGRATION_ID}
        hosts: List[Tuple[int, str]] = []
        for number in self._open_targets():
            for child in process.allowed_from(projection.stage_tag_of(number) or ""):
                if child in design:
                    hosts.append((number, child))
        return self.rng.choice(hosts) if hosts else None

    def _takeover_on_commit(self) -> bool:
        """확정과 함께 결론을 이어받는다 — ``followed_up_reflection_nos``."""
        target = self._pick(self._open_reflections())
        host = self._followup_host()
        if target is None or host is None:
            return False
        parent, tag = host
        gist = f"후속 {len(self.planted)}"
        reserved = self.stage.reserve(gist, tag, parent)
        self.planted.append(
            self.stage.register(
                RegisterRequest(
                    reservation_no=reserved.reservation_no,
                    derivation_ref=parent,
                    gist=gist,
                    body=f"{gist}의 본문",
                    stage_tag=tag,
                    citations=(target,),
                    followed_up_reflections=(target,),
                    actor="시험",
                )
            ).item_no
        )
        return True

    def _takeover_marked_later(self) -> bool:
        """인용만 하고 확정한 뒤, 그 인용에 나중에 결론 인수 역할을 단다."""
        target = self._pick(self._open_reflections())
        host = self._followup_host()
        if target is None or host is None:
            return False
        parent, tag = host
        gist = f"나중 후속 {len(self.planted)}"
        reserved = self.stage.reserve(gist, tag, parent)
        followup = self.stage.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                derivation_ref=parent,
                gist=gist,
                body=f"{gist}의 본문",
                stage_tag=tag,
                citations=(target,),
                actor="시험",
            )
        ).item_no
        self.planted.append(followup)
        MarkCitationAsReflectionFollowupOp(
            reflection_no=target,
            followup_no=followup,
            reflection_current_body=self.stage.body_of(target),
            followup_current_body=self.stage.body_of(followup),
            now=self.stage.tick(),
        ).apply(self.stage.ctx)
        return True

    def _elsewhere_knot(self) -> int:
        """대상과 **다른 가지**의 매듭 하나 — 덮지 않는 근거의 자리."""
        concept = self.stage.plant(
            f"근거 컨셉 {len(self.planted)}", CONCEPT, self._concept_host()
        )
        knot = self.stage.knot_under(
            concept, prefix=f"근거길{len(self.planted)}"
        )
        self.planted.append(concept)
        self.planted.extend(
            sorted(set(self.stage.ctx.projection().descendants(concept)))
        )
        assert (
            self.stage.ctx.projection().stage_tag_of(knot) == REFLECTION
        ), "근거는 종단의 매듭이다"
        return knot
