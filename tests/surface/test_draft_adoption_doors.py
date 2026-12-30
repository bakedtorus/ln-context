"""새 concept이 부모의 concept 자식을 데려가는 초안 — 끝나는 조건.

실 조립(표면·라이터 큐·색인)으로 잰다. 상한은 여덟이고, 상한에 찬 부모와 그 concept 자식들
사이에 새 concept 하나를 한 번의 확정으로 끼울 수 있어야 한다.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List

import pytest
from stage_definition_stage import definition_of
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    GENERATION,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
)

from lncontext.archive.store_archive import StoreArchive
from lncontext.body import draft_adoption
from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
from lncontext.body.schema import ROOT_ITEM_NO, install_schema
from lncontext.interface_text import (
    BODY_SHOWN_THIS_LIFETIME,
    REASON_ADOPTED_CHILD_CHANGED,
    REASON_ADOPTED_NOT_CONCEPT_CHILD,
    REASON_ADOPTION_DUPLICATE,
    REASON_ADOPTION_NEEDS_CONCEPT_STAGE,
    REASON_ADOPTION_OVER_CAP,
    REASON_ADOPTION_PARENT_CHANGED,
    REASON_ADOPTION_WITH_REPLACEMENT,
    REASON_CHILDREN_AT_CAP,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_START_OVER,
    RELOCATION_REASON_ADOPTED,
    VERDICT_DONE,
)
from lncontext.store.sqlite_database import open_database
from lncontextservice.surface.refusal_manual import case_paragraph


def _full_concept(stage: SurfaceStage) -> Dict[str, Any]:
    """concept 여덟을 자식으로 가진 concept — 첫째 자식 아래에는 structure 하나가 선다."""
    upper = stage.number_of("상한에 찬 컨셉", CONCEPT)
    children = [
        stage.number_of(f"자식 컨셉 {i}", CONCEPT, upper) for i in range(SAME_STAGE_CHILDREN_MAX)
    ]
    design = stage.number_of("첫째 자식의 구조", STRUCTURE, children[0])
    return {"upper": upper, "children": children, "design": design}


def _draft(stage: SurfaceStage, parent: int, adopted: List[int], **extra: Any) -> Dict[str, Any]:
    if stage._takes_structured_specs():
        # concept 의 초안은 그 전용 문으로 열린다 — 데려가기 인자는 그 문도 받는다.
        return stage.concept_draft([stage.subject_noun()], "묶는다", "묶는 컨셉의 본문", parent=parent,
                                   adopted_child_nos=adopted, **extra)
    payload: Dict[str, Any] = {
        "summary_text": "묶는 컨셉",
        "body_text": "묶는 컨셉의 본문",
        "stage_name": CONCEPT,
        "parent_no": parent,
        "adopted_child_nos": adopted,
        "author_text": "시험",
        **extra,
    }
    return stage.write.create_draft(payload)


def _open(stage: SurfaceStage, parent: int, adopted: List[int]) -> int:
    opened = _draft(stage, parent, adopted)
    assert opened["ok"], opened
    return int(opened["result"]["draft_no"])


def _fault(answer: Dict[str, Any], reason_tag: str) -> Dict[str, Any]:
    assert not answer["ok"], answer
    faults: List[Dict[str, Any]] = answer["rejection"]["faults"]
    found = [one for one in faults if one.get("reason_tag") == reason_tag]
    assert len(found) == 1, answer
    return found[0]


def _children(stage: SurfaceStage, parent: int, stage_tag: str = CONCEPT) -> List[int]:
    tree = stage.read.get_subtree(
        {"subtree_root_no": parent, "depth_max": 1, "state_tags": ["open", "resolved"]}
    )
    assert tree["ok"], tree
    return sorted(
        row["node_no"]
        for row in tree["result"]["rows"]
        if row["depth"] == 1 and row["stage_tag"] == stage_tag
    )


def _item(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    entry = stage.read.get_nodes({"node_nos": [node_no]})["result"]["entries"][0]
    item: Dict[str, Any] = entry["item"]
    return item


def _opened_payload(stage: SurfaceStage, draft_no: int) -> Dict[str, Any]:
    database_path = stage.assembly.database_path()
    assert database_path is not None
    with closing(sqlite3.connect(database_path)) as connection:
        row = connection.execute(
            "SELECT payload FROM reservation_event WHERE res_no = ? AND kind = 'opened'",
            (draft_no,),
        ).fetchone()
    loaded: Dict[str, Any] = json.loads(row[0])
    return loaded


def _migration_reasons(stage: SurfaceStage, node_no: int) -> List[str]:
    database_path = stage.assembly.database_path()
    assert database_path is not None
    with closing(sqlite3.connect(database_path)) as connection:
        rows = connection.execute(
            "SELECT reason FROM derivation_migration WHERE child_no = ? ORDER BY seq", (node_no,)
        ).fetchall()
    return [str(row[0]) for row in rows]


# ------------------------------------------------------------------ 동작 1·2 — 초안


def test_a_draft_adopting_children_of_a_full_concept_opens_and_records_their_revisions(
    stage: SurfaceStage,
) -> None:
    """상한에 찬 concept 아래에서도 셋을 데려가는 concept 초안이 열리고, 장부가 판 번호를 쥔다."""
    tree = _full_concept(stage)
    adopted = tree["children"][:3]
    stage.new_reading_context()

    opened = _draft(stage, tree["upper"], list(reversed(adopted)))

    assert opened["ok"], opened
    draft_no = opened["result"]["draft_no"]
    assert _opened_payload(stage, draft_no)["adopted_child_revisions"] == {
        str(number): 1 for number in adopted
    }
    rows = opened["result"]["adopted_nodes"]
    assert [row["node_no"] for row in rows] == adopted
    assert rows[0]["body_text"] == "자식 컨셉 0의 본문"
    assert rows[0]["body_state"] == "whole"
    assert rows[0]["revision_ordinal"] == 1


def test_an_adopted_child_already_shown_in_this_lifetime_is_folded(stage: SurfaceStage) -> None:
    """같은 수명에 이미 본문을 건넨 자식은 본문 없이 shown_this_lifetime으로 접힌다."""
    tree = _full_concept(stage)
    stage.new_reading_context()
    first = _draft(stage, tree["upper"], tree["children"][:1])
    assert first["result"]["adopted_nodes"][0]["body_text"] == "자식 컨셉 0의 본문"

    again = _draft(stage, tree["upper"], tree["children"][:1])

    row = again["result"]["adopted_nodes"][0]
    assert row["body_state"] == BODY_SHOWN_THIS_LIFETIME
    assert "body_text" not in row


def test_a_draft_without_adopted_children_keeps_its_ledger_and_answer(stage: SurfaceStage) -> None:
    """인자 없는 초안의 장부와 응답에는 데려가기의 칸이 없다."""
    upper = stage.number_of("컨셉", CONCEPT)

    opened = stage.draft("자식", CONCEPT, upper)

    assert opened["ok"], opened
    assert "adopted_nodes" not in opened["result"]
    assert "adopted_child_revisions" not in _opened_payload(stage, opened["result"]["draft_no"])


def test_a_ninth_concept_refused_at_the_cap_points_to_adoption(stage: SurfaceStage) -> None:
    """데려가기 없이 아홉째 concept을 쓰면 상한 거절이고, 그 문단이 이 길을 가리킨다."""
    tree = _full_concept(stage)

    refused = stage.draft("아홉째", CONCEPT, tree["upper"])

    fault = _fault(refused, REASON_CHILDREN_AT_CAP)
    assert "adopted_child_nos" in fault["manual_text"]
    assert "adopted_child_nos" in case_paragraph("children_at_cap_generation")


# ------------------------------------------------------------------ 동작 1 — 초안의 거절


def test_adoption_with_replaces_no_is_refused(stage: SurfaceStage) -> None:
    tree = _full_concept(stage)

    refused = _draft(stage, tree["upper"], tree["children"][:1], replaces_no=tree["children"][1])

    fault = _fault(refused, REASON_ADOPTION_WITH_REPLACEMENT)
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "adopted_child_nos"
    assert "result" not in refused


def test_adoption_by_a_draft_that_is_not_a_concept_is_refused(stage: SurfaceStage) -> None:
    tree = _full_concept(stage)

    refused = stage.write.create_draft({
        "summary_text": "구조",
        "body_text": "구조의 본문",
        "stage_name": STRUCTURE,
        "parent_no": tree["upper"],
        "adopted_child_nos": tree["children"][:1],
    })

    fault = _fault(refused, REASON_ADOPTION_NEEDS_CONCEPT_STAGE)
    assert fault["argument_name"] == "adopted_child_nos"
    assert fault["actual"] == STRUCTURE
    assert CONCEPT in fault["expected"]


def test_a_child_named_twice_is_refused(stage: SurfaceStage) -> None:
    tree = _full_concept(stage)
    twice = tree["children"][0]

    refused = _draft(stage, tree["upper"], [twice, twice])

    assert _fault(refused, REASON_ADOPTION_DUPLICATE)["actual"] == [twice]


def test_more_children_than_a_concept_may_hold_are_refused(
    stage: SurfaceStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """한 concept이 데려갈 수 있는 수를 넘으면 adoption_over_cap이다(시험은 그 수를 둘로 낮춰 만든다)."""
    tree = _full_concept(stage)
    monkeypatch.setattr(draft_adoption, "ADOPTION_MAX", 2)

    refused = _draft(stage, tree["upper"], tree["children"][:3])

    fault = _fault(refused, REASON_ADOPTION_OVER_CAP)
    assert fault["expected"] == {"max": 2}
    assert fault["actual"] == 3


def test_a_child_that_is_not_a_concept_child_of_the_parent_is_refused(stage: SurfaceStage) -> None:
    """다른 부모의 concept과 그 부모의 structure는 데려갈 수 없고, 없는 번호는 지금의 node 거절이다."""
    tree = _full_concept(stage)
    stranger = stage.number_of("남의 컨셉", CONCEPT)

    refused = _draft(stage, tree["upper"], [stranger, tree["design"], 999_999])

    faults = refused["rejection"]["faults"]
    places = {
        one["node_no"]: one["actual"]
        for one in faults
        if one.get("reason_tag") == REASON_ADOPTED_NOT_CONCEPT_CHILD
    }
    assert places == {
        stranger: {"parent_no": _item(stage, stranger)["current_parent_no"], "stage_tag": CONCEPT},
        tree["design"]: {"parent_no": tree["children"][0], "stage_tag": STRUCTURE},
    }
    assert any(one.get("node_no") == 999_999 and one["argument_name"] == "adopted_child_nos"
               for one in faults)
    assert "result" not in refused


# ------------------------------------------------------------------ 동작 3 — 확정의 거절


def test_a_commit_under_another_parent_is_refused_and_the_draft_stays_open(stage: SurfaceStage) -> None:
    tree = _full_concept(stage)
    other = stage.number_of("다른 컨셉", CONCEPT)
    draft_no = _open(stage, tree["upper"], tree["children"][:2])

    refused = stage.write.commit_draft({"draft_no": draft_no, "parent_no": other})

    fault = _fault(refused, REASON_ADOPTION_PARENT_CHANGED)
    assert fault["argument_name"] == "parent_no"
    assert fault["expected"] == tree["upper"]
    committed = stage.write.commit_draft({"draft_no": draft_no, "parent_no": tree["upper"]})
    assert committed["ok"], committed


def test_a_commit_that_also_supersedes_is_refused(stage: SurfaceStage) -> None:
    tree = _full_concept(stage)
    draft_no = _open(stage, tree["upper"], tree["children"][:2])

    refused = stage.write.commit_draft({
        "draft_no": draft_no,
        "parent_no": tree["upper"],
        "cited_nos": [tree["children"][3]],
        "supersedes_own_recent_no": tree["children"][3],
    })

    fault = _fault(refused, REASON_ADOPTION_WITH_REPLACEMENT)
    assert fault["argument_name"] == "supersedes_own_recent_no"


def test_a_child_moved_after_the_draft_opened_starts_the_draft_over(stage: SurfaceStage) -> None:
    tree = _full_concept(stage)
    elsewhere = stage.number_of("다른 자리", CONCEPT)
    moved = tree["children"][1]
    draft_no = _open(stage, tree["upper"], tree["children"][:2])
    went = stage.write.move_concept_subtree({
        "concept_no": moved,
        "new_parent_no": elsewhere,
        "expected_body_text": stage.body_of(moved),
        "reason_text": "시험이 옮긴다",
    })
    assert went["ok"], went

    refused = stage.write.commit_draft({"draft_no": draft_no, "parent_no": tree["upper"]})

    fault = _fault(refused, REASON_ADOPTED_CHILD_CHANGED)
    assert fault["code"] == REFUSAL_START_OVER
    assert fault["node_no"] == moved
    assert _children(stage, tree["upper"]) == sorted(set(tree["children"]) - {moved})


# ------------------------------------------------------------------ 동작 4 — 확정의 쓰기


def test_the_commit_moves_the_children_with_their_subtrees_under_the_new_concept(
    stage: SurfaceStage,
) -> None:
    """여덟 가운데 셋을 데려간 확정 뒤 부모는 여섯, 새 concept은 셋이고, subtree가 따라온다."""
    tree = _full_concept(stage)
    adopted = tree["children"][:3]
    draft_no = _open(stage, tree["upper"], adopted)

    committed = stage.write.commit_draft({"draft_no": draft_no, "parent_no": tree["upper"]})

    assert committed["ok"], committed
    assert committed["result"]["adopted_child_nos"] == adopted
    assert _children(stage, tree["upper"]) == sorted([*tree["children"][3:], draft_no])
    assert _children(stage, draft_no) == adopted
    assert _item(stage, tree["design"])["current_parent_no"] == tree["children"][0]
    first = _item(stage, tree["children"][0])
    assert first["current_parent_no"] == draft_no
    assert first["node_state"].get("born_parent_no", tree["upper"]) == tree["upper"]
    assert _migration_reasons(stage, adopted[0]) == [
        RELOCATION_REASON_ADOPTED.format(node_no=draft_no, parent_no=tree["upper"])
    ]


def test_a_commit_without_adoption_answers_no_adopted_children(stage: SurfaceStage) -> None:
    committed = stage.plant("자식 없는 컨셉", CONCEPT)

    assert committed["ok"], committed
    assert "adopted_child_nos" not in committed["result"]


def test_a_closed_child_does_not_close_the_new_concept_and_the_table_matches_a_fold(
    stage: SurfaceStage,
) -> None:
    """닫힌 가지를 데려와도 새 concept은 열린 채 서고, 파생 상태 표가 전량 재계산과 같다."""
    upper = stage.number_of("위 컨셉", CONCEPT)
    closed = stage.number_of("닫힐 컨셉", CONCEPT, upper)
    integration = stage.ladder(closed, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION))[-1]
    stage.number_of("반성", REFLECTION, integration, verdict=VERDICT_DONE)
    sibling = stage.number_of("열린 컨셉", CONCEPT, upper)
    draft_no = _open(stage, upper, [closed])

    committed = stage.write.commit_draft({"draft_no": draft_no, "parent_no": upper})

    assert committed["ok"], committed
    ctx = stage.assembly._parts.read_ctx  # noqa: SLF001 — the table and the fold are read side by side
    table = {row.item_no: (row.state, row.close_no, row.close_basis) for row in ctx.tree_state().each()}
    fold = {one.item_no: (one.state, one.close_no, one.close_basis)
            for one in ctx.projection().tree_survey(ROOT_ITEM_NO).each()}
    assert table == fold
    assert table[closed][0] == "resolved"
    assert table[draft_no][0] == "open"
    assert sibling in table


# ------------------------------------------------------------------ 동작 7 — 스킬의 상한 줄


def test_the_skill_cap_line_names_adoption_as_the_third_door() -> None:
    """스킬 references/changing-records.md의 상한 줄이 문 셋을 말한다."""
    topic = (Path(__file__).resolve().parents[2]
             / "src/lncontext/skills/software-design/ln-context-plugin/references/changing-records.md")
    cap = next(line for line in topic.read_text(encoding="utf-8").splitlines()
               if line.startswith("- **A parent that already holds eight children"))
    assert "three doors" in cap
    assert "`replaces_no`" in cap and "`adopted_child_nos`" in cap and "`split_node_by_chunks`" in cap


def test_a_draft_adopting_from_a_full_generation_opens(stage: SurfaceStage) -> None:
    """concept 여덟을 가진 세대에서도 하나를 데려가는 concept 초안이 열리고, 데려가기 없이는 거절된다."""
    generation = stage.generation()
    children = [stage.number_of(f"세대의 컨셉 {i}", CONCEPT, generation)
                for i in range(SAME_STAGE_CHILDREN_MAX - len(_children(stage, generation)))]
    assert len(_children(stage, generation)) == SAME_STAGE_CHILDREN_MAX

    refused = stage.draft("아홉째", CONCEPT, generation)
    opened = _draft(stage, generation, children[:1])

    assert _fault(refused, REASON_CHILDREN_AT_CAP)["code"] == REFUSAL_FIX_ARGUMENT
    assert opened["ok"], opened


def test_an_adoption_survives_a_backup_round_trip(stage: SurfaceStage, tmp_path: Path) -> None:
    """데려간 자리는 백업 내보내기와 복원 뒤에도 같다 — 생성 부모와 현재 부모, 재배치 사건의 사유."""
    tree = _full_concept(stage)
    adopted = tree["children"][:2]
    draft_no = _open(stage, tree["upper"], adopted)
    assert stage.write.commit_draft({"draft_no": draft_no, "parent_no": tree["upper"]})["ok"]
    database_path = stage.assembly.database_path()
    assert database_path is not None

    source = open_database(database_path)
    StoreArchive(source).export_to(tmp_path / "archive")
    source.close()
    restored = open_database(str(tmp_path / "restored.sqlite3"))
    install_schema(restored)
    StoreArchive(restored).import_from(tmp_path / "archive")

    for child in adopted:
        assert restored.execute(
            "SELECT born_parent, current_parent FROM derivation WHERE item_no = ?", (child,)
        ).fetchone() == (tree["upper"], draft_no)
        assert restored.execute(
            "SELECT reason FROM derivation_migration WHERE child_no = ?", (child,)
        ).fetchall() == [(RELOCATION_REASON_ADOPTED.format(node_no=draft_no, parent_no=tree["upper"]),)]
    restored.close()


def test_a_generic_edited_commit_of_an_adopting_concept_draft_goes_to_the_concept_door(
        stage: SurfaceStage) -> None:
    """명사 stage 를 가진 저장소에서 데려가는 concept 초안은 그 전용 문으로만 고쳐 확정한다."""
    tree = _full_concept(stage)
    draft_no = _open(stage, tree["upper"], tree["children"][:1])
    refused = stage.write.modify_and_commit_draft({
        "draft_no": draft_no, "parent_no": tree["upper"], "summary_text": "묶는 컨셉",
        "body_text": "묶는 컨셉의 본문", "stage_name": STRUCTURE,
    })
    fault = refused["rejection"]["faults"][0]
    assert (fault["code"], fault["tool"]) == ("USE_OTHER_TOOL", "modify_and_commit_concept_draft"), refused
    assert _children(stage, tree["upper"]) == tree["children"]


def test_a_commit_that_changes_the_stage_away_from_the_concept_stage_is_refused(tmp_path: Path) -> None:
    """데려가는 초안을 concept 아닌 stage로 고쳐 확정하면 adoption_needs_concept_stage(argument_name stage_name)다.

    명사 stage 가 없는 저장소에서 잰다 — 명사 stage 를 가진 저장소는 그 확정을 문 앞에서 전용 문으로 보낸다.
    """
    order = ("project", GENERATION, CONCEPT, STRUCTURE, "behaviour", "implementation", "integration", "reflection")
    stage = SurfaceStage(str(tmp_path / "custom.sqlite3"), initial_definition=definition_of(order))
    stage.declare("everyone")
    tree = _full_concept(stage)
    draft_no = _open(stage, tree["upper"], tree["children"][:1])

    refused = stage.write.modify_and_commit_draft({
        "draft_no": draft_no,
        "parent_no": tree["upper"],
        "summary_text": "묶는 컨셉",
        "body_text": "묶는 컨셉의 본문",
        "stage_name": STRUCTURE,
    })

    fault = _fault(refused, REASON_ADOPTION_NEEDS_CONCEPT_STAGE)
    assert fault["argument_name"] == "stage_name"
    assert fault["actual"] == STRUCTURE
    assert _children(stage, tree["upper"]) == tree["children"]
    stage.close()


def test_the_relocation_reason_is_the_catalog_token_and_names_no_stage(stage: SurfaceStage) -> None:
    """재배치 사유는 카탈로그 토큰을 채운 글이고, 정의표의 어느 stage 이름도 담지 않는다."""
    tree = _full_concept(stage)
    draft_no = _open(stage, tree["upper"], tree["children"][:1])
    assert stage.write.commit_draft({"draft_no": draft_no, "parent_no": tree["upper"]})["ok"]

    (reason,) = _migration_reasons(stage, tree["children"][0])

    assert reason == RELOCATION_REASON_ADOPTED.format(node_no=draft_no, parent_no=tree["upper"])
    ctx = stage.assembly._parts.read_ctx  # noqa: SLF001 — the stage names come from the store's own definition
    process = ctx.process_definition()
    names = {process.name_of(tag).lower() for tag in process.chain_order()}
    assert CONCEPT in names
    assert not names & set(reason.lower().split())
