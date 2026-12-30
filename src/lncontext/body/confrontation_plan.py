"""초안 stage마다 대면이 싣는 칸과 그 차례.

각 계층이 필요로 하는 계층은 서로 다르다. 그래서 대면은 초안의 stage가 필요로 하는 stage만
싣고, 결과를 위(조상)·옆(같은 부모 아래 같은 stage 형제)·유사도의 칸으로 나눠 보인다. 위층일수록
유사도의 몫이 크고, 아래로 갈수록 tree 위치의 몫이 크다 — 그 몫은 새 숫자가 아니라 **칸의
차례**(본문 예산을 먼저 쓰는 칸)로 가른다.

- concept 초안: 유사도 · 옆 · 위 · 열린 reflection. 유사도는 concept부터 결론 앞까지의 작업
  stage와 창고 stage를 본다(idea는 concept이 설 때 옛 논의를 확인하는 자리다).
- 그 밖의 작업 stage 초안: 위 · 옆 · 유사도. 유사도는 초안 stage부터 결론 앞까지를 본다.
- 구분 없는 chain(제 닫음을 가진 창고)의 초안: 유사도 · 옆 · 위. 유사도는 그 chain 전체를 본다.
- 결론 stage와 닫음이 없는 옛 창고 stage 초안에는 계획이 없다 — 앞의 것은 트리 안 대면이고,
  뒤의 것은 지금의 유사도 대면이다.

stage 집합은 이름이 아니라 정의표에서 계산한다. 모듈 경계: 정의표만 읽는 순수 계산이다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional, Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.role_table import RoleSet
from lncontext.body.stage_work import StageWork

# 칸 이름 — 응답 키(``<칸>_nodes``)와 같은 낱말이다.
SECTION_SIMILAR = "similar"
SECTION_SIBLING = "sibling"
SECTION_ANCESTOR = "ancestor"
SECTION_OPEN_REFLECTION = "open_reflection"
# 리뷰어 초안의 한 걸음 상류 — 계획의 칸이 아니라 결론 대면이 따로 싣는 칸이다.
SECTION_UPSTREAM = "upstream"


@dataclass(frozen=True)
class ConfrontationPlan:
    """한 초안 stage의 칸 차례와 두 유사도 검색의 stage 범위."""

    order: Tuple[str, ...]
    similar_stage_tags: Tuple[str, ...]
    # 열린 reflection 칸이 볼 stage — concept 초안에만 있다.
    open_reflection_stage_tags: Tuple[str, ...] = ()

    def within(self, roles: RoleSet) -> "ConfrontationPlan":
        """쥔 역할의 대면 stage 로 좁힌 계획 — 선언한 역할이 없으면 그대로다. 칸의 차례는 바뀌지 않는다."""
        if not roles.is_declared():
            return self
        return replace(
            self,
            similar_stage_tags=tuple(one for one in self.similar_stage_tags if one in roles.confronts),
            open_reflection_stage_tags=tuple(one for one in self.open_reflection_stage_tags if one in roles.confronts),
        )


def plan_for(process: ProcessDefinition, stage_tag: str) -> Optional[ConfrontationPlan]:
    """그 초안 stage의 계획 — 결론·창고·작업 축 밖 stage는 ``None``."""
    work = StageWork(process)
    conclusions = set(work.conclusion_stages())
    if stage_tag in conclusions:
        return None
    if not work.is_work_stage(stage_tag):
        return _own_chain_plan(process, work, stage_tag)
    chain = process.chain_order()
    designed = [tag for tag in work.work_stages() if tag not in conclusions]
    start = chain.index(stage_tag)
    similar = tuple(tag for tag in designed if chain.index(tag) >= start)
    if stage_tag == work.first_work_stage():
        return ConfrontationPlan(
            order=(SECTION_SIMILAR, SECTION_SIBLING, SECTION_ANCESTOR, SECTION_OPEN_REFLECTION),
            similar_stage_tags=(*similar, *(tag for tag in work.storehouse_stages() if tag not in conclusions)),
            open_reflection_stage_tags=work.terminal_stages(),
        )
    return ConfrontationPlan(
        order=(SECTION_ANCESTOR, SECTION_SIBLING, SECTION_SIMILAR),
        similar_stage_tags=similar,
    )


def _own_chain_plan(
    process: ProcessDefinition, work: StageWork, stage_tag: str
) -> Optional[ConfrontationPlan]:
    """구분 없는 chain 의 초안 — 그 chain 전체를 유사도로 보고 옆과 위는 부모의 사슬이다.

    닫음이 없는 옛 chain(창고)에는 계획이 없다 — 지금의 유사도 대면 그대로다.
    """
    if not work.is_storehouse_stage(stage_tag) or process.closing_tag_of(stage_tag) is None:
        return None
    return ConfrontationPlan(
        order=(SECTION_SIMILAR, SECTION_SIBLING, SECTION_ANCESTOR),
        similar_stage_tags=process.chain_of(stage_tag),
    )


__all__ = [
    "ConfrontationPlan",
    "SECTION_ANCESTOR",
    "SECTION_OPEN_REFLECTION",
    "SECTION_SIBLING",
    "SECTION_SIMILAR",
    "SECTION_UPSTREAM",
    "plan_for",
]
