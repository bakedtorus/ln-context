"""RecallReport — 질의 recall 한 번의 응답.

두 층이 합쳐진 꼴이다: **무엇을 어디까지 봐서 얻었나**(:class:`~lncontext.body.
corpus_reading.CorpusReading` — 계수 다섯·강등 라벨·경계의 진술) ⊥ **히트마다의 항목
한 벌**(:class:`~lncontext.body.item_companion.ItemCompanion` 가벼운 꼴).

★**해상도가 넷이다**: 상위는 전문, 예산 밖 꼬리는
부모별 **조망 카드**(:attr:`cards`), 카드도 못 담은 자리는 묶음의 **지도 산문**
(:attr:`maps`), 그 밖은 번호. 카드도 산문도 조립의 산물이라 저장소에 눕지 않고,
0장·0편이면 그 층이 아예 없다(그 층 이전의 응답과 정확히 같다).

★**해상도 밖에 접힘이 하나 더 있다**: 이번 수명에 이미 준 판은 어느 해상도로도
다시 서지 않고 :attr:`RecallReport.already` 에 번호로만 남는다 — «덜 말한 것»이
아니라 «이미 말한 것»이라 예산은 그만큼 뒤 순위로 흐른다.

★**0건도 정상 응답이다**: 히트가 비어도 이 객체는 만들어지고, 경계의 진술이
«무엇이 0인가·어디까지 봤나·전부가 아니다»를 싣는다. 표면이 «없다»를 말하려면 이
진술을 함께 말해야 한다 — recall이 0건인 항목이 계층구조에 서 있는 것은 모순이
아니라 분업이기 때문이다.

★**강등은 색인 몫의 말이다**: ``unindexed``/``indexing``/``embedder_down``/``embedder_auth_failed``
넷은 축어 창구가 답한 사실을 부정하지 않는다 — «검색이 죽었다»가 아니라 «벡터
몫이 이만큼만 돌았다»이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Optional, Tuple

from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.corpus_reading import CorpusReading
from lncontext.body.item_companion import ItemCompanion
from lncontext.body.map_prose import MapProse
from lncontext.body.notice import Notice
from lncontext.body.overview_card import OverviewCard
from lncontext.body.reflection_axis import axis_first_notices
from lncontext.body.search_scope import Scope


@dataclass(frozen=True)
class RecallReport:
    """히트들(가벼운 꼴) + 그것을 얻은 경계 + (있으면) 카드 층·산문 층."""

    reading: CorpusReading
    hits: Tuple[ItemCompanion, ...]
    cards: Tuple[OverviewCard, ...] = field(default_factory=tuple)
    already: Tuple[int, ...] = field(default_factory=tuple)
    maps: Tuple[MapProse, ...] = field(default_factory=tuple)
    """카드도 못 담은 꼬리에 선 **지도 산문**들.

    ``already`` 뒤에 서는 것은 자리 다툼이 아니라 이력이다 — 칸이 늘어도 이미 선
    자리표를 밀지 않게 뒤에 붙인다(부르는 쪽은 전부 이름으로 준다).
    """
    """이번 수명에 이미 준 판이라 **조립조차 하지 않은** 번호들.

    :attr:`hits` 와 배타적이다 — 접힌 자리는 히트 줄을 세우지 않고, 그 사실을
    번호로 말한다. 예산은 그만큼 뒤 순위로 흐른다.
    """
    unconfirmed: Tuple[ConfrontationHit, ...] = field(default_factory=tuple)
    """unconfirmed 수준의 히트들 — 검색 순위 그대로, 본문 없이.

    :attr:`hits`·:attr:`already` 와 배타적이다. 본문 층에 오르지 않으므로 카드·
    산문의 꼬리에도 들지 않고, 번호는 :meth:`numbers` 가 전량 나른다.
    """

    waiting: Tuple[int, ...] = ()
    """축이 안 나가 본문을 미룬 닫음 node 들 — 번호로 읽으면 축과 함께 나간다."""

    def numbers(self) -> Tuple[int, ...]:
        """이번 답이 만난 번호 전량 — 순서는 축어 앞세우기 그대로.

        ★**해상도와 무관하게 전량이다**: 전문이든 카드든 번호든 접힘이든, 이번
        답이 만난 번호는 여기 다 선다. 해상도가 정하는 것은 «얼마나 말했나»이지
        «무엇을 만났나»가 아니다 — 그래서 이 목록은 조립의 결과가 아니라 **검색이
        만난 목록**을 그대로 되읽는다(접힌 것을 뒤에 덧붙이면 순위가 흐트러진다).
        """
        return tuple(hit.item_no for hit in self.reading.hits)

    def carded_numbers(self) -> FrozenSet[int]:
        """조망 카드가 데려간 번호들."""
        return frozenset(
            item_no for card in self.cards for item_no in card.numbers()
        )

    def mapped_numbers(self) -> FrozenSet[int]:
        """지도 산문이 덮은 번호들 — 접힌 편의 것도 든다.

        접힌 편은 문면이 없지만 그 산문은 **이번 수명에 이미 갔다** — 덮인 번호를
        히트 줄로 되돌리면 접어서 아낀 자리를 그 줄이 도로 채운다.
        """
        return frozenset(
            item_no for prose in self.maps for item_no in prose.numbers
        )

    def listed_hits(self) -> Tuple[ItemCompanion, ...]:
        """줄로 서는 히트들 — **카드·산문이 데려간 것은 빠진다**.

        카드에 오른 자리는 요지·부모까지 이미 실렸으므로 같은 번호를 번호 행으로
        한 번 더 세우면 그 줄이 나르는 정보는 0이다(같은 사실을 두 자리에 두지
        않는다). 지도 산문에 오른 자리도 같다 — 그 편이 «어느 번호에
        무엇이 있는지»를 이미 말했다. 번호 자체는 :meth:`numbers` 가 전량 나른다.
        """
        if not self.cards and not self.maps:
            return self.hits
        taken = self.carded_numbers() | self.mapped_numbers()
        # 본문을 실은 히트는 카드·산문이 덮어도 줄로 선다 — 조립이 그 본문을 이미 수명 장부에 적었으므로,
        # 빼면 «준 적 없는 것을 줬다»로 접힌다. 빠지는 것은 본문 없는 히트뿐이다.
        return tuple(hit for hit in self.hits if hit.item_no not in taken or hit.carries_body())

    def boundary(self) -> Dict[str, Any]:
        """경계의 값들 — 0건이든 아니든 항상 실린다."""
        return self.reading.boundary()

    def degradation(self) -> Optional[str]:
        """색인 몫의 강등 라벨(없으면 ``None``)."""
        return self.reading.degradation

    def scope(self) -> Scope:
        """무엇으로 모집단을 좁혔나 — 걸린 축들의 값."""
        return self.reading.scope

    def population(self) -> int:
        """모집단 P — 스코프가 남긴 검색 가능 현행 수."""
        return self.reading.population

    def notices(self) -> Tuple[Notice, ...]:
        """자르거나 넘친 자리의 고지 전량(검색 몫 + 조립 몫)."""
        return tuple(
            (
                *self.reading.notices,
                *(note for hit in self.hits for note in hit.notices),
                *axis_first_notices(self.waiting),
            )
        )
