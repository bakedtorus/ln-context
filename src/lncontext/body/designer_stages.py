"""설계자의 stage — 정의가 선언한 역할에서 계산한다.

chain 의 자리로 «설계인가»를 추정하지 않는다: 일의 차례를 정하는 역할(``orders_work``)이 쓰는 stage 가
설계자의 것이다. 그 가운데 증명과 닫음은 들지 않고(그것을 쓰는 일은 설계가 아니다), 차례를 정하지 않는 역할도 함께 쓰는
stage 는 들지 않는다(그 stage 에는 설계자가 아닌 쪽도 쓴다).

상류 보고서가 모으는 설계 stage(:meth:`~lncontext.body.stage_work.StageWork.design_stages`)는 다른 물음이다. 순수
모듈이다: 정의 하나만 받고 저장소도 세션도 선언한 역할도 모른다.
"""

from __future__ import annotations

from typing import Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.stage_work import StageWork


def designer_stages(process: ProcessDefinition) -> Tuple[str, ...]:
    """설계자의 stage 식별자 — 사슬 순서. 차례를 정하는 역할이 없는 정의는 빈 답이다."""
    work, roles = StageWork(process), process.roles()
    concluding = set(work.conclusion_stages())
    orderers = set(roles.orderers())
    found = []
    for stage in work.work_stages():
        writers = set(roles.writers_of(stage))
        if stage not in concluding and writers and writers <= orderers:
            found.append(stage)
    return tuple(found)


__all__ = ["designer_stages"]
