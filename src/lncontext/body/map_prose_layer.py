"""MapProseLayer — 카드가 못 담은 꼬리에 **지도 산문**을 세운다.

**대상은 카드 층과 같은 둘**이다: recall과 예약 대면. 두 조립 자리가 이 한 벌을 함께
쓴다 — 각자 세우면 같은 꼬리가 창구에 따라 달리 보인다(조망 카드 층과 같은 규율).

차례가 규율이다:

1. **전문 층 · 카드 층이 먼저 선다.** 여기 오는 것은 카드도 못 데려간 히트뿐이다.
2. **수명 장부 판정이 예산보다 먼저다** — 같은 수명에 이미 실린 산문은 다시 안 싣고
   (키 = **내용 주소**), 그 자리엔 덮인 번호만 남는다. 뒤에 서면 «안 실었는데 잔액은
   줄어든» 자리가 되어 아낀 몫이 뒤 순위에 안 돌아간다.
3. **신선한 것만 실린다** — 캐시 항의 내용 주소가 지금의 검색 가능 현행에서 다시 센
   주소와 어긋나면 그 항은 없는 셈이고, 그 자리는 **수요**가 된다(저장된 신선 표식이
   없다).
4. **편 단위 탐욕** — 한 편은 통째로 들어가거나 통째로 빠진다. 반쪽 산문은 «이
   묶음은 여기까지»라는 거짓이다(카드의 반쪽 금지와 같은 결). 안 들어간 편은
   건너뛰고 다음 편으로 간다 — 여기서 멈추면 앞이 컸다는 이유로 뒤가 다 사라진다.

★**이 층은 거절을 낳지 않는다**: 캐시가 없는 것도 예산이 모자란 것도 병이 아니라
해상도의 선택이고, 못 실은 자리는 번호 행이 그대로 받는다(설계 «부재 = 해상도 강하»).

★**수요는 «없는 것»에만 남긴다**(설계 «압축기는 그 목록만 채운다»): 캐시가 없거나
낡은 묶음만 수요가 된다. 신선한데 예산에 못 든 편은 채울 것이 이미 있으므로 수요가
아니다 — 그 자리에 수요를 남기면 압축기가 같은 산문을 다시 낳는다(구현이 만난 갈림 ·
문면의 «응답 꼬리에 선 묶음»을 «채울 것이 있는 묶음»으로 좁혀 읽었다).

★**항목 장부에는 아무것도 안 적는다**(설계 «산문은 항목 장부에는 안 적힘»): 산문은
본문이 아니므로 그 항목의 전문을 준 것이 되지 않는다. 무는 장부는 **산문 키의 것**
하나뿐이다.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Protocol, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.map_bundle import MapBundle, first_level_bundles
from lncontext.body.map_prose import MapProse
from lncontext.maps.map_cache_entry import MapCacheEntry
from lncontext.maps.map_demand_entry import MapDemandEntry
from lncontext.maps.map_demand_file import MapDemandFile

logger = logging.getLogger(__name__)


class MapCacheReader(Protocol):
    """산문 캐시의 읽기 한 문 — 저장소 옆 파일(:class:`~lncontext.maps.map_cache_file.MapCacheFile`)이거나, 봉인
    배치면 저장소 안의 봉인 레코드다. 둘 다 bundle_key → 현행 한 편을 답한다."""

    def load(self) -> Dict[str, MapCacheEntry]: ...


class MapLedger(Protocol):
    """더 긴 수명의 **산문 장부** — 항목 장부와 분리된 한 벌.

    :class:`~lncontextservice.surface.delivered_bodies.DeliveredBodies` 가 이것을
    만족한다. 이름으로만 받는 이유는 층 때문이다 — 본체가 표면 타입을 알면 방향이
    뒤집힌다(항목 장부의 ``LifetimeLedger`` 와 같은 규율).
    """

    def remembers_map(self, address: str) -> bool: ...

    def record_map(self, address: str) -> None: ...


class MapProseLayer:
    """꼬리 히트들 → 지도 몇 편(예산 안에서) + 못 채운 자리의 수요."""

    def __init__(
        self,
        ctx: BodyContext,
        cache: MapCacheReader,
        demand: MapDemandFile,
        total: int,
        ledger: Optional[MapLedger] = None,
    ) -> None:
        """*total* 은 이 응답의 **산문 글자 총량**이고 기본값이 없다.

        전문·카드와 **독립인 별도 자리표**다 — 한 지갑을 쓰면 산문 층의
        크기가 앞 층의 씀씀이에 따라 흔들려 같은 꼬리가 답마다 다른 해상도로
        나온다. 0이면 이 층이 아예 없다(수요도 안 남긴다 — 안 쓰기로 한 해상도의
        수요를 압축기에 흘리면 낳는 일이 소비 없이 돈다).

        *ledger* 를 안 주면 이 층은 «이번 수명»을 모른다 — 끄는 인자가 아니라
        장부가 없는 무대(단발 조립·시험)의 정상 형태다.
        """
        self._ctx = ctx
        self._cache = cache
        self._demand = demand
        self._total = int(total)
        self._ledger = ledger

    def build(self, tail: Sequence[ConfrontationHit]) -> Tuple[MapProse, ...]:
        """*tail* (순위순 · 카드도 못 데려간 히트) → 지도 편들."""
        if self._total <= 0 or not tail:
            return ()
        bundles = self._ranked(tail)
        if not bundles:
            return ()
        cached = self._cache.load()
        prose: List[MapProse] = []
        spent = 0
        skipped = 0
        wanted = 0
        for bundle in bundles:
            entry = cached.get(bundle.key)
            if entry is None or entry.content_address != bundle.content_address:
                # 캐시가 없거나 낡았다 — 이 자리가 곧 수요다.
                wanted += 1
                self._demand.append(
                    MapDemandEntry(
                        bundle_key=bundle.key,
                        parent_no=bundle.parent_no,
                        member_nos=bundle.numbers(),
                        content_address=bundle.content_address,
                    )
                )
                continue
            if self._given_before(entry.content_address):
                # 접힌 자리엔 덮인 번호만 — 문면이 없으니 예산도 안 먹는다.
                prose.append(self._prose(bundle, ""))
                continue
            if spent + entry.size() > self._total:
                skipped += 1
                continue
            prose.append(self._prose(bundle, entry.prose))
            spent += entry.size()
            if self._ledger is not None:
                self._ledger.record_map(entry.content_address)
        logger.debug(
            "map prose — %d tail hits -> %d bundles (%d carried · "
            "%d/%d characters · %d skipped · %d wanted)",
            len(tail),
            len(bundles),
            len(prose),
            spent,
            self._total,
            skipped,
            wanted,
        )
        return tuple(prose)

    # ------------------------------------------------------------------ 내부

    def _ranked(
        self, tail: Sequence[ConfrontationHit]
    ) -> Tuple[MapBundle, ...]:
        """꼬리 히트 → 묶음들. 차례는 **각 묶음이 처음 열린 자리**(=최고 순위)다.

        묶음을 못 찾은 히트(사다리가 노드를 안 낳은 자리 — 형제가 하나뿐인 부모)는
        지도의 대상이 아니다: 그 문면은 이미 원자 그대로라 노드가 더하는 정보가
        0이다.
        """
        by_member: Dict[int, MapBundle] = {}
        for bundle in first_level_bundles(self._ctx):
            for item_no in bundle.numbers():
                by_member[item_no] = bundle
        ordered: List[MapBundle] = []
        taken: set[str] = set()
        for hit in tail:
            found = by_member.get(hit.item_no)
            if found is None:
                logger.debug(
                    "map prose — node %d is in no level-1 bundle "
                    "(it has a single sibling)",
                    hit.item_no,
                )
                continue
            if found.key in taken:
                continue
            taken.add(found.key)
            ordered.append(found)
        return tuple(ordered)

    def _given_before(self, address: str) -> bool:
        """이 산문을 이번 수명에 이미 실었는가 — **예산 앞에** 서는 판정."""
        if self._ledger is None:
            return False
        return self._ledger.remembers_map(address)

    @staticmethod
    def _prose(bundle: MapBundle, text: str) -> MapProse:
        return MapProse(
            bundle_key=bundle.key,
            content_address=bundle.content_address,
            numbers=bundle.numbers(),
            text=text,
        )
