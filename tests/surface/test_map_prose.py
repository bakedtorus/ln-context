"""지도 산문이 응답에 실린다 — 표면 e2e.

과녁 일곱:

- **캐시가 없으면 응답의 꼴이 그대로다** — 산문 칸 자체가 없고(회귀), 그 자리는
  저장소 옆의 **수요 파일**이 받는다.
- **신선한 편은 실리고 그 번호는 히트 줄에서 빠진다** — 그래도 ``numbers`` 는 전량이다.
- **차례는 카드 뒤다** — 카드가 데려간 자리는 산문의 대상이 아니다.
- **예약 대면도 같은 벌을 쓴다** — 두 문의 답이 갈리지 않는다.
- **같은 수명에 두 번 안 실린다** — 접힌 편은 번호만 남는다.
- **항목 장부는 오염되지 않는다** — 산문이 실렸다고 그 항목의 전문을 준 것이 아니다.
- **압축은 산문 장부도 비운다** — 접힌 것이 다시 실린다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from surface_stage import CONCEPT, STRUCTURE, SurfaceStage, stage_settings

from lncontext.body.body_assembly import attach_body_context
from lncontext.body.map_bundle import MapBundle, first_level_bundles
from lncontext.body.number_ranges import unfolded
from lncontext.maps.map_cache_entry import MapCacheEntry
from lncontext.maps.map_cache_file import MapCacheFile
from lncontext.maps.map_demand_file import MapDemandFile
from lncontextservice.surface.compaction_mark import CompactionMark

# 형제 셋이 다 못 실릴 만큼 좁은 전문 예산 — 꼬리를 실제로 만든다(카드 시험과 같은 결).
_WHOLE = 300
_BODY = "가" * _WHOLE
_PROSE = "이 묶음의 안내판 산문"


class _무대:
    """실 조립 하나 + 캐시·수요 파일에 손을 얹는 잔손."""

    def __init__(
        self, tmp_path: Path, map_total: int, card_total: int = 0
    ) -> None:
        self.database = str(tmp_path / "vault.sqlite3")
        self.stage = SurfaceStage(
            self.database,
            settings=stage_settings(
                quote_per_hit=120,
                quote_total=120,
                card_total=card_total,
                map_total=map_total,
            ),
        )
        generation = self.stage.generation()
        self.concept = self.stage.number_of("컨셉 하나", CONCEPT, generation)
        # 초안은 하위 concept 아래에서 연다 — 같은 concept 아래면 구조 형제가 형제 칸으로
        # 가 지도 산문을 지나지 않는다. 세대 아래에 두면 묶음이 하나 더 선다.
        self.elsewhere = self.stage.number_of("하위 컨셉", CONCEPT, self.concept)
        self.members = [
            self.stage.number_of(f"구조 {order}", STRUCTURE, self.concept, body=_BODY)
            for order in range(3)
        ]
        self.cache = MapCacheFile.beside(self.database)
        self.demand = MapDemandFile.beside(self.database)
        # 무대를 세우는 등록 하나하나가 이미 대면을 한 벌씩 돌아 장부·수요를
        # 채운다(그것이 그 기능이다). 이 시험의 과녁은 그 다음 부름이라 둘 다
        # 출발선으로 되돌린다.
        CompactionMark.beside(self.database).stamp(9_999.0)
        self.stage.declare()  # 새 문맥은 역할을 다시 선언한다
        self._clear_demand()

    def _clear_demand(self) -> None:
        path = self.demand.path_text()
        assert path is not None
        Path(path).unlink(missing_ok=True)

    def close(self) -> None:
        self.stage.close()

    def bundle(self) -> MapBundle:
        """지금의 층 1 묶음 하나 — 구조 형제 셋이 든 그것."""
        ctx = attach_body_context(self.database)
        try:
            for one in first_level_bundles(ctx):
                if set(self.members) <= set(one.numbers()):
                    return one
        finally:
            ctx.rollback()
        raise AssertionError("구조 형제 묶음이 안 섰다")

    def lay(self, prose: str = _PROSE) -> MapBundle:
        found = self.bundle()
        self.cache.replace(
            MapCacheEntry(
                bundle_key=found.key,
                parent_no=found.parent_no,
                member_nos=found.numbers(),
                content_address=found.content_address,
                prose=prose,
            )
        )
        return found

    def recall(self) -> Dict[str, Any]:
        answer = self.stage.read.retrieve_nodes({"query_text": "구조 본문"})
        assert answer["ok"], answer
        result = answer["result"]
        assert isinstance(result, dict)
        return result

    def reserve(self) -> Dict[str, Any]:
        answer = self.stage.draft("새 구조", STRUCTURE, self.elsewhere)
        assert answer["ok"], answer
        seen = answer["result"]["similarity_report"]
        assert isinstance(seen, dict)
        return seen


def _maps(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    found = result.get("signposts", [])
    assert isinstance(found, list)
    return found


def _hit_numbers(result: Dict[str, Any]) -> List[int]:
    return [hit["node_no"] for hit in result.get("similar_nodes", [])]


# ------------------------------------------------------------------ 캐시 부재


def test_without_a_cache_the_answer_keeps_its_shape_and_leaves_a_demand(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path, map_total=2_000)
    try:
        result = 무대.recall()

        assert "signposts" not in result  # 산문 이전의 응답 꼴 그대로(회귀).
        수요 = 무대.demand.load()
        assert [one.bundle_key for one in 수요] == [무대.bundle().key]
    finally:
        무대.close()


def test_a_zero_total_stands_no_layer_and_writes_no_demand(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path, map_total=0)
    try:
        result = 무대.recall()

        assert "signposts" not in result
        assert not 무대.demand.exists()
    finally:
        무대.close()


# ------------------------------------------------------------------ 실림


def test_a_fresh_prose_is_carried_and_its_numbers_leave_the_hit_rows(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path, map_total=2_000)
    try:
        묶음 = 무대.lay()

        result = 무대.recall()

        assert [one["text"] for one in _maps(result)] == [_PROSE]
        assert _maps(result)[0]["node_nos"] == list(묶음.numbers())
        # 산문이 말한 자리는 본문 없는 히트 줄을 세우지 않는다 — 본문을 실은 히트만 줄로 남는다
        # (조립이 그 본문을 수명 장부에 적었으므로 빼면 준 적 없는 것이 접힌다).
        inside = [hit for hit in result.get("similar_nodes", []) if hit["node_no"] in set(묶음.numbers())]
        assert all(hit.get("body_text") for hit in inside), inside
        assert set(묶음.numbers()) - {hit["node_no"] for hit in inside}   # 산문만 실린 자리가 있다
        assert set(무대.members) <= set(result["node_nos"])
    finally:
        무대.close()


def test_the_cards_come_first_and_the_maps_take_only_what_is_left(
    tmp_path: Path,
) -> None:
    """해상도의 사다리 — 전문 → 카드 → 산문 → 번호."""
    무대 = _무대(tmp_path, map_total=2_000, card_total=2_000)
    try:
        무대.lay()

        result = 무대.recall()

        assert result["nodes_by_parent"]
        assert "signposts" not in result  # 카드가 다 데려가면 산문의 대상이 없다.
    finally:
        무대.close()


def test_the_reservation_confrontation_carries_the_same_layer(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path, map_total=2_000)
    try:
        무대.lay()

        seen = 무대.reserve()

        assert [one["text"] for one in _maps(seen)] == [_PROSE]
    finally:
        무대.close()


# ------------------------------------------------------------------ 수명 장부


def test_the_same_prose_is_not_carried_twice_in_one_lifetime(
    tmp_path: Path,
) -> None:
    무대 = _무대(tmp_path, map_total=2_000)
    try:
        묶음 = 무대.lay()
        무대.recall()

        result = 무대.recall()

        접힌편 = _maps(result)
        assert 접힌편 and "text" not in 접힌편[0]
        assert 접힌편[0]["node_nos"] == list(묶음.numbers())
    finally:
        무대.close()


def test_a_carried_prose_does_not_write_the_item_ledger(
    tmp_path: Path,
) -> None:
    """산문은 본문이 아니다 — 산문으로만 실린 항목은 본문을 준 적이 없으므로 접힘도 없다.

    히트로 본문(잘린 앞부분 포함)이 실린 구성원은 준 것이라 다음 부름에서 접힌다.
    """
    무대 = _무대(tmp_path, map_total=2_000)
    try:
        무대.lay()
        first = 무대.recall()
        본문을_받은 = {hit["node_no"] for hit in first.get("similar_nodes", []) if hit.get("body_text")}
        산문만 = set(무대.members) - 본문을_받은
        assert 산문만, first  # 산문으로만 실린 구성원이 있어야 시험이 무언가를 잰다

        result = 무대.recall()

        접힌번호 = set(unfolded(result.get("already_shown_nos", "")))
        assert 접힌번호 & 산문만 == set()
        assert 접힌번호 & set(무대.members) <= 본문을_받은
    finally:
        무대.close()


def test_compaction_empties_the_prose_ledger_too(tmp_path: Path) -> None:
    무대 = _무대(tmp_path, map_total=2_000)
    try:
        무대.lay()
        무대.recall()
        CompactionMark.beside(무대.database).stamp(20_000.0)

        result = 무대.recall()

        assert [one["text"] for one in _maps(result)] == [_PROSE]
    finally:
        무대.close()
