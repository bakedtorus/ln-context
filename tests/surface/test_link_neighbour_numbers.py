"""get_nodes 의 계보·이력 이웃 번호 넷과 create_draft 대면 연결번호 생략.

``get_nodes`` 의 ``node_state`` 에는 ``cited_nos``·``citing_nos``·``child_nos``·``predecessor_nos``
가 간선 종류 × 방향으로 갈려 node index(번호 + 상태 글자)로 서고, 단순 평가 연결 ``related_nos`` 는
생략된다(전수 탐색은 ``get_links_around_nodes``). ``create_draft`` 대면 ``similar_nodes`` 는
다섯 연결번호 배열을 생략하고 상태 메타만 유지한다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List

from concept_sentence import concept_verb_parts
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    STRUCTURE,
    SurfaceStage,
    one_notice,
)

from lncontext.body.body_assembly import build_body_context
from lncontext.body.companion_state import CompanionState
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.item_companion import ItemCompanion
from lncontext.body.link_neighbours import LinkNeighbours
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.interface_text import NOTICE_CITATIONS_TRUNCATED
from lncontext.render.section_quotation import SectionQuotation
from lncontextservice.surface.response_wire import (
    companion_dict,
    hit_dict,
    state_dict,
)
from lncontextservice.surface.tool_catalog import default_catalog

_LINEAGE_KEYS = ("cited_nos", "citing_nos", "child_nos", "predecessor_nos")
_ALL_LINK_KEYS = (*_LINEAGE_KEYS, "related_nos")
# 대면 히트가 싣지 않는 칸 — 연결번호 다섯과 대체 근거의 쌍.
_CONFRONTATION_OMITTED = (*_ALL_LINK_KEYS, "grounds_of")


def _nos(indexes: List[str]) -> List[int]:
    """node index 열 → 번호 열 — 상태 글자는 따로 시험한다."""
    return [int(index.rstrip("ovfclt")) for index in indexes]


def _item(answer: Dict[str, Any], node_no: int) -> Dict[str, Any]:
    assert answer["ok"], answer
    for entry in answer["result"]["entries"]:
        if entry["node_no"] == node_no:
            return entry["item"]
    raise AssertionError(f"node {node_no} is not in the answer")


def assert_confrontation_hits_carry_state(
    similar: List[Dict[str, Any]], expected_no: int, get_nodes: Callable[[Dict[str, Any]], Dict[str, Any]]
) -> None:
    """대면 히트마다 node_state 가 서고, 그 값은 get_nodes 의 상태에서 연결 칸만 뺀 것이다.

    get_nodes 는 대면 뒤에 부른다 — 먼저 읽으면 그 본문이 이 수명에 건넨 것이 되어
    대면 히트가 번호로 접힌다.
    """
    assert any(row["node_no"] == expected_no for row in similar), similar
    for row in similar:
        assert "node_state" in row, row
        state = row["node_state"]
        for key in _CONFRONTATION_OMITTED:
            assert key not in row and key not in state, (key, row)
        assert state["revision_count"] >= 1, state
        assert "latest_captured_time" in state, state
        assert "work_state_tag" in state, state
        full = _item(get_nodes({"node_nos": [row["node_no"]]}), row["node_no"])["node_state"]
        assert state == {key: value for key, value in full.items() if key not in _CONFRONTATION_OMITTED}, (
            state, full,
        )


def _state(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    item = _item(stage.read.get_nodes({"node_nos": [node_no]}), node_no)
    state = item["node_state"]
    assert isinstance(state, dict)
    return state


def test_cited_nos_lists_every_citation_past_the_body_cap(
    tmp_path: Path,
) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"), citation_cap=1)
    try:
        targets = [
            stage.number_of(f"대상 컨셉 {name}", CONCEPT)
            for name in ("하나", "둘", "셋")
        ]
        citer = stage.number_of("인용할 컨셉", CONCEPT, cited=targets)
        item = _item(stage.read.get_nodes({"node_nos": [citer]}), citer)
        assert len(item["citations"]) == 1
        assert one_notice(item, NOTICE_CITATIONS_TRUNCATED)[
            "citations_total"
        ] == 3
        assert _nos(item["node_state"]["cited_nos"]) == sorted(targets)
    finally:
        stage.close()


def test_citing_nos_lists_later_citers_inside_and_outside_the_subtree(
    tmp_path: Path,
) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        cited = stage.number_of("인용받을 컨셉", CONCEPT)
        inside = stage.number_of("안쪽 구조", STRUCTURE, cited, cited=[cited])
        outside = stage.number_of("다른 가지의 컨셉", CONCEPT, cited=[cited])
        state = _state(stage, cited)
        assert _nos(state["citing_nos"]) == sorted([inside, outside])
        assert "cited_nos" not in state
        # 같은 간선의 반대 끝 — 인용자 쪽에는 cited_nos 로 선다.
        assert _nos(_state(stage, outside)["cited_nos"]) == [cited]
    finally:
        stage.close()


def test_child_nos_follows_the_current_parent_after_a_move(
    tmp_path: Path,
) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        first = stage.number_of("처음 컨셉", CONCEPT)
        second = stage.number_of("옮겨 갈 컨셉", CONCEPT)
        child = stage.number_of(
            "옮길 구조", STRUCTURE, first, body="옮길 구조의 본문"
        )
        assert _nos(_state(stage, first)["child_nos"]) == [child]

        moved = stage.write.move_leaf_to_other_stage(
            {
                "node_no": child,
                "new_parent_no": second,
                "expected_body_text": "옮길 구조의 본문",
                "new_stage_name": STRUCTURE,
                "reason_text": "다른 컨셉의 구조였다",
                "author_text": "시험",
            }
        )
        assert moved["ok"], moved
        assert "child_nos" not in _state(stage, first)
        assert _nos(_state(stage, second)["child_nos"]) == [child]
    finally:
        stage.close()


def test_predecessor_nos_after_a_supersede(tmp_path: Path) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        concept = stage.number_of("대체 컨셉", CONCEPT)
        design = stage.number_of("옛 설계", STRUCTURE, concept)
        child = stage.number_of("옛 설계의 동작", BEHAVIOUR, design)
        verdict = stage.verdict_under(design)
        heir = stage.number_of("새 설계", STRUCTURE, concept)
        retired = stage.supersede(design, heir, verdict)
        assert retired["ok"], retired

        heir_state = _state(stage, heir)
        assert _nos(heir_state["predecessor_nos"]) == [design]
        # 대체 이행이 옛 설계의 현재-자식을 후계 아래로 옮겼다.
        assert child in _nos(heir_state["child_nos"])
        design_state = _state(stage, design)
        assert design_state["successor_no"] == heir
        assert "predecessor_nos" not in design_state
    finally:
        stage.close()


def test_a_node_without_links_carries_none_of_the_link_keys(
    tmp_path: Path,
) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        lone = stage.number_of("외딴 컨셉", CONCEPT)
        state = _state(stage, lone)
        for key in _ALL_LINK_KEYS:
            assert key not in state, (key, state)
    finally:
        stage.close()


def test_a_related_answer_is_omitted_from_get_nodes_and_found_in_get_links_around_nodes(
    tmp_path: Path,
) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        older = stage.number_of("앞 컨셉", CONCEPT)
        newer = stage.number_of("닿는 컨셉", CONCEPT, responses={older: "related"})
        newer_state = _state(stage, newer)
        older_state = _state(stage, older)
        for state in (newer_state, older_state):
            assert "related_nos" not in state
            assert "cited_nos" not in state and "citing_nos" not in state
            assert state["revision_count"] == 1
        for seed in (newer, older):
            around = stage.read.get_links_around_nodes({"seed_nos": [seed], "radius_max": 1})
            assert around["ok"], around
            edges = {
                (edge["kind_tag"], edge["from_no"], edge["to_no"])
                for edge in around["result"]["edges"]
            }
            assert ("related", newer, older) in edges
    finally:
        stage.close()


def test_neighbour_numbers_carry_the_state_mark_of_each_node(tmp_path: Path) -> None:
    """계보·이력 네 칸은 node index로 서고 related_nos는 get_nodes에서 생략된다."""
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        concept = stage.number_of("상태 컨셉", CONCEPT)
        design = stage.number_of("열린 구조", STRUCTURE, concept)
        verdict_parent = stage.number_of("닫힐 구조", STRUCTURE, concept)
        stage.verdict_under(verdict_parent)
        citer = stage.number_of(
            "근거와 닿음을 함께 단 컨셉", CONCEPT, cited=[design], responses={verdict_parent: "related"}
        )
        state = _state(stage, citer)
        assert state["cited_nos"] == [f"{design}o"]
        assert "related_nos" not in state
        assert _state(stage, concept)["child_nos"] == [f"{design}o", f"{verdict_parent}c"]
        around = stage.read.get_links_around_nodes({"seed_nos": [citer], "radius_max": 1})
        assert around["ok"], around
        edges = {
            (edge["kind_tag"], edge["from_no"], edge["to_no"])
            for edge in around["result"]["edges"]
        }
        assert ("related", citer, verdict_parent) in edges
    finally:
        stage.close()


def test_links_around_a_node_carry_its_related_edge(tmp_path: Path) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        older = stage.number_of("앞 컨셉", CONCEPT)
        grounds = stage.number_of("근거 컨셉", CONCEPT)
        newer = stage.number_of(
            "닿는 컨셉", CONCEPT, cited=[grounds], responses={older: "related"}
        )
        answer = stage.read.get_links_around_nodes({"seed_nos": [newer], "radius_max": 1})
        assert answer["ok"], answer
        edges = {(edge["kind_tag"], edge["from_no"], edge["to_no"]) for edge in answer["result"]["edges"]}
        assert ("related", newer, older) in edges
        assert ("citation", newer, grounds) in edges
        assert ("citation", newer, older) not in edges
    finally:
        stage.close()


def _rich_companion_state() -> CompanionState:
    return CompanionState(
        born_parent=7,
        current_parent=11,
        migration_ground=(12, 13),
        successor_no=14,
        supersession_knot=15,
        revision_count=3,
        latest_captured_at=1_700_000_000.0,
        latest_knot_ref=16,
        disposition="done",
        complements=(17, 18),
        followup_nos=(19,),
        neighbours=LinkNeighbours(
            cited_nos=(21,),
            citing_nos=(22,),
            related_nos=(23, 24),
            child_nos=(25,),
            predecessor_nos=(26,),
            grounds_of=((27, 28),),
        ),
        neighbour_states={21: "open", 22: "open", 23: "open", 24: "verdict", 25: "open", 26: "open"},
    )


def test_state_dict_and_companion_dict_separate_links_and_related_flags() -> None:
    state = _rich_companion_state()
    companion = ItemCompanion(
        10,
        "summary",
        SectionQuotation.quoted("body", 4),
        current_parent=11,
        state=state,
    )

    # get_nodes default: lineage links + grounds_of kept, related_nos omitted.
    default_state = state_dict(state)
    assert default_state["cited_nos"] == ["21o"]
    assert default_state["citing_nos"] == ["22o"]
    assert default_state["child_nos"] == ["25o"]
    assert default_state["predecessor_nos"] == ["26o"]
    assert default_state["grounds_of"] == [{"target_no": 27, "successor_no": 28}]
    assert "related_nos" not in default_state

    # Explicit include_related=True exposes related_nos only when include_links=True.
    with_related = state_dict(state, include_links=True, include_related=True)
    assert with_related["related_nos"] == ["23o", "24v"]
    assert companion_dict(companion, include_links=True, include_related=True)["node_state"]["related_nos"] == [
        "23o", "24v",
    ]

    # Confrontation mode (include_links=False): all five link arrays omitted, metadata preserved.
    for include_related in (False, True):
        no_links = companion_dict(
            companion, include_links=False, include_related=include_related
        )["node_state"]
        for key in _CONFRONTATION_OMITTED:
            assert key not in no_links, (key, no_links)
        assert no_links["born_parent_no"] == 7
        assert no_links["migrated_flag"] is True
        assert no_links["migration_reason_nos"] == [12, 13]
        assert no_links["superseded_flag"] is True
        assert no_links["successor_no"] == 14
        assert no_links["supersession_reason_no"] == 15
        assert no_links["revised_flag"] is True
        assert no_links["revision_count"] == 3
        assert no_links["latest_captured_time"] == "2023-11-14T22:13:20+00:00"
        assert no_links["latest_reason_no"] == 16
        assert no_links["verdict_tag"] == "done"
        assert no_links["complements"] == [17, 18]
        assert no_links["followup_nos"] == [19]


def test_hit_dict_with_state_omits_link_arrays_and_keeps_state_metadata(tmp_path: Path) -> None:
    ctx = build_body_context(str(tmp_path / "vault.sqlite3"))
    try:
        state = _rich_companion_state()
        dressed = ItemCompanion(
            10,
            "summary",
            SectionQuotation.quoted("body", 4),
            stage_tag=CONCEPT,
            current_parent=11,
            state=state,
        )
        hit = ConfrontationHit(
            item_no=10,
            gist="summary",
            excerpt="body",
            stage_tag=CONCEPT,
            current_parent=11,
            similarity_ground="vector",
        )
        wire = hit_dict(hit, dressed, ReliabilityLevels(ctx))
        node_state = wire["node_state"]
        for key in _CONFRONTATION_OMITTED:
            assert key not in wire and key not in node_state, (key, wire)
        assert node_state["born_parent_no"] == 7
        assert node_state["superseded_flag"] is True
        assert node_state["successor_no"] == 14
        assert node_state["revision_count"] == 3
        assert node_state["verdict_tag"] == "done"
    finally:
        ctx.close()


def test_create_draft_similar_nodes_omit_link_arrays_and_commit_lays_no_related_link(
    tmp_path: Path,
) -> None:
    db_path = str(tmp_path / "vault.sqlite3")
    stage = SurfaceStage(db_path)
    try:
        anchor = stage.number_of("연결번호 정리 기준 컨셉", CONCEPT, body="기준 컨셉 본문")
        related_target = stage.number_of("닿는 이웃 컨셉", CONCEPT, body="닿는 이웃 본문")
        linked = stage.number_of(
            "연결번호 정리 본체 컨셉",
            CONCEPT,
            body="연결번호 정리 본체 컨셉 본문",
            cited=[anchor],
            responses={related_target: "related"},
        )
        stage.number_of("하위 구조", STRUCTURE, linked, cited=[linked])
        other_gen = stage.other_generation()
    finally:
        stage.close()

    # Fresh session under another generation so linked surfaces in similar_nodes (not folded or sibling).
    fresh = SurfaceStage(db_path)
    try:
        # concept 의 초안은 그 전용 문으로 연다.
        draft = fresh.concept_draft([fresh.subject_noun()], "잇는다", "연결번호 정리 본체 컨셉 본문",
                                    parent=other_gen)
        assert draft["ok"], draft
        similar = draft["result"]["similarity_report"]["similar_nodes"]
        assert_confrontation_hits_carry_state(similar, linked, fresh.read.get_nodes)

        # the commit takes no relation answers, so it lays no related link.
        commit_args = dict(draft["result"]["commit_calls"]["modify_and_commit_concept_draft"]["arguments"])
        commit_args.update(
            {
                "subject_noun_nos": [fresh.subject_noun()],
                **concept_verb_parts("연결번호 정리 확정"),
                "source_text": "시험 결정",
                "reason_text": "연결번호 정리 본체 컨셉 본문 수정",
            }
        )
        committed = fresh.write.modify_and_commit_concept_draft(commit_args)
        assert committed["ok"], committed
        assert "related_nos" not in committed["result"]

        # retrieve_nodes continues to omit link arrays on similar_nodes.
        retrieved = fresh.read.retrieve_nodes({"query_text": "연결번호 정리 본체 컨셉 본문"})
        assert retrieved["ok"], retrieved
        for row in retrieved["result"].get("similar_nodes", []):
            state = row.get("node_state") or {}
            for key in _ALL_LINK_KEYS:
                assert key not in row and key not in state, (key, row)
    finally:
        fresh.close()


def test_get_nodes_keeps_lineage_grounds_and_work_state_while_omitting_related_nos(
    tmp_path: Path,
) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        concept = stage.number_of("계보 컨셉", CONCEPT)
        old_design = stage.number_of("옛 구조", STRUCTURE, concept)
        old_beh = stage.number_of("옛 동작", BEHAVIOUR, old_design)
        old_impl = stage.number_of("옛 구현", IMPLEMENTATION, old_beh)
        stage.declare("implementer")
        ground = stage.number_of("대체 근거 통합", INTEGRATION, old_impl)
        stage.declare("designer", "implementer", "reviewer")
        new_design = stage.number_of("새 구조", STRUCTURE, concept)
        retired = stage.supersede(old_design, new_design, ground)
        assert retired["ok"], retired
        related_peer = stage.number_of("관련 구조", STRUCTURE, concept)
        cited_target = stage.number_of("근거 컨셉", CONCEPT)
        subject = stage.number_of(
            "대상 구조",
            STRUCTURE,
            concept,
            cited=[cited_target],
            responses={related_peer: "related"},
        )
        child = stage.number_of("대상 동작", BEHAVIOUR, subject, cited=[subject])

        subject_state = _state(stage, subject)
        assert subject_state["cited_nos"] == [f"{cited_target}o"]
        assert subject_state["citing_nos"] == [f"{child}o"]
        assert subject_state["child_nos"] == [f"{child}o"]
        assert "related_nos" not in subject_state

        new_design_state = _state(stage, new_design)
        assert new_design_state["predecessor_nos"] == [f"{old_design}o"]
        assert "related_nos" not in new_design_state

        ground_state = _state(stage, ground)
        assert ground_state["grounds_of"] == [{"target_no": old_design, "successor_no": new_design}]
        assert "work_state_tag" in ground_state
        assert "related_nos" not in ground_state
    finally:
        stage.close()


def test_get_nodes_tool_description_reflects_omitted_related_nos() -> None:
    specs = {spec.name: spec.description for spec in default_catalog()}
    get_nodes_desc = specs["get_nodes"]
    assert "node_state.related_nos" not in get_nodes_desc
    assert "for related links use get_links_around_nodes" in get_nodes_desc
    for field in ("node_state.cited_nos", "node_state.citing_nos", "node_state.child_nos",
                  "node_state.predecessor_nos", "node_state.grounds_of"):
        assert field in get_nodes_desc
