"""StageWork — 한 stage 의 이전·다음 단계와 작업 축 판정.

작업 축을 읽는 판정들이 함께 묻는 물음을 전이 표 하나에서 계산한다:

- 이전 단계 — 전이 표에서 그 stage 를 자식으로 낳을 수 있는 stage 들.
- 다음 단계 — 그 stage 아래 설 수 있는 작업 축 stage 들.
- 작업 축 — 구분(세대)이 있는 chain 에서 닫음에 닿는 stage 가운데 구분을 뺀 것(기본 사슬의
  concept 부터 reflection 까지). 첫 stage 는 결정의 성격을 가진 stage(기본 사슬의 concept)다.
- 창고 — 작업 축의 chain 에 서지 않거나 닫음에 닿지 못하는 stage(기본 사슬의
  idea·probe·potential_problem). 제 닫음을 가진 chain(구분 없는 chain)의 stage 도 여기 든다.

순수 모듈이다: :class:`~lncontext.body.process_definition.ProcessDefinition` 하나만
받고 저장소도 세션도 역할도 모른다(역할은 정의가 선언한다 — :mod:`~lncontext.body.role_table`). stage 이름을 박지 않는다 — 도메인을 갈아 끼우면 그
도메인의 표가 같은 계산으로 답한다.
"""

from __future__ import annotations

from typing import Optional, Tuple

from lncontext.body.process_definition import ProcessDefinition


class StageWork:
    """전이 표 위의 stage 작업 계산 — 조회만 한다."""

    def __init__(self, process: ProcessDefinition) -> None:
        self._process = process
        root = process.root_tag()
        generations = set(process.generation_tags())
        order = process.chain_order()
        self._work: Tuple[str, ...] = tuple(
            tag for tag in order
            if tag not in generations and process.stands_on_work_axis(tag)
        )
        self._storehouse: Tuple[str, ...] = tuple(
            tag for tag in order
            if tag != root and tag not in generations
            and not process.stands_on_work_axis(tag)
        )
        concepts = process.concept_tags()
        self._first: Optional[str] = concepts[0] if concepts else (
            self._work[0] if self._work else None
        )
        self._terminals: Tuple[str, ...] = tuple(
            tag for tag in process.disposition_tags() if tag in self._work
        )
        self._proofs: Tuple[str, ...] = tuple(
            tag for tag in process.proof_tags() if tag in self._work
        )
        self._closings: Tuple[str, ...] = process.disposition_tags()
        self._generations: Tuple[str, ...] = tuple(
            tag for tag in order if tag in generations
        )

    # ------------------------------------------------------------ 갈래

    def is_work_stage(self, stage_tag: str) -> bool:
        return stage_tag in self._work

    def is_generation_stage(self, stage_tag: str) -> bool:
        """세대 stage 인가 — 작업 축의 메이저 판 구분자다."""
        return stage_tag in self._generations

    def is_storehouse_stage(self, stage_tag: str) -> bool:
        return stage_tag in self._storehouse

    def work_stages(self) -> Tuple[str, ...]:
        """작업 축 stage 전량 — 사슬 순서."""
        return self._work

    def storehouse_stages(self) -> Tuple[str, ...]:
        return self._storehouse

    def first_work_stage(self) -> Optional[str]:
        """작업 축의 첫 stage(기본 사슬의 concept)."""
        return self._first

    def terminal_stages(self) -> Tuple[str, ...]:
        """처분이 서는 작업 축 stage(기본 사슬의 reflection)."""
        return self._terminals

    # ------------------------------------------------------------ 단계

    def previous_stages(self, stage_tag: str) -> Tuple[str, ...]:
        """그 stage 를 자식으로 낳을 수 있는 stage 들 — 사슬 순서."""
        if not self._process.is_known(stage_tag):
            return ()
        return tuple(
            tag for tag in self._process.chain_order()
            if stage_tag in self._process.allowed_from(tag)
        )

    def next_stages(self, stage_tag: str) -> Tuple[str, ...]:
        """그 stage 아래 설 수 있는 작업 축 stage 들."""
        if not self._process.is_known(stage_tag):
            return ()
        return tuple(
            tag for tag in self._process.allowed_from(stage_tag) if tag in self._work
        )

    def before_terminal_stages(self) -> Tuple[str, ...]:
        """작업 축의 증명 stage(기본 사슬의 integration)."""
        return self._proofs

    def conclusion_stages(self) -> Tuple[str, ...]:
        """결론 stage들 — 증명과, chain 마다의 닫음(기본 사슬의 integration·reflection).

        결론은 그 트리 안에서 닫힌 평가라 초안의 대면도 트리 안으로 닫힌다.
        증명이 없는 chain 에는 닫음만 결론이다.
        """
        return (*self._proofs, *self._closings)

    def design_stages(self) -> Tuple[str, ...]:
        """결정과 그 해석의 stage들(기본 사슬의 concept·structure·behaviour) — 상류 보고서가 모으는 층이다.

        작업 축에서 종단·종단 바로 앞(integration)·그 바로 앞(implementation)을 뺀
        것이다 — 아래가 구현과 그 시험뿐인 stage는 설계가 아니다.
        """
        before = set(self.before_terminal_stages())
        building = {
            tag for tag in self._work
            if tag not in self._terminals and tag not in before
            and self.next_stages(tag)
            and set(self.next_stages(tag)) <= before
        }
        return tuple(
            tag for tag in self._work
            if tag not in self._terminals and tag not in before and tag not in building
        )


__all__ = ["StageWork"]
