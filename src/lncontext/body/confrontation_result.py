"""ConfrontationResult — 대면 한 번의 결과 (4~5항).

``confrontation.presented`` 사건에 눕는 것은 여기서 **셋**이다(= **제시 번호
집합** · 스코프 값 · 문턱 위 건수). 제시 집합이 저장되지 않으면 등록에서 «본 적
없는 번호에 관계를 선언»하는 경로가 막히지 않는다(R10).

★**질의 문면은 여기 없다**(구현 국소): 그것은 검색의 입력이지 대면 결과의
사실이 아니다 — 되읽는 코드가 없고(등록이 대조하는 것은 번호 집합 하나다), 본문
앞머리의 사본이라 실으면 자리마다 중복이 된다. 상한을 넘겨 잘렸다는 사실은
:class:`~lncontext.body.corpus_reading.CorpusReading` 의 고지가 나른다.

**0건은 거절이 아니라 경계의 값이다** — 무엇이 0인가·어디까지
봤나·전부가 아니다. 그래서 :attr:`boundary` 는 빈손일 때 *특히* 비어 있으면 안
된다: :meth:`numbers` 가 비었는데 경계 값도 비면 그건 침묵이라, 조립하는 op이
loud로 관측을 남긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Optional, Tuple

from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.node_index import node_indexes
from lncontext.body.notice import Notice
from lncontext.body.search_scope import Scope

# ``presented`` 사건에 실리는 상류 concept 번호의 키.
UPSTREAM_CONCEPTS_KEY = "upstream_concept_nos"


@dataclass(frozen=True)
class ConfrontationResult:
    """히트들 + 그것을 어디까지 봐서 얻었는가."""

    hits: Tuple[ConfrontationHit, ...]
    above_threshold: int
    scope: Scope = field(default_factory=Scope)
    boundary: Dict[str, Any] = field(default_factory=dict)
    notices: Tuple[Notice, ...] = field(default_factory=tuple)
    # 참이면 히트에 본문을 입히지 않고 조망 카드로만 싣는다 — 결론 stage의 트리
    # 대면이 그렇다: 결론을 쓰는 쪽은 그 트리를 이미 읽었다.
    cards_only: bool = False
    # 계층 대면의 칸들 — (칸 이름, 히트들)을 계획의 차례로. 비면 칸이
    # 없는 대면이고 ``hits`` 가 전부다. 칸이 있으면 ``hits`` 는 유사도 칸이다.
    sections: Tuple[Tuple[str, Tuple[ConfrontationHit, ...]], ...] = ()
    # 위 칸 가운데 본문을 입힐 번호들 — 부모와 가장 가까운 concept 조상.
    bodied_nos: FrozenSet[int] = frozenset()
    # 리뷰어 초안의 한 걸음 상류 — 리뷰 대상의 부모 축(본문 몫)과 직접 인용(요지 몫).
    # 관계 답(relation_tag_by_no)과 related 연결의 대상이 아니라서 ``hits``·:meth:`numbers` 에 들지 않는다.
    upstream_axis: Tuple[ConfrontationHit, ...] = ()
    upstream_cited: Tuple[ConfrontationHit, ...] = ()
    # 그 가운데 concept stage 번호 — 확정이 decision_fit_by_no로 답할 집합이다.
    upstream_concepts: FrozenSet[int] = frozenset()

    def upstream_hits(self) -> Tuple[ConfrontationHit, ...]:
        """상류 칸의 히트 — 축 다음 인용, 실린 차례 그대로."""
        return self.upstream_axis + self.upstream_cited

    def all_hits(self) -> Tuple[ConfrontationHit, ...]:
        """실리는 히트 전량 — 칸이 있으면 칸의 차례로, 없으면 ``hits`` 그대로."""
        if not self.sections:
            return self.hits
        return tuple(hit for _, hits in self.sections for hit in hits)

    def presented_payload(self) -> Dict[str, Any]:
        """``presented`` 사건의 페이로드 — 초안 대면과 표류 재대면이 함께 쓰는 한 자리.

        상류 칸의 concept 번호는 있을 때만 싣는다 — 확정이 ``decision_fit_by_no`` 로 답할 집합이다.
        """
        payload: Dict[str, Any] = {
            "numbers": list(self.numbers()),
            "scope": self.scope.as_dict(),
            "above_threshold": self.above_threshold,
        }
        if self.upstream_concepts:
            payload[UPSTREAM_CONCEPTS_KEY] = sorted(self.upstream_concepts)
        return payload

    def numbers(self) -> Tuple[int, ...]:
        """제시 번호 집합 — 순서 보존·중복 접기(저장 필수분). 칸이 있으면 칸들의 합집합."""
        seen: list[int] = []
        for hit in self.all_hits():
            if hit.item_no not in seen:
                seen.append(hit.item_no)
        return tuple(seen)

    def node_indexes(self, item_nos: Iterable[int]) -> List[str]:
        """번호들 → 이 결과의 히트 상태로 지은 node 인덱스 배열 — 받은 차례 그대로.

        번호는 이 결과가 만난 히트여야 한다. 히트가 아닌 번호가 오면 짓는 쪽의 배선 결함이라
        loud raise다 — 상태를 모른다며 번호만 내면 결함이 조용히 «행 없음»으로 보인다.
        """
        states = {hit.item_no: hit.node_state for hit in (*self.all_hits(), *self.upstream_hits())}

        def state_of(item_no: int) -> Optional[str]:
            if item_no not in states:
                raise ValueError(
                    f"node {item_no} is not a hit of this confrontation — its index "
                    "cannot be built from the confrontation's states"
                )
            return states[item_no]

        return node_indexes(item_nos, state_of)

    def with_marked_hits(
        self, mark: Callable[[ConfrontationHit], ConfrontationHit]
    ) -> "ConfrontationResult":
        """히트마다 표시를 붙인 사본 — 무엇이 실리고 어떤 차례인지는 그대로다.

        이것은 히트를 갈아 끼우는 길이 아니다: 같은 번호의 같은 차례에 칸 하나를 더할
        뿐이고, 번호가 달라지면 loud raise다.
        """
        hits = tuple(mark(hit) for hit in self.hits)
        sections = tuple(
            (name, tuple(mark(hit) for hit in section)) for name, section in self.sections
        )
        marked = replace(
            self, hits=hits, sections=sections,
            upstream_axis=tuple(mark(hit) for hit in self.upstream_axis),
            upstream_cited=tuple(mark(hit) for hit in self.upstream_cited),
        )
        if marked.numbers() != self.numbers() or tuple(
            hit.item_no for hit in hits
        ) != tuple(hit.item_no for hit in self.hits):
            raise ValueError("a mark changed which nodes the confrontation shows")
        return marked

    def with_boundary(
        self, boundary: Dict[str, Any], notices: Tuple[Notice, ...]
    ) -> "ConfrontationResult":
        """경계 값·고지를 갈아 끼운 사본 — **히트는 검색 한 벌의 것 그대로**.

        예약 대면이 이걸로 «형제 N» 계수를 더한다. 히트를 갈아 끼우는
        길은 두지 않는다 — 무엇이 실릴지는 검색 한 벌이 혼자 정하고, 그 밖에서
        얹을 수 있으면 폭 정책이 두 자리에 살게 된다.
        """
        return replace(self, boundary=boundary, notices=notices)
