"""지도 산문 층의 공개 계약 — 카드 뒤·번호 앞.

과녁 여덟:

- **캐시가 없으면 층이 안 선다** — 응답의 꼴은 그대로이고, 그 자리는 **수요**가 된다.
- **신선한 것만 실린다** — 내용 주소가 어긋난 항은 없는 셈이고, 역시 수요가 된다.
- **편 단위 탐욕** — 통째로 들어가거나 통째로 빠진다. 앞이 커도 뒤가 작으면 실린다.
- **총량 0이면 층도 수요도 없다** — 안 쓰기로 한 해상도의 수요는 소비가 없다.
- **같은 수명에 두 번 안 실린다** — 접힌 자리엔 덮인 번호만 남는다.
- **신선한데 예산에 못 든 편은 수요가 아니다** — 채울 것이 이미 있다.
- **묶음 없는 히트는 지도의 대상이 아니다** — 형제가 하나뿐이면 노드가 안 난다.
- **수요는 지금의 주소를 문다** — 압축기가 «무엇을 낳아야 하는가»를 그 줄에서 안다.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from write_stage import CONCEPT, STRUCTURE, WriteStage

from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.interface_text import ORIGIN_VECTOR
from lncontext.body.map_bundle import MapBundle, first_level_bundles
from lncontext.body.map_prose_layer import MapProseLayer
from lncontext.maps.map_cache_entry import MapCacheEntry
from lncontext.maps.map_cache_file import MapCacheFile
from lncontext.maps.map_demand_file import MapDemandFile


class _산문장부:
    """산문 장부의 자리 — 적힌 내용 주소를 그대로 보여 주는 시험용 한 벌."""

    def __init__(self) -> None:
        self.적힌것: List[str] = []

    def remembers_map(self, address: str) -> bool:
        return address in self.적힌것

    def record_map(self, address: str) -> None:
        self.적힌것.append(address)


class _무대:
    """묶음이 실제로 서는 최소 트리 + 캐시·수요 파일 한 벌."""

    def __init__(self, tmp_path: Path, siblings: int = 3) -> None:
        self.stage = WriteStage()
        generation = self.stage.generation()
        self.concept = self.stage.plant("컨셉 하나", CONCEPT, generation)
        self.members = tuple(
            self.stage.plant(f"구조 {order}", STRUCTURE, self.concept)
            for order in range(siblings)
        )
        self.cache = MapCacheFile(tmp_path / "map_cache.jsonl")
        self.demand = MapDemandFile(tmp_path / "map_demand.jsonl")

    def bundles(self) -> Tuple[MapBundle, ...]:
        return first_level_bundles(self.stage.ctx)

    def bundle_of(self, item_no: int) -> MapBundle:
        for bundle in self.bundles():
            if item_no in bundle.numbers():
                return bundle
        raise AssertionError(f"항목 {item_no}이 층 1 묶음에 없다")

    def hits(self, *numbers: int) -> Tuple[ConfrontationHit, ...]:
        projection = self.stage.ctx.projection()
        built: List[ConfrontationHit] = []
        for number in numbers:
            current = projection.current_of(number)
            assert current is not None
            built.append(
                ConfrontationHit(
                    item_no=number,
                    gist=current.gist,
                    excerpt=current.body,
                    stage_tag=projection.stage_tag_of(number),
                    current_parent=projection.current_parent_of(number),
                    similarity_ground=ORIGIN_VECTOR,
                )
            )
        return tuple(built)

    def layer(
        self, total: int, ledger: Optional[_산문장부] = None
    ) -> MapProseLayer:
        return MapProseLayer(
            self.stage.ctx,
            self.cache,
            self.demand,
            total=total,
            ledger=ledger,
        )

    def lay(self, bundle: MapBundle, prose: str, address: str = "") -> None:
        self.cache.replace(
            MapCacheEntry(
                bundle_key=bundle.key,
                parent_no=bundle.parent_no,
                member_nos=bundle.numbers(),
                content_address=address or bundle.content_address,
                prose=prose,
            )
        )

    def demanded_keys(self) -> List[str]:
        return [one.bundle_key for one in self.demand.load()]


def _numbers(prose: Sequence[object]) -> List[Tuple[int, ...]]:
    return [one.numbers for one in prose]  # type: ignore[attr-defined]


# ------------------------------------------------------------------ 캐시 부재


def test_without_a_cache_the_layer_is_absent_and_the_place_becomes_demand(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path)
    묶음 = 무대.bundle_of(무대.members[0])

    실린것 = 무대.layer(total=2_000).build(무대.hits(무대.members[0]))

    assert 실린것 == ()
    수요 = 무대.demand.load()
    assert [one.bundle_key for one in 수요] == [묶음.key]
    # 수요는 **지금의 주소**를 문다 — 압축기가 무엇을 낳아야 하는지가 그 줄에 닫힌다.
    assert 수요[0].content_address == 묶음.content_address
    assert 수요[0].member_nos == 묶음.numbers()


def test_a_fresh_entry_is_carried_whole_with_the_numbers_it_covers(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path)
    묶음 = 무대.bundle_of(무대.members[0])
    무대.lay(묶음, "이 묶음의 지도 산문")

    실린것 = 무대.layer(total=2_000).build(무대.hits(무대.members[0]))

    assert [one.text for one in 실린것] == ["이 묶음의 지도 산문"]
    assert 실린것[0].numbers == 묶음.numbers()
    assert 무대.demanded_keys() == []  # 채울 것이 없으면 수요도 없다.


def test_a_stale_entry_is_ignored_and_becomes_demand_at_the_current_address(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path)
    묶음 = 무대.bundle_of(무대.members[0])
    무대.lay(묶음, "낡은 산문", address="옛 주소")

    실린것 = 무대.layer(total=2_000).build(무대.hits(무대.members[0]))

    assert 실린것 == ()
    수요 = 무대.demand.load()
    assert [one.content_address for one in 수요] == [묶음.content_address]


# ------------------------------------------------------------------ 예산


def test_a_prose_that_does_not_fit_is_skipped_whole_and_the_next_still_fits(
    tmp_path: Path,
) -> None:
    """반쪽 산문은 «이 묶음은 여기까지»라는 거짓이다 — 건너뛰고 다음으로 간다."""
    무대 = _무대(tmp_path)
    다른컨셉 = 무대.stage.plant("컨셉 둘", CONCEPT, 무대.stage.generation())
    작은쪽 = tuple(
        무대.stage.plant(f"구조 둘의 {order}", STRUCTURE, 다른컨셉)
        for order in range(2)
    )
    큰묶음 = 무대.bundle_of(무대.members[0])
    작은묶음 = 무대.bundle_of(작은쪽[0])
    무대.lay(큰묶음, "가" * 400)
    무대.lay(작은묶음, "나" * 50)

    실린것 = 무대.layer(total=100).build(
        무대.hits(무대.members[0], 작은쪽[0])
    )

    assert [one.text for one in 실린것] == ["나" * 50]
    # 신선한데 예산에 못 든 편은 **수요가 아니다** — 채울 것이 이미 있다.
    assert 무대.demanded_keys() == []


def test_a_zero_total_stands_no_layer_and_leaves_no_demand(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path)

    실린것 = 무대.layer(total=0).build(무대.hits(무대.members[0]))

    assert 실린것 == ()
    assert not 무대.demand.exists()


# ------------------------------------------------------------------ 수명 장부


def test_the_same_prose_is_not_carried_twice_in_one_lifetime(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path)
    묶음 = 무대.bundle_of(무대.members[0])
    무대.lay(묶음, "이 묶음의 지도 산문")
    장부 = _산문장부()
    층 = 무대.layer(total=2_000, ledger=장부)

    처음 = 층.build(무대.hits(무대.members[0]))
    다시 = 층.build(무대.hits(무대.members[0]))

    assert 처음[0].text == "이 묶음의 지도 산문"
    assert 장부.적힌것 == [묶음.content_address]
    # 접힌 자리엔 **덮인 번호만** 남는다 — 문면은 비고 번호는 그대로다.
    assert 다시[0].is_folded()
    assert 다시[0].numbers == 묶음.numbers()


def test_a_folded_prose_costs_no_budget(tmp_path: Path) -> None:
    """접힌 편은 먹을 문면이 없다 — 잔액은 뒤 순위로 흐른다."""
    무대 = _무대(tmp_path)
    묶음 = 무대.bundle_of(무대.members[0])
    무대.lay(묶음, "가" * 300)
    장부 = _산문장부()
    장부.record_map(묶음.content_address)

    실린것 = 무대.layer(total=10, ledger=장부).build(
        무대.hits(무대.members[0])
    )

    assert 실린것[0].is_folded()
    assert 실린것[0].size() == 0


def test_without_a_ledger_the_layer_does_not_know_this_lifetime(
    tmp_path: Path,
) -> None:
    """회귀 — 장부를 안 주면 접힘이 없다(단발 조립·시험의 정상 형태)."""
    무대 = _무대(tmp_path)
    무대.lay(무대.bundle_of(무대.members[0]), "지도 산문")
    층 = 무대.layer(total=2_000)

    처음 = 층.build(무대.hits(무대.members[0]))
    다시 = 층.build(무대.hits(무대.members[0]))

    assert 처음 == 다시
    assert not 다시[0].is_folded()


# ------------------------------------------------------------------ 묶음 부재


def test_a_hit_with_no_bundle_is_not_a_map_and_not_a_demand(
    tmp_path: Path,
) -> None:
    """형제가 하나뿐인 부모는 노드를 안 낳는다 — 지도가 더할 정보가 0이다."""
    무대 = _무대(tmp_path, siblings=1)

    실린것 = 무대.layer(total=2_000).build(무대.hits(무대.members[0]))

    assert 실린것 == ()
    assert not 무대.demand.exists()


def test_one_bundle_stands_once_however_many_of_its_members_hit(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path)
    무대.lay(무대.bundle_of(무대.members[0]), "지도 산문")

    실린것 = 무대.layer(total=2_000).build(무대.hits(*무대.members))

    assert len(실린것) == 1
    assert _numbers(실린것) == [무대.bundle_of(무대.members[0]).numbers()]
