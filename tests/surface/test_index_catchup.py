"""한 저장소에 조립 하나 — 그 조립의 쓰는 문과 읽는 문이 서로의 쓰기를 검색에서 본다.

이 파일의 무대는 원래 **같은 파일 저장소를 문 조립 둘**(형제 한 쌍)이었다. 저장소는 한 프로세스가 소유하고
(``store.lock``) 그 프로세스 안에서도 조립은 하나뿐이라(둘째 조립은
``StoreAlreadyOwnedError`` 로 거절된다) 형제는 이제 설 수 없다. 둘째 조립의 쓰기가 첫 조립의 낱말 색인을 비켜 가던 창
도 그래서 서지 않는다. 쓰는 쪽과 읽는 쪽은 이제 **한 조립의 두 문**이고, 표면 진입의 따라잡기는 판을
폴링하지 않고 색인 복구 뒤의 재생만 한다(``tests/body/test_index_catchup_replay.py``).

여기서 보는 것 넷:

가) 쓰는 문이 눕힌 항목이 **읽는 문과 다른 세대의 대면**에서 정본 후보로 든다.
나) 새 판이 없는 진입은 아무 일도 안 하고, 자기 쓰기를 다시 앉혀도 멱등이라 결과가 같다.
다) **수정 판**(대체)도 같은 길로 들어온다(신규와 갈리지 않는다).
라) ★**설계가 명시한 검증 항목**: 물러난 항목을 **모집단 필터가 거른다** — 편입이 배제를 지지 않는다는 전제의 확인.
그리고 둘째 조립은 거절된다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, Tuple

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
)

from lncontext.store.store_ownership import StoreAlreadyOwnedError


@pytest.fixture()
def pair(tmp_path: Path) -> Iterator[Tuple[SurfaceStage, SurfaceStage]]:
    """쓰는 쪽과 읽는 쪽 — 한 저장소의 조립 하나가 둘을 다 진다."""
    database = str(tmp_path / "vault.sqlite3")
    stage = SurfaceStage(database)
    try:
        yield stage, stage
    finally:
        stage.close()


def test_a_second_assembly_of_the_store_is_refused(tmp_path: Path) -> None:
    database = str(tmp_path / "vault.sqlite3")
    stage = SurfaceStage(database)
    try:
        with pytest.raises(StoreAlreadyOwnedError) as refused:
            SurfaceStage(database)
        assert refused.value.within_process is True
    finally:
        stage.close()


def _recalled(answer: dict) -> Tuple[int, ...]:
    """recall이 **만난** 번호 전량 — 해상도(전문·접힘·카드)와 무관한 축.

    ``hits`` 만 보면 수명 장부가 접은 번호를 «못 찾았다»로 읽게 된다(같은 항목을
    두 번 물으면 둘째 응답은 번호만 낸다) — 이 파일의 과녁은 «색인이 그것을
    보는가»라 해상도가 아니라 만남을 세야 한다.
    """
    assert answer["ok"], answer
    return tuple(answer["result"].get("node_nos", ()))


def _met(opened: dict) -> Tuple[int, ...]:
    """예약 대면이 정본 후보로 만난 번호들 — 이 문맥에 이미 보인 것(``already_shown_nos``)도 만난 것이다.

    쓰는 문과 읽는 문이 한 조립이면 방금 눕힌 항목은 그 문맥의 장부에 이미 보인 것으로 적혀, 대면은 그 본문을
    다시 싣지 않고 번호로만 센다.
    """
    assert opened["ok"], opened
    confrontation = opened["result"]["similarity_report"]
    shown = tuple(int(str(one).rstrip("ovfclt")) for one in confrontation.get("already_shown_nos", ()))
    return tuple(hit["node_no"] for hit in confrontation.get("similar_nodes", ())) + shown


# ── 가) 형제의 신규 항목이 표면 진입에서 든다 ────────────────────────────────

def test_a_siblings_item_enters_this_index_on_surface_entry(
    pair: Tuple[SurfaceStage, SurfaceStage],
) -> None:
    writer, reader = pair
    before = reader.assembly.indexed()
    planted = writer.number_of("고유낱말 알바트로스", CONCEPT)

    # 읽는 문 하나를 지나면 커서가 그 판을 본다 — 조정도 신호도 없다.
    answer = reader.read.retrieve_nodes({"query_text": "고유낱말 알바트로스"})

    assert reader.assembly.indexed() > before
    assert planted in _recalled(answer)


def test_a_write_door_entry_also_moves_the_cursor(
    pair: Tuple[SurfaceStage, SurfaceStage],
) -> None:
    """쓰기 문의 진입에서도 대면이 형제의 것을 본다.

    ★색인이 저장소 옆 파일 한 벌이 된 뒤 형제의 편입은 **이미**
    보인다 — 커서가 미는 것은 그 위의 안전망이고, 이 시험의 과녁은 어느 쪽이든
    «대면이 형제의 항목을 정본 후보로 내미는가»다.
    """
    writer, other = pair
    # 초안은 다른 세대에서 연다 — 같은 세대면 형제 칸(tree)으로 가 색인을 지나지 않는다.
    home = writer.generation()
    elsewhere = other.other_generation()
    before = other.assembly.indexed()
    planted = writer.number_of("고유낱말 알바트로스", CONCEPT, home)

    opened = other.draft("고유낱말 알바트로스 이야기", CONCEPT, elsewhere)
    assert opened["ok"], opened

    assert other.assembly.indexed() > before
    # 대면이 형제의 항목을 정본 후보로 내민다(색인이 그 사이 찼으므로).
    assert planted in _met(opened)


# ── 나) 커서는 본 것 뒤로만 간다 ─────────────────────────────────────────────

def test_an_entry_with_nothing_new_does_no_work(
    pair: Tuple[SurfaceStage, SurfaceStage],
) -> None:
    writer, reader = pair
    writer.number_of("고유낱말 알바트로스", CONCEPT)
    reader.read.retrieve_nodes({"query_text": "무엇"})  # 여기서 커서가 따라잡는다.
    settled = reader.embedder.calls

    reader.read.get_subtree({})
    reader.read.get_changelog_during_period({})

    # 새 판이 없으면 편입도 없다 — 임베더를 한 번도 안 두드린다.
    assert reader.embedder.calls == settled


def test_re_admitting_ones_own_writes_is_idempotent(
    pair: Tuple[SurfaceStage, SurfaceStage],
) -> None:
    """자기 쓰기는 op 안에서 이미 앉았다 — 커서가 한 번 더 앉혀도 결과가 같다."""
    stage, _ = pair
    planted = stage.number_of("고유낱말 알바트로스", CONCEPT)
    counted = stage.assembly.indexed()

    for _ in range(3):
        answer = stage.read.retrieve_nodes({"query_text": "고유낱말 알바트로스"})
        assert planted in _recalled(answer)

    assert stage.assembly.indexed() == counted


# ── 다) 형제의 대체도 같은 길 ────────────────────────────────────────────────

def test_a_siblings_supersession_travels_the_same_path(
    pair: Tuple[SurfaceStage, SurfaceStage],
) -> None:
    """물러난 몸체의 철거와 후계의 편입이 둘 다 이 색인에 든다.

    ★과녁은 표류가 아니라 **커서**다: 형제가 눕힌 색인 변화가 이 프로세스의
    진입에서 그대로 들어오는가.
    """
    settled = "컨셉 하나의 본문 알파 베타 감마 델타 엡실론 제타 에타 세타 요타"
    writer, reader = pair
    concept = writer.number_of("컨셉 하나", CONCEPT, body=settled)
    verdict = writer.verdict_under(
        concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION)
    )
    reader.read.retrieve_nodes({"query_text": "concept"})  # 형제의 것을 먼저 다 본다.

    successor = writer.number_of(
        "컨셉 둘", CONCEPT, body=f"{settled} 고유낱말 알바트로스"
    )
    retired = writer.supersede(concept, successor, verdict)
    assert retired["ok"], retired

    answer = reader.read.retrieve_nodes({"query_text": "고유낱말 알바트로스"})
    assert successor in _recalled(answer)
    assert concept not in _recalled(answer), "물러난 몸체는 모집단 밖이다"


# ── 라) 낡은 잔재는 모집단 필터가 거른다(설계가 명시한 검증 항목) ────────────

def test_the_population_filter_hides_what_this_index_still_holds(
    pair: Tuple[SurfaceStage, SurfaceStage],
) -> None:
    """설계 «편입이 배제를 지지 않는다» — 색인에 남은 자리를 질의가 거른다.

    형제가 물러나게 한 항목이 이 프로세스의 색인에는 **그대로 앉아 있다**(철거
    신호가 오지 않는다). 그런데도 검색이 그것을 히트로 내지 않는 것은 검색 가능
    현행이 **질의마다 계산되기** 때문이다 — 그 전제가 참인지가 이 시험의 과녁이다.
    """
    writer, reader = pair
    concept = writer.number_of("컨셉 C", CONCEPT)
    design = writer.number_of(
        "설계 B 고유낱말 알바트로스", STRUCTURE, concept
    )
    # 형제가 먼저 그 항목을 자기 색인에 들인다.
    assert design in _recalled(
        reader.read.retrieve_nodes({"query_text": "고유낱말 알바트로스"})
    )
    indexed_before = reader.assembly.indexed()

    verdict = writer.verdict_under(design)
    heir = writer.number_of(
        "설계 B′ 고유낱말 알바트로스", STRUCTURE, concept
    )
    retired = writer.supersede(design, heir, verdict)
    assert retired["ok"], retired

    hits = _recalled(reader.read.retrieve_nodes({"query_text": "고유낱말 알바트로스"}))

    # 물러난 자리는 **색인에서 빠지지 않았다** — 이 프로세스는 철거를 안 들었다.
    assert reader.assembly.indexed() >= indexed_before
    # 그런데도 질의는 그것을 안 낸다 — 모집단 필터가 매번 계산해 거른다.
    assert design not in hits
    assert heir in hits
    # 그리고 «없어진 것»이 아니라 «물러난 것»으로 답할 수 있다.
    answered = reader.read.get_nodes({"node_nos": [design]})
    assert answered["ok"], answered
    state = answered["result"]["entries"][0]["item"]["node_state"]
    assert state["superseded_flag"] is True


# ── 곁: 사다리 어휘가 이 파일에서 쓰이는 자리 ────────────────────────────────

def test_a_sibling_chain_is_fully_visible_after_one_entry(
    pair: Tuple[SurfaceStage, SurfaceStage],
) -> None:
    """한 진입이 **커서 뒤 전량**을 본다 — 한 건씩 따라잡지 않는다."""
    writer, reader = pair
    concept = writer.number_of("컨셉 사다리", CONCEPT)
    structure = writer.number_of("구조 사다리", STRUCTURE, concept)
    rungs = writer.ladder(
        structure, (BEHAVIOUR, IMPLEMENTATION, INTEGRATION), prefix="칸"
    )
    writer.number_of("사다리 매듭", REFLECTION, rungs[-1], verdict="done")

    reader.read.retrieve_nodes({"query_text": "사다리"})

    # 형제가 눕힌 여섯을 한 진입에 다 들였다(루트·세대는 모집단 밖·이미 봄).
    assert reader.assembly.indexed() == writer.assembly.indexed()

