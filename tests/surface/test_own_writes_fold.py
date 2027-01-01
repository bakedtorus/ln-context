"""호출자가 써서 확정한 node 는 그 호출자의 컨텍스트에서 이미 건넨 것이다.

무대는 세션 하나에 결속된 연결 문맥이고(:meth:`SurfaceStage.as_session`), 호출자 둘은 그 세션의 메인 에이전트
``claude:S-A`` 와 서브에이전트 ``claude:S-A/agent:b`` 다. 판정 갈래마다 그 갈래가 막는 상황 — 다른 호출자가 연
초안의 그대로 확정, 초안과 확정 사이의 epoch 변경, 거절된 확정, 옮김이 세운 새 판 — 을 시험이 직접 만들고, 그
뒤의 대면이 그 node 를 접는지(번호만) 전문으로 싣는지를 단언한다.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from concept_sentence import concept_verb_parts
from surface_stage import CONCEPT, STRUCTURE, SurfaceStage, index_nos

from lncontext.body.number_ranges import unfolded
from lncontext.interface_text import _TOOL_COMMIT_DRAFT, _TOOL_MODIFY_AND_COMMIT_DRAFT
from lncontextservice.surface.call_attribution import CallerResolution, attributed_as
from lncontextservice.surface.caller_ledgers import CallerEpochs, CallerScopedBodies
from lncontextservice.surface.delivered_bodies import DeliveredBodies
from lncontextservice.surface.session_state import SessionKey, SessionStateFile

MAIN = "claude:S-A"
OTHER = "claude:S-A/agent:b"
SPLIT_BODY = "저장은 파일이다. 읽기는 캐시를 거친다."


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    store = tmp_path / "project" / ".ln_context"
    store.mkdir(parents=True)
    built = SurfaceStage(str(store / "store.sqlite3")).as_session("claude", "S-A", "ctx-a")
    try:
        yield built
    finally:
        built.close()


@contextmanager
def caller(stage: SurfaceStage, key: str) -> Iterator[None]:
    """이 안의 호출은 그 호출자의 것이다 — 들어오며 제 역할을 선언한다."""
    with attributed_as(CallerResolution(caller_key=key)):
        stage.declare()
        yield


def _new_epoch(stage: SurfaceStage) -> None:
    """세션 S-A 의 새 context epoch(compact) — 그 세션의 메인과 서브에이전트 장부가 비워진다."""
    database = stage.assembly.database_path()
    assert database is not None
    state = SessionStateFile.beside(database)
    assert state is not None
    state.announce_epoch(SessionKey("claude", "S-A"), "compact")


def _open(stage: SurfaceStage, summary: str, parent: int) -> int:
    stage.declare()  # 새 문맥은 제 역할을 다시 선언한다
    opened = stage.draft(summary, CONCEPT, parent)
    assert opened["ok"], opened
    return int(opened["result"]["draft_no"])


def _commit_as_is(stage: SurfaceStage, draft_no: int, parent: int) -> Dict[str, Any]:
    return stage.write.commit_draft({"draft_no": draft_no, "parent_no": parent})


def _commit_modified(stage: SurfaceStage, draft_no: int, parent: int, summary: str) -> Dict[str, Any]:
    # concept 의 초안은 그 전용 문으로 고쳐 확정한다.
    return stage.write.modify_and_commit_concept_draft({
        "draft_no": draft_no, "parent_no": parent, "subject_noun_nos": [stage.subject_noun()],
        **concept_verb_parts(summary), "reason_text": f"{summary}의 고친 본문",
        "source_text": "시험 결정",
    })


def _committed(answer: Dict[str, Any]) -> int:
    assert answer["ok"], answer
    return int(answer["result"]["node_no"])


def _meets(stage: SurfaceStage, node_no: int) -> str:
    """다음 대면이 그 node 를 어떻게 싣는가 — ``folded``(번호만), ``whole``(전문), ``absent``."""
    report = stage.draft("다음 물음", CONCEPT, stage.other_generation())["result"]["similarity_report"]
    if node_no in index_nos(report.get("already_shown_nos", [])):
        return "folded"
    for hit in report.get("similar_nodes", []):
        if hit["node_no"] == node_no:
            return "whole" if hit.get("body_text") else "empty"
    return "absent"


def _write_one(stage: SurfaceStage, summary: str, *, modified: bool = False) -> int:
    generation = stage.generation()
    draft_no = _open(stage, summary, generation)
    if modified:
        return _committed(_commit_modified(stage, draft_no, generation, summary))
    return _committed(_commit_as_is(stage, draft_no, generation))


def _prepare(stage: SurfaceStage) -> None:
    """세대 둘을 먼저 세운다 — 다음 대면은 다른 세대 아래에서 열려 쓴 node 를 히트로 만난다."""
    with caller(stage, MAIN):
        stage.generation()
        stage.other_generation()


# --------------------------------------------------------------------- 끝나는 조건 아홉


def test_an_as_is_commit_folds_in_the_same_callers_next_draft(stage: SurfaceStage) -> None:
    _prepare(stage)
    with caller(stage, MAIN):
        node = _write_one(stage, "그대로 확정한 컨셉")
        assert _meets(stage, node) == "folded"


def test_a_modified_commit_folds_too(stage: SurfaceStage) -> None:
    _prepare(stage)
    with caller(stage, MAIN):
        node = _write_one(stage, "고쳐 확정한 컨셉", modified=True)
        assert _meets(stage, node) == "folded"


def test_retrieve_folds_and_get_nodes_answers_in_full(stage: SurfaceStage) -> None:
    _prepare(stage)
    with caller(stage, MAIN):
        node = _write_one(stage, "검색으로 찾을 컨셉")
        found = stage.read.retrieve_nodes({"query_text": "검색으로 찾을 컨셉"})
        opened = stage.read.get_nodes({"node_nos": [node]})

    assert found["ok"], found
    assert node in unfolded(found["result"].get("already_shown_nos", ""))
    assert node not in [hit["node_no"] for hit in found["result"].get("similar_nodes", [])]
    assert opened["ok"], opened
    # concept 의 본문은 그 명세가 렌더한 글이다 — 이유 칸이 적은 본문을 싣는다.
    assert "Reason: 검색으로 찾을 컨셉의 본문" in opened["result"]["entries"][0]["item"]["body_text"]


def test_another_caller_meets_it_in_full(stage: SurfaceStage) -> None:
    _prepare(stage)
    with caller(stage, MAIN):
        node = _write_one(stage, "메인이 쓴 컨셉")
    with caller(stage, OTHER):
        assert _meets(stage, node) == "whole"


def test_after_a_new_epoch_it_is_met_in_full(stage: SurfaceStage) -> None:
    _prepare(stage)
    with caller(stage, MAIN):
        node = _write_one(stage, "압축 전에 쓴 컨셉")
    _new_epoch(stage)
    with caller(stage, MAIN):
        assert _meets(stage, node) == "whole"


def test_an_epoch_between_draft_and_commit_keeps_as_is_out_and_lets_modified_in(stage: SurfaceStage) -> None:
    """초안을 연 컨텍스트가 끝났으면 그 초안의 본문은 이 컨텍스트에 없다 — 고쳐 확정은 본문을 다시 실어 보냈다."""
    _prepare(stage)
    with caller(stage, MAIN):
        generation = stage.generation()
        as_is = _open(stage, "경계 너머 그대로", generation)
        modified = _open(stage, "경계 너머 고침", generation)
    _new_epoch(stage)
    with caller(stage, MAIN):
        kept_out = _committed(_commit_as_is(stage, as_is, generation))
        let_in = _committed(_commit_modified(stage, modified, generation, "경계 너머 고침"))
        assert _meets(stage, kept_out) == "whole"
        assert _meets(stage, let_in) == "folded"


def test_a_move_that_lays_a_new_ordinal_is_met_in_full(stage: SurfaceStage) -> None:
    _prepare(stage)
    with caller(stage, MAIN):
        anchor = _write_one(stage, "자리를 줄 컨셉")
        # 물음의 자리는 옮기기 전에 세운다 — 그 초안의 대면이 옮긴 판을 먼저 건네지 않게.
        elsewhere = _write_one(stage, "다른 자리 컨셉")
        moved = _write_one(stage, "옮겨질 컨셉")
        relocated = stage.write.move_leaf_to_other_stage({
            "node_no": moved, "new_parent_no": anchor, "new_stage_name": STRUCTURE,
            # concept 의 본문은 그 명세가 렌더한 글이다 — 읽은 그대로를 싣는다.
            "expected_body_text": stage.read.get_nodes({"node_nos": [moved]})["result"]["entries"][0]["item"]["body_text"],
            "reason_text": "제자리가 밝혀졌다", "author_text": "시험",
        })
        assert relocated["ok"], relocated
        report = stage.draft("옮긴 뒤 물음", STRUCTURE, elsewhere)["result"]["similarity_report"]
    assert moved not in index_nos(report.get("already_shown_nos", []))
    assert any(hit["node_no"] == moved and hit.get("body_text") for hit in report.get("similar_nodes", [])), report


def test_a_refused_commit_records_nothing_and_keeps_the_draft(stage: SurfaceStage) -> None:
    _prepare(stage)
    with caller(stage, MAIN):
        generation = stage.generation()
        draft_no = _open(stage, "거절될 확정", generation)
        ledger = stage.write._inner._delivered
        before = (ledger.size(), ledger.draft_count())
        # 없는 node 를 인용한 확정 — 본체의 검증 열이 거절한다.
        refused = stage.write.commit_draft({"draft_no": draft_no, "parent_no": generation, "cited_nos": [999_999]})
        after = (ledger.size(), ledger.draft_count())
        node = _committed(_commit_as_is(stage, draft_no, generation))
        assert _meets(stage, node) == "folded"

    assert refused["ok"] is False, refused
    assert after == before  # 거절은 적지도 빼지도 않는다


def test_split_records_its_two_nodes(stage: SurfaceStage) -> None:
    _prepare(stage)
    with caller(stage, OTHER):
        target = _committed(stage.plant("가를 컨셉", CONCEPT, stage.generation(), body=SPLIT_BODY))
    with caller(stage, MAIN):
        split = stage.write.split_node_by_chunks({
            "node_no": target, "expected_body_text": SPLIT_BODY,
            "successor_summary_text": "저장", "successor_addition_text": "저장 경로.",
            "successor_chunk_texts": ["저장은 파일이다."], "successor_child_nos": [],
            "sibling_summary_text": "읽기", "sibling_addition_text": "읽기 경로.",
            "sibling_chunk_texts": ["읽기는 캐시를 거친다."], "sibling_child_nos": [], "author_text": "시험",
        })
        assert split["ok"], split
        successor, sibling = split["result"]["successor_no"], split["result"]["sibling_no"]
        assert _meets(stage, successor) == "folded"
        assert _meets(stage, sibling) == "folded"


def test_the_commit_descriptions_say_what_is_recorded() -> None:
    assert "when this caller opened the draft in this context, the node's new revision is recorded as already " \
           "shown to this caller" in _TOOL_COMMIT_DRAFT
    assert "the node's new revision is recorded as already shown to this caller" in _TOOL_MODIFY_AND_COMMIT_DRAFT
    assert "get_nodes still answers it in full" in _TOOL_MODIFY_AND_COMMIT_DRAFT


# --------------------------------------------------------------------- 그 밖의 갈래


def test_an_as_is_commit_of_a_draft_another_caller_opened_records_nothing(stage: SurfaceStage) -> None:
    """그대로 확정은 본문을 싣지 않는다 — 그 초안을 연 것이 다른 호출자면 본문은 이 컨텍스트에 없다."""
    _prepare(stage)
    with caller(stage, OTHER):
        generation = stage.generation()
        draft_no = _open(stage, "남이 연 초안", generation)
    with caller(stage, MAIN):
        node = _committed(_commit_as_is(stage, draft_no, generation))
        assert _meets(stage, node) == "whole"
    with caller(stage, OTHER):
        # 연 쪽도 확정하지 않았으므로 적히지 않았다 — 칸에 남은 초안 번호는 확정된 node 를 적지 않는다.
        assert _meets(stage, node) == "whole"


def test_a_discarded_draft_leaves_the_slot(stage: SurfaceStage) -> None:
    _prepare(stage)
    with caller(stage, MAIN):
        draft_no = _open(stage, "버릴 초안", stage.generation())
        ledger = stage.write._inner._delivered
        assert ledger.draft_count() == 1
        discarded = stage.write.discard_draft({"draft_no": draft_no, "reason_text": "duplicate",
                                               "duplicate_of_no": stage.generation()})
        assert discarded["ok"], discarded
        assert ledger.draft_count() == 0


# --------------------------------------------------------------------- 장부 단위


def test_the_draft_slot_is_per_caller_and_cleared_by_the_epoch(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    state.announce_epoch(SessionKey("claude", "S-A"), "startup")
    ledger = CallerScopedBodies(None, lambda key: CallerEpochs(lambda: state.session_epoch_token("claude:S-A"), key))
    with attributed_as(CallerResolution(caller_key=MAIN)):
        ledger.refreshed()
        ledger.record_draft(41)
    with attributed_as(CallerResolution(caller_key=OTHER)):
        ledger.refreshed()
        assert ledger.take_draft(41) is False
    state.announce_epoch(SessionKey("claude", "S-A"), "compact")
    with attributed_as(CallerResolution(caller_key=MAIN)):
        ledger.refreshed()
        assert ledger.take_draft(41) is False


def test_take_draft_answers_once() -> None:
    ledger = DeliveredBodies()
    ledger.record_draft(7)
    assert ledger.take_draft(7) is True
    assert ledger.take_draft(7) is False
    ledger.record_draft(8)
    assert ledger.forget_all("시험") == 0
    assert ledger.draft_count() == 0
