"""get_upstream_report on a real store (finishing conditions two to eight).

* a ground cited at revision 1 and changed to revision 2 comes with both ordinals and both full texts;
* a deleted ground comes marked, with its last revision;
* with a small char_max one body runs over pieces, and the slices joined are the body;
* bodies are never folded: the same report read again, or read after get_nodes showed them, gives every text whole;
* a write after the first piece — a changed ground, a new citing node — enters none of the report's pieces;
* a cursor from another server lifetime is FIX_ARGUMENT cursor_text, a report past its lifetime START_OVER;
* a text that cannot be read leaves complete_flag false and names the node in unread_nos.

The changed and deleted revisions are written into the revision column directly, as an older store holds them: the
surface has no door that changes a body in place or deletes a node.
"""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from typing import Any, Dict, List, Optional, Sequence

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, STRUCTURE, SurfaceStage, before_the_body_cap, index_nos

from lncontext.body.upstream_reading import UpstreamReading
from lncontext.interface_text import REASON_REPORT_EXPIRED, REFUSAL_FIX_ARGUMENT, REFUSAL_START_OVER
from lncontextservice.surface.upstream_report import UpstreamReports

TOOL = "get_upstream_report"


def cite(stage: SurfaceStage, summary: str, stage_tag: str, parent: int, cited: Sequence[int],
         body: Optional[str] = None) -> int:
    text = body if body is not None else f"{summary}의 본문"
    opened = stage.draft(summary, stage_tag, parent, body=text)
    assert opened["ok"], opened
    committed = stage.write.modify_and_commit_draft({
        "draft_no": opened["result"]["draft_no"], "parent_no": parent, "summary_text": summary, "body_text": text,
        "stage_name": stage_tag, "author_text": "시험", "cited_nos": list(cited)})
    assert committed["ok"], committed
    return int(committed["result"]["node_no"])


def add_revision(stage: SurfaceStage, node_no: int, verb: str, body: str) -> None:
    path = stage.assembly.database_path()
    assert path is not None
    with closing(sqlite3.connect(path)) as db, db:
        birth, ordinal, gist = db.execute(
            "SELECT (SELECT MAX(birth) FROM item_revision), MAX(ordinal), "
            "(SELECT gist FROM item_revision WHERE item_no = ? ORDER BY ordinal DESC LIMIT 1) "
            "FROM item_revision WHERE item_no = ?", (node_no, node_no)).fetchone()
        db.execute("INSERT INTO item_revision (birth, item_no, ordinal, verb, gist, body, body_digest, knot_ref, "
                   "captured_at, actor) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (birth + 1, node_no, ordinal + 1, verb, gist, body,
                    hashlib.sha256(body.encode("utf-8")).digest(), node_no, 9e9, "시험"))


def parts(stage: SurfaceStage) -> Any:
    """The assembly's shared parts — the read context and the settings the report book is built from."""
    return stage.assembly._parts  # noqa: SLF001 — the stage reaches the parts the surface is built from


def report(stage: SurfaceStage, **payload: Any) -> Dict[str, Any]:
    answer = stage.read.get_upstream_report(payload)
    assert answer["ok"], answer
    return answer["result"]


def all_pieces(stage: SurfaceStage, node_no: int, **payload: Any) -> List[Dict[str, Any]]:
    pieces = [report(stage, node_no=node_no, **payload)]
    while "next_cursor_text" in pieces[-1]:
        pieces.append(report(stage, cursor_text=pieces[-1]["next_cursor_text"]))
    return pieces


def texts(pieces: Sequence[Dict[str, Any]]) -> Dict[tuple, str]:
    """(node_no, revision_ordinal) -> the body, slices joined in order."""
    joined: Dict[tuple, str] = {}
    for piece in pieces:
        for item in piece["items"]:
            if item["item_tag"] == "text":
                key = (item["node_no"], item["revision_ordinal"])
                assert item["body_offset"] == len(joined.get(key, ""))
                joined[key] = joined.get(key, "") + item["body_text"]
    return joined


def entries(pieces: Sequence[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    return {item["node_no"]: item for piece in pieces for item in piece["items"] if item["item_tag"] == "entry"}


def chain(stage: SurfaceStage) -> Dict[str, int]:
    concept = stage.number_of("보고서 컨셉", CONCEPT)
    ground = stage.number_of("근거 구조", STRUCTURE, concept)
    structure = stage.number_of("보고서 구조", STRUCTURE, concept)
    behaviour = cite(stage, "보고서 동작", BEHAVIOUR, structure, [ground])
    implementation = stage.number_of("보고서 구현", IMPLEMENTATION, behaviour)
    return {"concept": concept, "ground": ground, "structure": structure, "behaviour": behaviour,
            "implementation": implementation}


def test_a_ground_changed_after_its_citation_comes_with_both_revisions_and_both_texts(stage: SurfaceStage) -> None:
    nos = chain(stage)
    add_revision(stage, nos["ground"], "modify", "고친 근거의 본문")
    pieces = all_pieces(stage, nos["implementation"])
    ground = entries(pieces)[nos["ground"]]
    assert ground["revision_ordinal"] == 2 and ground["cited_revision_ordinals"] == [1]
    assert {"via_tag": "citation", "from_no": nos["behaviour"], "cited_revision_ordinal": 1} in \
        ground["selection_paths"]
    bodies = texts(pieces)
    assert bodies[(nos["ground"], 1)] == "근거 구조의 본문" and bodies[(nos["ground"], 2)] == "고친 근거의 본문"
    assert pieces[-1]["complete_flag"] is True
    # depth, then stage, then number: the ground and the structure stand at depth 2, the ground numbered first.
    assert list(entries(pieces)) == [nos["implementation"], nos["behaviour"], nos["ground"], nos["structure"],
                                     nos["concept"]]


def test_a_deleted_ground_comes_marked_with_its_last_revision(stage: SurfaceStage) -> None:
    nos = chain(stage)
    add_revision(stage, nos["ground"], "delete", "근거 구조의 본문")
    pieces = all_pieces(stage, nos["behaviour"])
    ground = entries(pieces)[nos["ground"]]
    assert ground["deleted_flag"] is True and ground["revision_ordinal"] == 1
    assert texts(pieces)[(nos["ground"], 1)] == "근거 구조의 본문"


def test_a_large_body_runs_over_pieces_and_the_slices_join_to_the_body(stage: SurfaceStage) -> None:
    # 조각을 넘는 본문은 본문 상한 이전에 쓴 저장소의 것이다.
    with before_the_body_cap():
        concept = stage.number_of("큰 컨셉", CONCEPT, body="가" * 2600)
    behaviour_parent = stage.number_of("작은 구조", STRUCTURE, concept)
    behaviour = stage.number_of("작은 동작", BEHAVIOUR, behaviour_parent)
    pieces = all_pieces(stage, behaviour, char_max=1000)
    assert len(pieces) >= 3
    assert all(piece["complete_flag"] is False for piece in pieces[:-1]) and pieces[-1]["complete_flag"] is True
    assert texts(pieces)[(concept, 1)] == "가" * 2600
    cut = [item for piece in pieces for item in piece["items"]
           if item["item_tag"] == "text" and item["node_no"] == concept]
    assert cut[0]["continued_flag"] is True and cut[-1]["continued_flag"] is False and len(cut) >= 2
    assert [piece["piece_index"] for piece in pieces] == list(range(len(pieces)))


def test_bodies_are_never_folded_as_shown_before(stage: SurfaceStage) -> None:
    nos = chain(stage)
    shown = stage.read.get_nodes({"node_nos": list(nos.values())})
    assert shown["ok"], shown
    first = all_pieces(stage, nos["implementation"])
    again = all_pieces(stage, nos["implementation"])
    assert texts(first) == texts(again) and len(texts(first)) == 5
    assert all(body.endswith("의 본문") for body in texts(first).values())
    # The same piece read twice is the same piece.
    small = report(stage, node_no=nos["implementation"], char_max=1000)
    if "next_cursor_text" in small:
        assert report(stage, cursor_text=small["next_cursor_text"]) == \
            report(stage, cursor_text=small["next_cursor_text"])


def test_writes_after_the_first_piece_enter_none_of_the_reports_pieces(stage: SurfaceStage) -> None:
    nos = chain(stage)
    with before_the_body_cap():
        big = stage.number_of("긴 구조", STRUCTURE, nos["concept"], body="나" * 3000)
    reviewed = cite(stage, "검토 대상 동작", BEHAVIOUR, nos["structure"], [big, nos["ground"]])
    first = report(stage, node_no=reviewed, char_max=1000)
    assert "next_cursor_text" in first
    add_revision(stage, nos["ground"], "modify", "경계 뒤에 고친 본문")
    newcomer = cite(stage, "경계 뒤의 구조", STRUCTURE, nos["concept"], [nos["ground"]])
    rest = [first]
    while "next_cursor_text" in rest[-1]:
        rest.append(report(stage, cursor_text=rest[-1]["next_cursor_text"]))
    assert all(piece["boundary_birth"] == first["boundary_birth"] for piece in rest)
    assert newcomer not in entries(rest)
    assert texts(rest)[(nos["ground"], 1)] == "근거 구조의 본문" and (nos["ground"], 2) not in texts(rest)
    assert entries(rest)[nos["ground"]]["revision_ordinal"] == 1


def test_a_cursor_from_another_lifetime_and_an_expired_report_are_refused(stage: SurfaceStage) -> None:
    nos = chain(stage)
    with before_the_body_cap():
        big = stage.number_of("만료 구조", STRUCTURE, nos["concept"], body="다" * 3000)
    behaviour = stage.number_of("만료 동작", BEHAVIOUR, big)
    first = report(stage, node_no=behaviour, char_max=1000)
    cursor = first["next_cursor_text"]
    restarted = UpstreamReports(UpstreamReading(parts(stage).read_ctx), b"another lifetime key" * 2, stage.tick,
                                3600.0, "elsewhere")
    with pytest.raises(Exception) as refused:
        restarted.next(cursor, None, None)
    assert refused.value.refusal().code == REFUSAL_FIX_ARGUMENT  # type: ignore[attr-defined]
    other = stage.read.get_upstream_report({"cursor_text": cursor, "node_no": nos["concept"]})
    assert other["ok"] is False and REFUSAL_FIX_ARGUMENT in str(other) and "node_no" in str(other)
    stage.advance(parts(stage).settings.expiry_window() + 10)
    expired = stage.read.get_upstream_report({"cursor_text": cursor})
    assert expired["ok"] is False and REFUSAL_START_OVER in str(expired) and REASON_REPORT_EXPIRED in str(expired)
    neither = stage.read.get_upstream_report({})
    assert neither["ok"] is False and "node_no" in str(neither)


def test_an_unreadable_text_leaves_the_report_incomplete_and_names_the_node(
        stage: SurfaceStage, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    nos = chain(stage)
    add_revision(stage, nos["ground"], "modify", "고친 근거의 본문")
    items = parts(stage).read_ctx.items()
    real = items.revision_at

    def failing(item_no: int, ordinal: int):  # type: ignore[no-untyped-def]
        if item_no == nos["ground"]:
            raise sqlite3.OperationalError("disk I/O error")
        return real(item_no, ordinal)

    monkeypatch.setattr(items, "revision_at", failing)
    pieces = all_pieces(stage, nos["implementation"])
    assert pieces[-1]["complete_flag"] is False and pieces[-1]["unread_nos"] == [nos["ground"]]
    ground = entries(pieces)[nos["ground"]]
    assert ground["read_faults"][0]["revision_ordinal"] == 1 and "disk I/O error" in ground["read_faults"][0][
        "reason_text"]
    assert (nos["ground"], 2) in texts(pieces) and (nos["ground"], 1) not in texts(pieces)
    assert any("why=upstream_text_unread" in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize("which", ["absent", "generation"])
def test_a_node_never_issued_or_off_the_work_axis_is_refused(stage: SurfaceStage, which: str) -> None:
    node = 999_999 if which == "absent" else stage.generation()
    answer = stage.read.get_upstream_report({"node_no": node})
    assert answer["ok"] is False and REFUSAL_FIX_ARGUMENT in str(answer)
    if which == "generation":
        assert "not_work_stage" in str(answer)


# ------------------------------------------------ the reviewer's notice

NOTICE = "upstream_report_available"


def notice_of(answer: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    assert answer["ok"], answer
    return next((one for one in answer.get("notices", ()) if one["kind_tag"] == NOTICE), None)


def test_a_reviewer_reading_work_nodes_is_pointed_at_the_upstream_report(stage: SurfaceStage) -> None:
    nos = chain(stage)
    integration = stage.number_of("보고서 시험", "integration", nos["implementation"])
    assert stage.write.declare_roles({"role_names": ["reviewer"]})["ok"]
    notice = notice_of(stage.read.get_nodes({"node_nos": [integration, nos["implementation"]]}))
    assert notice == {"kind_tag": NOTICE, "node_nos": sorted([nos["implementation"], integration]),
                      "next_tool": TOOL}


@pytest.mark.parametrize("roles", [None, ["implementer"], ["designer"]])
def test_no_notice_without_the_reviewers_stage(stage: SurfaceStage, roles: Optional[List[str]]) -> None:
    nos = chain(stage)
    assert stage.write.declare_roles({"role_names": roles or []})["ok"]
    assert notice_of(stage.read.get_nodes({"node_nos": [nos["implementation"]]})) is None


def test_a_node_whose_report_was_taken_leaves_the_notice(stage: SurfaceStage) -> None:
    nos = chain(stage)
    assert stage.write.declare_roles({"role_names": ["reviewer"]})["ok"]
    report(stage, node_no=nos["implementation"])
    notice = notice_of(stage.read.get_nodes({"node_nos": [nos["implementation"], nos["behaviour"]]}))
    assert notice is not None and notice["node_nos"] == [nos["behaviour"]]
    report(stage, node_no=nos["behaviour"])
    assert notice_of(stage.read.get_nodes({"node_nos": [nos["implementation"], nos["behaviour"]]})) is None


def test_no_notice_for_a_generation_a_storehouse_node_or_an_absent_number(stage: SurfaceStage) -> None:
    idea = stage.number_of("아이디어", "idea")
    generation = stage.generation()
    assert stage.write.declare_roles({"role_names": ["reviewer"]})["ok"]
    assert notice_of(stage.read.get_nodes({"node_nos": [generation, idea, 999_999]})) is None


def test_a_node_answered_only_related_is_not_gathered_as_grounds(stage: SurfaceStage) -> None:
    """related 답은 근거 인용이 아니다 — 상류 보고서는 근거 인용만 따라간다."""
    concept = stage.number_of("상류 컨셉", CONCEPT)
    ground = stage.number_of("인용할 구조", STRUCTURE, concept)
    structure = stage.number_of("보고서를 받을 구조", STRUCTURE, concept)
    # 형제 동작은 초안의 대면에 옆 칸으로 보인다. 확정은 관계 답을 받지 않으므로 그와의
    # related 연결은 옛 저장소의 행으로 재현한다.
    touching = stage.number_of("닿기만 하는 동작", BEHAVIOUR, structure)
    opened = stage.draft("보고서를 받을 동작", BEHAVIOUR, structure, body="보고서를 받을 동작의 본문")
    assert opened["ok"], opened
    shown = index_nos(opened["result"]["similarity_report"].get("sibling_nos", []))
    assert touching in shown, shown
    committed = stage.write.modify_and_commit_draft({
        "draft_no": opened["result"]["draft_no"], "parent_no": structure, "summary_text": "보고서를 받을 동작",
        "body_text": "보고서를 받을 동작의 본문", "stage_name": BEHAVIOUR, "author_text": "시험",
        "cited_nos": [ground]})
    assert committed["ok"], committed
    behaviour = int(committed["result"]["node_no"])
    stage.stamp_related_link(behaviour, touching)

    gathered = entries(all_pieces(stage, behaviour))

    assert ground in gathered
    assert touching not in gathered
