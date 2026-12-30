"""CompanionState — 핀포인트가 얹는 **상태 전부**.

§8: 현행 항목의 응답 = «가벼운 꼴 + 상태 전부: {파생 부모 쌍(생성·현재 — 항상 둘
다) · 이행됨(쌍 불일치 + 근거 간선) · 대체됨(후계 번호 + 근거 매듭) · 수정 이력
(판 수·최종 개정 시각·최종 근거 매듭) · 매듭 처분 · 보완 형제}».

★**대체됨은 누락 금지다**: 물러난 몸체는 검색에서 빠지므로 이 칸이 **그 도달
문**이다 — 후계 번호와 근거 매듭이 함께 실려야 «왜 빠졌나»와 «그럼 어디로»가 한
자리에서 답해진다. 물러난 항목의 핀포인트는 거절이 아니라 정상 응답이다.

★**근거 간선 칸은 재배치면 빈다**(2026-08-13): 이행의 사유가 둘이 됐고
재배치는 근거가 «간선이 아니다». 그러니 ``migration_ground`` 가 비었다고 «이행 안
함»으로 읽으면 안 된다 — 이행 여부는 :meth:`has_migrated`(쌍의 불일치)가 답하고,
어느 사유였는지는 이력열람 1단계가 사건마다 말한다.

★**여섯 다 키 조회 한 겹의 저장 사실이다**: 검색 비용 0·결정론·강등 없음이
그래서 유지된다. 열림/닫힘 계산은 **싣지 않는다**(잠정 «핀포인트 상태
사정거리 = 저장 사실만» — 그 열은 계층구조의 몫). 재론 조건: 열림/덮는 매듭을
실으려면 핀포인트가 사슬 순회를 하게 되고, 그러면 묶음 상한의 근거(한 벌 크기
p90)가 통째로 바뀐다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple

from lncontext.body.link_neighbours import LinkNeighbours


@dataclass(frozen=True)
class CompanionState:
    """상태 여섯 — 전부 저장 사실이다(계산도 검색도 아니다)."""

    born_parent: Optional[int]
    current_parent: Optional[int]
    migration_ground: Optional[Tuple[int, int]] = None
    successor_no: Optional[int] = None
    supersession_knot: Optional[int] = None
    revision_count: int = 1
    latest_captured_at: Optional[float] = None
    latest_knot_ref: Optional[int] = None
    disposition: Optional[str] = None
    complements: Tuple[int, ...] = ()
    # Valid incoming conclusion takeovers; no descendant traversal.
    followup_nos: Tuple[int, ...] = ()
    # Link-graph neighbour numbers, never truncated — edge facts read
    # in one batch per pinpoint bundle, not one query per node.
    neighbours: LinkNeighbours = LinkNeighbours()
    # 이웃 번호의 트리 상태(열림·닫힘 근거, 행이 없으면 None) — 응답이 이웃 번호를 node index로
    # 그리는 재료다. 묶음 한 벌로 한 번 읽어 건넨다. 저장 사실이 아니라
    # 파생 상태 표의 값이고, 없는 번호는 «모름»이라 번호만 그린다.
    neighbour_states: Mapping[int, Optional[str]] = field(default_factory=dict)

    def has_migrated(self) -> bool:
        """이행됨 — (생성·현재) 쌍의 불일치가 그 사실이다.

        시스템이 말없이 재배선한 자리라, 행위자가 «어쩌다 여기 매달렸나»를 물을
        수 있는 표면이 여기와 이력열람 둘뿐이다.
        """
        return (
            self.born_parent is not None
            and self.current_parent is not None
            and self.born_parent != self.current_parent
        )

    def is_withdrawn(self) -> bool:
        """대체됨 — 후계가 섰나(검색에서 빠진 이유이자 도달 문)."""
        return self.successor_no is not None

    def was_revised(self) -> bool:
        """«수정됨» — 저장 표식이 아니라 술어다(판이 둘 이상 다섯째 기둥).

        ★**재분류 판도 판이라 여기 센다**(2026-08-13): 태그를 바꾼 재배치는
        판을 하나 남기므로, 내용을 한 번도 안 고친 항목이 여기서 참이 될 수 있다.
        술어의 정의가 «판이 둘 이상»이라 그 자체는 거짓이 아니고, **무엇이 바뀐
        판이었나**는 이력 1단계가 동사(``retag``)와 옛→새 태그로 답한다 — 이 자리를
        «내용 개정만»으로 좁히려면 판 수를 동사별로 나눠 세야 하고, 그건 이 술어가
        아니라 :class:`~lncontext.body.revision_meta.RevisionMeta` 의 개정이다
        (요구가 서면 그때 · 지금은 세는 값을 조용히 바꾸지 않는다).
        """
        return self.revision_count > 1
