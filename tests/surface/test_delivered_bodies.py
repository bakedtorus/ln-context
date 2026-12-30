"""본문 장부 — «이번 수명에 이미 건넨 것»은 다시 싣지 않는다.

세 층을 나눠 문다:

1. **장부·표식 단위** — 키가 (번호, 판 서수)인가·압축 표식을 어떻게 읽는가.
2. **표면 e2e(대면)** — 대면 응답에서 실제로 본문이 빠지는가, 그리고 **빠진 몫이
   뒤 히트에게 돌아가는가**(아끼는 것이 목적의 절반이다).
3. **표면 e2e(검색)** — 내용을 내보내는 문은 둘이다: 검색이 준 전문은 대면에서
   접히고 대면이 준 전문은 검색에서 접힌다. **번호로 여는 문(핀포인트)만 밖에
   남는다** — 접힘의 사유가 가리키는 회수 문이라 거기까지 접으면 안내가 막다른
   길이 된다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest
from surface_stage import (
    CONCEPT,
    STRUCTURE,
    SurfaceStage,
    index_nos,
    one_notice,
    stage_settings,
)

from lncontext.body.number_ranges import unfolded
from lncontext.body.response_bodies import ResponseBodies
from lncontextservice.hooks import session_start
from lncontext.interface_text import (
    BODY_PREFIX,
    BODY_SHOWN_IN_THIS_RESPONSE,
    BODY_SHOWN_THIS_LIFETIME,
    BODY_WHOLE,
    NOTICE_CONTEXT_EPOCH_CLEARED,
)
from lncontextservice.surface.compaction_mark import (
    COMPACTION_MARK_NAME,
    CompactionMark,
)
from lncontextservice.surface.delivered_bodies import DeliveredBodies

# ------------------------------------------------------------------ 잔손


def _hits(answer: Dict[str, Any]) -> List[Dict[str, Any]]:
    """표기된 히트들 — **전부 접히면 키가 없다**(빈 값은 싣지 않는다 · [57])."""
    assert answer["ok"], answer
    hits = answer["result"]["similarity_report"].get("similar_nodes", [])
    assert isinstance(hits, list)
    return hits


def _hit(answer: Dict[str, Any], item_no: int) -> Dict[str, Any]:
    for hit in _hits(answer):
        if hit["node_no"] == item_no:
            return hit
    raise AssertionError(f"히트 {item_no}이 대면에 없다: {_hits(answer)}")


def _already(answer: Dict[str, Any]) -> List[int]:
    """이번 수명에 이미 제시해 **줄을 세우지 않은** 번호들.

    실리는 꼴은 node 인덱스 배열(«3o»·«5v»)이다.
    """
    confrontation = answer["result"]["similarity_report"]
    return index_nos(confrontation.get("already_shown_nos", []))


def _found(answer: Dict[str, Any]) -> List[Dict[str, Any]]:
    """검색이 표기한 히트들 — 대면과 같은 규율로 **전부 접히면 키가 없다**."""
    assert answer["ok"], answer
    hits = answer["result"].get("similar_nodes", [])
    assert isinstance(hits, list)
    return hits


def _found_one(answer: Dict[str, Any], item_no: int) -> Dict[str, Any]:
    for hit in _found(answer):
        if hit["node_no"] == item_no:
            return hit
    raise AssertionError(f"히트 {item_no}이 검색에 없다: {_found(answer)}")


def _found_already(answer: Dict[str, Any]) -> List[int]:
    """검색 봉투의 접힌 번호들 — 대면 봉투와 같은 칸이다. recall은 아직 범위로 접힌 한 줄을
    싣는다(다른 표면은 손댈 때 node 인덱스로 옮긴다)."""
    assert answer["ok"], answer
    text = answer["result"].get("already_shown_nos", "")
    assert isinstance(text, str)
    return list(unfolded(text))


def _presented(answer: Dict[str, Any]) -> List[int]:
    """제시된 번호 전량 — **관계가 답한다**.

    제시 전량 = 히트의 번호 ∪ 접힌 번호. 합집합이라 계산되므로 응답은 둘만
    싣고, 셋째를 따로 두지 않는다.
    """
    return [hit["node_no"] for hit in _hits(answer)] + _already(answer)


# --------------------------------------------------------------- 장부 단위


def test_처음_물으면_안_건넨_것이다() -> None:
    ledger = DeliveredBodies()
    assert not ledger.remembers(41, 1)


def test_적으면_건넨_것이_된다() -> None:
    ledger = DeliveredBodies()
    ledger.record(41, 1)
    assert ledger.remembers(41, 1)
    assert ledger.size() == 1


def test_판이_다르면_다시_건네야_한다() -> None:
    """키는 번호가 아니라 (번호, 판 서수)다 — 새 판은 새로 볼 값이 있다."""
    ledger = DeliveredBodies()
    ledger.record(41, 1)
    assert not ledger.remembers(41, 2)


def test_같은_번호의_새_판은_옛_표식을_덮는다() -> None:
    ledger = DeliveredBodies()
    ledger.record(41, 1)
    ledger.record(41, 2)
    assert ledger.size() == 1
    assert not ledger.remembers(41, 1)
    assert ledger.remembers(41, 2)


def test_비우면_건수를_돌려준다() -> None:
    ledger = DeliveredBodies()
    ledger.record(41, 1)
    ledger.record(42, 1)
    assert ledger.forget_all("시험") == 2
    assert ledger.size() == 0


def test_생략_사유는_상태_토큰과_좌표로_선다() -> None:
    """조용한 빈 본문 금지 — 왜 비었고 **그 글이 어디 있는가**가 값으로 선다.

    옛 ``DeliveredBodies.note`` 는 그 둘을 한 줄의 산문으로 지었고(설계에서
    걷혔다), 같은 사실을 이제 탑재 상태 토큰과 좌표 둘(실어 준 항목 번호·판
    서수)이 나른다. 회수 문의 이름은 도구 설명의 자리로 갔고, 그 문이 실제로
    전문을 돌려준다는 것은 아래 핀포인트 시험이 잰다.
    """
    within = ResponseBodies()
    within.record(41, 1, carrier=745, whole_chars=400)

    here = within.carriage(41, 1)
    assert here.state() == BODY_SHOWN_IN_THIS_RESPONSE
    assert here.carrier_no() == 745      # 옛 문장의 «745»가 이 칸이다
    assert here.revision_ordinal() == 1
    assert here.text() == ""             # 글은 그 자리에 이미 있다

    # 이 응답이 아니라 **수명**이 접은 자리는 실어 준 번호가 없다 — 그 글은 이
    # 응답 안에 없어서다. 크기를 모르는 것도 같은 이유다.
    elsewhere = within.carriage(42, 1)
    assert elsewhere.state() == BODY_SHOWN_THIS_LIFETIME
    assert elsewhere.carrier_no() is None
    assert elsewhere.chars_total() is None     # 미상은 0이 아니다


# ------------------------------------------------------------- 압축 표식


def test_표식이_없으면_장부는_조용하다(tmp_path: Path) -> None:
    mark = CompactionMark.beside(str(tmp_path / "vault.sqlite3"))
    ledger = DeliveredBodies(mark)
    ledger.record(41, 1)
    assert ledger.refreshed() == ()
    assert ledger.remembers(41, 1)


def test_메모리_저장소면_표식의_자리가_없다() -> None:
    mark = CompactionMark.beside(":memory:")
    assert mark.path_text() is None
    assert mark.stamped_at() is None
    assert mark.stamp(1_000.0) is False


def test_압축이_찍히면_장부를_비우고_고지한다(tmp_path: Path) -> None:
    database = str(tmp_path / "vault.sqlite3")
    mark = CompactionMark.beside(database)
    ledger = DeliveredBodies(mark)
    ledger.record(41, 1)

    assert mark.stamp(2_000.0, trigger="manual") is True
    notices = ledger.refreshed()

    assert len(notices) == 1
    # 「장부에서 본문 N건을 걷었다」는 종류 한 칸과 그 계수다.
    assert notices[0].kind == NOTICE_CONTEXT_EPOCH_CLEARED
    assert notices[0].value("bodies_dropped") == 1
    assert not ledger.remembers(41, 1)


def test_같은_압축을_두_번_읽지_않는다(tmp_path: Path) -> None:
    """표식은 지우지 않는다 — 소비 대신 «내가 본 것보다 새로운가»로 읽는다."""
    database = str(tmp_path / "vault.sqlite3")
    mark = CompactionMark.beside(database)
    ledger = DeliveredBodies(mark)
    ledger.record(41, 1)
    mark.stamp(2_000.0)

    assert ledger.refreshed() != ()
    ledger.record(41, 1)
    assert ledger.refreshed() == ()
    assert ledger.remembers(41, 1)


def test_기동_이전의_표식은_신호가_아니다(tmp_path: Path) -> None:
    """비울 장부가 없던 때의 압축은 이번 수명에 아무 뜻이 없다."""
    database = str(tmp_path / "vault.sqlite3")
    mark = CompactionMark.beside(database)
    mark.stamp(1_000.0)

    ledger = DeliveredBodies(mark)
    ledger.record(41, 1)

    assert ledger.refreshed() == ()
    assert ledger.remembers(41, 1)


def test_표식이_깨졌으면_압축이_있었던_쪽으로_답한다(tmp_path: Path) -> None:
    """틀릴 방향이 정해진 자리 — 틀려도 전문을 한 번 더 싣는 비용뿐이다."""
    database = tmp_path / "vault.sqlite3"
    (tmp_path / COMPACTION_MARK_NAME).write_text("이건 JSON이 아니다\n", encoding="utf-8")
    mark = CompactionMark.beside(str(database))

    assert mark.stamped_at() is not None


def test_표식의_at_칸이_수가_아니면_못_읽은_것이다(tmp_path: Path) -> None:
    database = tmp_path / "vault.sqlite3"
    (tmp_path / COMPACTION_MARK_NAME).write_text(
        json.dumps({"at": "어제"}), encoding="utf-8"
    )
    mark = CompactionMark.beside(str(database))

    assert mark.stamped_at() is not None


def test_비울_것이_없으면_압축도_고지하지_않는다(tmp_path: Path) -> None:
    """장부가 비어 있으면 알릴 사실이 없다 — 소음을 만들지 않는다."""
    mark = CompactionMark.beside(str(tmp_path / "vault.sqlite3"))
    ledger = DeliveredBodies(mark)
    mark.stamp(2_000.0)

    assert ledger.refreshed() == ()


# ---------------------------------------------------------------- 표면 e2e


def test_같은_형제는_두_번째_대면에서_번호만_남는다(
    stage: SurfaceStage,
) -> None:
    """이미 준 것은 **내용을 표기하지 않는다** — 줄이 아니라 번호로 선다."""
    generation = stage.generation()
    stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
    sibling = stage.number_of("먼저 선 컨셉", CONCEPT, generation)
    stage.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다

    first = stage.draft("첫 물음", CONCEPT, stage.other_generation())
    assert _hit(first, sibling)["body_text"] != ""

    second = stage.draft("둘째 물음", CONCEPT, stage.other_generation())

    assert sibling not in [hit["node_no"] for hit in _hits(second)]
    assert sibling in _already(second)


def test_표기는_빠져도_번호는_전량_나간다(stage: SurfaceStage) -> None:
    """형제 전량 동반의 보증은 번호가 진다 — 조용히 사라지지 않는다."""
    generation = stage.generation()
    stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
    sibling = stage.number_of("자리를 지키는 컨셉", CONCEPT, generation)

    stage.draft("첫 물음", CONCEPT, stage.other_generation())
    second = stage.draft("둘째 물음", CONCEPT, stage.other_generation())

    assert sibling in _presented(second)      # 제시는 됐다.
    assert sibling in _already(second)        # 다만 표기를 안 했을 뿐.
    # 접힘의 총론은 매뉴얼이 나른다 — 응답에는 번호만 선다.
    assert "already_presented_note" not in second["result"]["similarity_report"]


def test_session_start_compact_뒤_reserve의_기실림_목록은_0에서_다시_센다(
    tmp_path: Path,
) -> None:
    """재주입 경계와 reserve ``already_presented`` 장부의 경계가 하나다."""
    root = tmp_path / "project"
    store = root / ".ln_context"
    store.mkdir(parents=True)
    built = SurfaceStage(str(store / "store.sqlite3")).as_session("claude", "S-A", "ctx-a")
    try:
        generation = built.generation()
        built.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
        sibling = built.number_of("자리를 지키는 컨셉", CONCEPT, generation)
        built.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다

        first = built.draft("첫 물음", CONCEPT, built.other_generation())
        assert _hit(first, sibling)["body_text"]
        folded = built.draft("둘째 물음", CONCEPT, built.other_generation())
        assert sibling in _already(folded)

        def compact(session_id: str) -> None:
            session_start.run_hook(
                session_start.HOOK_NAME,
                session_start.handle,
                json.dumps(
                    {
                        "hook_event_name": "SessionStart",
                        "source": "compact",
                        "cwd": str(root),
                        "session_id": session_id,
                    }
                ),
                namespace="claude",
            )

        # 다른 세션의 compact 는 이 문맥의 장부를 건드리지 않는다.
        compact("S-B")
        still = built.draft("남의 압축 뒤 물음", CONCEPT, built.other_generation())
        assert sibling in _already(still)

        compact("S-A")
        refused = built.draft("선언 앞의 물음", CONCEPT, built.other_generation())
        assert refused["ok"] is False  # 새 문맥은 역할을 다시 선언한다
        built.write.declare_roles({"role_names": built.role_names()})
        fresh = built.draft("셋째 물음", CONCEPT, built.other_generation())
        assert sibling not in _already(fresh)
        assert _hit(fresh, sibling)["body_text"]
        # 장부를 비웠다는 사실이 그 왕복에 실린다 — 조용히 리셋되지 않는다.
        cleared = one_notice(refused, NOTICE_CONTEXT_EPOCH_CLEARED)
        assert cleared["bodies_dropped"] >= 1
    finally:
        built.close()


def test_생략된_몫이_뒤_히트에게_돌아간다(tmp_path: Path) -> None:
    """아끼는 것이 목적의 절반이다 — 예산은 안 준 본문만큼 남아야 한다.

    예산을 형제 둘을 다 싣지는 못할 크기로 좁혀 둔다. 첫 대면에서 하나는 전문을
    받고 하나는 굶는데(어느 쪽이 앞인가는 유사 순위가 정하므로 실측으로 가른다),
    둘째 대면에서는 배부른 쪽이 생략되면서 그 몫이 굶은 쪽으로 흘러야 한다.
    """
    whole = 300
    body = "가" * whole
    database = str(tmp_path / "vault.sqlite3")
    stage = SurfaceStage(
        database,
        settings=stage_settings(quote_per_hit=400, quote_total=whole),
    )
    try:
        generation = stage.generation()
        stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
        pair = {
            stage.number_of("앞 형제", CONCEPT, generation, body=body),
            stage.number_of("뒤 형제", CONCEPT, generation, body=body),
        }
        # ★무대를 세우는 등록 하나하나가 이미 대면을 한 벌씩 돌아 장부를 채웠다
        #   (그것이 이 기능이다). 이 시험의 과녁은 «준비»가 아니라 «두 대면
        #   사이»이므로, 압축 표식으로 장부를 비워 출발선을 맞춘다.
        CompactionMark.beside(database).stamp(9_999.0)
        stage.declare()  # 새 문맥은 역할을 다시 선언한다

        opening = stage.draft("첫 물음", CONCEPT, stage.other_generation())
        served = {
            hit["node_no"]: hit.get("body_text", "")
            for hit in _hits(opening)
            if hit["node_no"] in pair and len(hit.get("body_text", "")) >= whole
        }
        starved = {
            hit["node_no"]: hit.get("body_text", "")
            for hit in _hits(opening)
            if hit["node_no"] in pair and len(hit.get("body_text", "")) < whole
        }
        assert served and starved, _hits(opening)  # 예산이 실제로 갈랐다

        again = stage.draft("둘째 물음", CONCEPT, stage.other_generation())
        fed = next(iter(served))
        hungry, before = next(iter(starved.items()))

        assert fed in _already(again)     # 배부른 쪽은 표기가 빠지고
        assert len(_hit(again, hungry)["body_text"]) > len(before)   # 그 몫이 흐른다
    finally:
        stage.close()


def test_잘려_실린_본문도_건넨_것이라_다음_대면에서_접히고_get_nodes는_접지_않는다(tmp_path: Path) -> None:
    """예산에 잘린 히트도 실린 판은 준 것이다 — 다시 실어도 같은 앞부분이다.

    번호로 여는 get_nodes 는 수명 장부를 보지 않아, 접힌 뒤에도 그 node 를 접지 않고 싣는다.
    """
    stage = SurfaceStage(
        str(tmp_path / "vault.sqlite3"),
        settings=stage_settings(quote_per_hit=50, quote_total=50),
    )
    try:
        generation = stage.generation()
        stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
        sibling = stage.number_of(
            "긴 컨셉", CONCEPT, generation, body="나" * 400
        )
        stage.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다

        first = _hit(stage.draft("첫 물음", CONCEPT, stage.other_generation()), sibling)
        assert 0 < len(first["body_text"]) < 400

        assert first["body_state"] == BODY_PREFIX   # 첫 대면은 잘라 실었다

        again = stage.draft("둘째 물음", CONCEPT, stage.other_generation())
        assert sibling in _already(again)            # 같은 앞부분을 다시 싣지 않는다
        assert sibling not in [hit["node_no"] for hit in _hits(again)]

        pinned = stage.read.get_nodes({"node_nos": [sibling]})
        entry = pinned["result"]["entries"][0]["item"]
        assert entry["body_text"] == "나" * 50 and entry["body_state"] == BODY_PREFIX
    finally:
        stage.close()


def test_판이_늘면_다시_전문을_싣는다(stage: SurfaceStage) -> None:
    """재분류 판도 판이다 — 자리가 바뀐 것도 다시 볼 값이 있다."""
    generation = stage.generation()
    stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
    anchor = stage.number_of("자리를 줄 컨셉", CONCEPT, generation)
    moved = stage.number_of("옮겨질 것", CONCEPT, generation)
    # 셋째 물음은 anchor가 아닌 자리에서 연다 — anchor 아래면 옮겨진 것이 형제 칸으로 간다.
    other = stage.number_of("다른 자리 컨셉", CONCEPT, stage.other_generation())

    stage.draft("첫 물음", CONCEPT, stage.other_generation())

    relocated = stage.write.move_leaf_to_other_stage(
        {
            "node_no": moved,
            "new_parent_no": anchor,
            "new_stage_name": STRUCTURE,
            "expected_body_text": "옮겨질 것의 본문",
            "reason_text": "제자리가 밝혀졌다",
            "author_text": "시험",
        }
    )
    assert relocated["ok"], relocated

    after = stage.draft("셋째 물음", STRUCTURE, other)
    assert _hit(after, moved)["body_text"] != ""


# ------------------------------------------------------- 표면 e2e(검색)


def test_검색이_준_것은_곧이은_대면에서_접힌다(stage: SurfaceStage) -> None:
    """검색도 **내용을 내보내는 문**이다 — 그 전문은 다음 대면에 다시 안 실린다."""
    generation = stage.generation()
    stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
    sibling = stage.number_of("먼저 찾아질 컨셉", CONCEPT, generation)
    stage.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다

    found = stage.read.retrieve_nodes({"query_text": "먼저 찾아질 컨셉"})
    assert _found_one(found, sibling)["body_text"] != ""

    after = stage.draft("첫 물음", CONCEPT, stage.other_generation())

    assert sibling not in [hit["node_no"] for hit in _hits(after)]
    assert sibling in _already(after)


def test_대면이_준_것은_곧이은_검색에서_접힌다(stage: SurfaceStage) -> None:
    """반대 방향도 같다 — 두 문이 «이번 수명»을 한 뜻으로 쓴다."""
    generation = stage.generation()
    stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
    sibling = stage.number_of("찾아질 컨셉", CONCEPT, generation)
    stage.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다

    first = stage.draft("첫 물음", CONCEPT, stage.other_generation())
    assert _hit(first, sibling)["body_text"] != ""

    found = stage.read.retrieve_nodes({"query_text": "찾아질 컨셉"})

    assert sibling not in [hit["node_no"] for hit in _found(found)]
    assert sibling in _found_already(found)
    # 표기가 빠져도 번호는 전량 나간다 — 해상도가 «만난 것»을 줄이지 않는다.
    assert sibling in found["result"]["node_nos"]


def test_핀포인트는_회수_문이라_접히지_않는다(stage: SurfaceStage) -> None:
    """번호로 여는 문까지 접으면 접힘 사유의 안내가 막다른 길이 된다."""
    generation = stage.generation()
    stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
    sibling = stage.number_of("찾아질 컨셉", CONCEPT, generation)
    stage.draft("첫 물음", CONCEPT, stage.other_generation())

    folded_away = stage.read.retrieve_nodes({"query_text": "찾아질 컨셉"})
    assert sibling in _found_already(folded_away)   # 검색은 접었다

    pinned = stage.read.get_nodes({"node_nos": [sibling]})

    assert pinned["ok"], pinned
    entry = pinned["result"]["entries"][0]
    assert entry["item"]["body_text"] != ""
    # 접힘의 상태가 아니라 **전문**이다 — 회수 문이 실제로 되돌려 준다.
    assert entry["item"]["body_state"] == BODY_WHOLE


def test_같은_질의를_다시_물으면_접힌_몫이_다음_순위로_간다(
    tmp_path: Path,
) -> None:
    """검색에서도 **장부 판정이 예산보다 먼저**다 — 아낀 몫이 뒤 순위로 흐른다.

    대면의 같은 시험(위)과 짝이다: 형제 둘을 다 싣지는 못할 예산을 주면 첫 판에서
    하나는 전문을 받고 하나는 굶는데, 같은 질의를 다시 물으면 배부른 쪽이 접히고
    그 몫이 굶은 쪽으로 흐른다.
    """
    whole = 300
    body = "가" * whole
    database = str(tmp_path / "vault.sqlite3")
    stage = SurfaceStage(
        database,
        settings=stage_settings(quote_per_hit=400, quote_total=whole),
    )
    try:
        generation = stage.generation()
        stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
        pair = {
            stage.number_of("앞 형제", CONCEPT, generation, body=body),
            stage.number_of("뒤 형제", CONCEPT, generation, body=body),
        }
        # 무대를 세운 등록들이 이미 대면을 돌아 장부를 채웠다 — 출발선을 맞춘다.
        CompactionMark.beside(database).stamp(9_999.0)
        stage.declare()  # 새 문맥은 역할을 다시 선언한다

        opening = stage.read.retrieve_nodes({"query_text": body})
        served = [
            hit["node_no"]
            for hit in _found(opening)
            if hit["node_no"] in pair and len(hit.get("body_text", "")) >= whole
        ]
        starved = {
            hit["node_no"]: hit.get("body_text", "")
            for hit in _found(opening)
            if hit["node_no"] in pair and len(hit.get("body_text", "")) < whole
        }
        assert served and starved, _found(opening)   # 예산이 실제로 갈랐다

        again = stage.read.retrieve_nodes({"query_text": body})
        hungry, before = next(iter(starved.items()))

        assert served[0] in _found_already(again)    # 배부른 쪽은 접히고
        assert len(_found_one(again, hungry)["body_text"]) > len(before)  # 몫이 흐른다
    finally:
        stage.close()


def test_압축이_찍히면_검색도_다시_전문을_싣는다(tmp_path: Path) -> None:
    """장부가 한 벌이라 비우는 것도 한 번이다 — 접힘은 두 문에서 함께 풀린다.

    확인이 검색 진입에도 서야 한다: 읽기만 하는 창에서 압축이 지나가면, 안 그러면
    행위자가 잃은 본문을 «이미 줬다»고 계속 접는다.
    """
    database = str(tmp_path / "vault.sqlite3")
    stage = SurfaceStage(database)
    try:
        generation = stage.generation()
        stage.other_generation()  # 심기 전에 세운다 — 세울 때의 대면이 심은 것을 건네지 않게
        sibling = stage.number_of("찾아질 컨셉", CONCEPT, generation)
        stage.draft("첫 물음", CONCEPT, stage.other_generation())

        folded_away = stage.read.retrieve_nodes({"query_text": "찾아질 컨셉"})
        assert sibling in _found_already(folded_away)

        assert CompactionMark.beside(database).stamp(9_999.0) is True
        again = stage.read.retrieve_nodes({"query_text": "찾아질 컨셉"})

        assert _found_one(again, sibling)["body_text"] != ""
        cleared = one_notice(again, NOTICE_CONTEXT_EPOCH_CLEARED)
        assert cleared["bodies_dropped"] >= 1
    finally:
        stage.close()


@pytest.mark.parametrize("trigger", ["manual", "auto"])
def test_표식은_덮어쓰고_쌓이지_않는다(tmp_path: Path, trigger: str) -> None:
    database = str(tmp_path / "vault.sqlite3")
    mark = CompactionMark.beside(database)
    mark.stamp(1_000.0, trigger=trigger)
    mark.stamp(2_000.0, trigger=trigger)

    text = (tmp_path / COMPACTION_MARK_NAME).read_text(encoding="utf-8")

    assert len(text.strip().splitlines()) == 1
    assert mark.stamped_at() == 2_000.0
