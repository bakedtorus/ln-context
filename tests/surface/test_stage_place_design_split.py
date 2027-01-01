"""The designer's stages split into structure and behaviour, and the guides carry the consistency audit.

* a definition with two or more designer stages: one under a decision stage reads ``design_structure``, one under another
  designer stage reads ``design_behaviour``, and a decision parent comes first; with one designer stage, or a parent of
  neither kind, it stays ``design``;
* the product's own stages keep the role items, and a custom text keeps its digest rule (``base_changed_flag``);
* the role manual and the topic file say the same: the designer specifies the connections, the reviewer audits consistency.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

import pytest
from stage_definition_stage import definition_of
from stage_definition_stage import stage_id as id_of
from surface_stage import SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.designer_stages import designer_stages
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.role_table import RoleRecord
from lncontext.body.stage_definition import CustomText, StageDefinition
from lncontext.interface_text import text as general_text
from lncontextservice.plugin_skill import role_guidance
from lncontextservice.surface.role_manual import role_items
from lncontextservice.surface.stage_guides import (
    digest_of,
    followed_template,
    guide_of,
    stage_place,
    stage_summaries,
)

_KINDS = {"세대": "division", "컨셉": "decision", "시험": "proof"}
_STRUCTURE = "tool.stage_guide.general.design_structure"
_BEHAVIOUR = "tool.stage_guide.general.design_behaviour"
_DESIGN = "tool.stage_guide.general.design"
_DENSITY = "It is written in enough detail that whoever does the stage below has nothing to interpret"
_AUDIT = (
    "Beyond comparing the wording, it audits on its own the design consistency of every state, lock and contract the work "
    "introduced: that every exit can be reached, that a path a real call takes clears it, that who enters it and who clears "
    "it are named, and that it cannot deadlock with an existing command."
)
_UNVERDICTED = "A defect found there is written without a verdict, even when every listed item was built."


def _role(which: str, writes: Sequence[str], orders_work: bool = False) -> RoleRecord:
    return RoleRecord(which, f"role {which[-4:]}", writes=tuple(id_of(one) for one in writes), confronts=(), todo=(),
                      orders_work=orders_work)


def _definition(order: Sequence[str], table: Mapping[str, Sequence[str]], designs: Sequence[str]) -> StageDefinition:
    """설계자가 *designs* 와 세대·컨셉을 쓰고, 구현자가 나머지 작업 stage 를 쓰는 제 이름의 사슬."""
    rest = [one for one in order[1:] if one not in (*designs, "세대", "컨셉")]
    roles = (_role(ids.DESIGNER_ID, ("세대", "컨셉", *designs), orders_work=True), _role(ids.IMPLEMENTER_ID, rest))
    return definition_of(order, table, kinds=_KINDS, roles=roles)


def _places(definition: StageDefinition) -> Dict[str, str]:
    process = definition.process_definition()
    return {one.name: stage_place(process, one.stage_id) for one in definition.stages[1:]}


_TWO = _definition(
    ("프로젝트", "세대", "컨셉", "구조", "동작", "구현", "시험", "반성"),
    {"프로젝트": ("세대",), "세대": ("컨셉",), "컨셉": ("구조",), "구조": ("동작",), "동작": ("구현",), "구현": ("시험",),
     "시험": ("반성",), "반성": ()},
    ("구조", "동작"),
)
_ONE = _definition(
    ("프로젝트", "세대", "컨셉", "설계", "구현", "시험", "반성"),
    {"프로젝트": ("세대",), "세대": ("컨셉",), "컨셉": ("설계",), "설계": ("구현",), "구현": ("시험",), "시험": ("반성",),
     "반성": ()},
    ("설계",),
)


# ------------------------------------------------------------------ stage_place


def test_a_two_stage_design_reads_structure_under_the_decision_and_behaviour_under_the_structure() -> None:
    assert designer_stages(_TWO.process_definition()) == (id_of("컨셉"), id_of("구조"), id_of("동작"))
    assert _places(_TWO) == {
        "세대": "division", "컨셉": "decision", "구조": "design_structure", "동작": "design_behaviour",
        "구현": "other", "시험": "proof", "반성": "closing",
    }


def test_a_single_design_stage_stays_design() -> None:
    # designer_stages 는 결정의 stage 도 싣는다 — 둘이어도 설계의 글에 닿는 stage 는 하나다.
    assert designer_stages(_ONE.process_definition()) == (id_of("컨셉"), id_of("설계"))
    assert _places(_ONE)["설계"] == "design"
    process = _ONE.process_definition()
    assert followed_template(process, id_of("설계")) == general_text(_DESIGN)


def test_a_decision_parent_comes_before_a_design_parent() -> None:
    """컨셉 아래에도 구조 아래에도 서는 stage 는 구조의 자리다."""
    definition = _definition(
        ("프로젝트", "세대", "컨셉", "구조", "동작", "구현", "시험", "반성"),
        {"프로젝트": ("세대",), "세대": ("컨셉",), "컨셉": ("구조", "동작"), "구조": ("동작",), "동작": ("구현",),
         "구현": ("시험",), "시험": ("반성",), "반성": ()},
        ("구조", "동작"),
    )
    assert _places(definition)["동작"] == "design_structure"


def test_a_design_stage_under_neither_a_decision_nor_a_design_stays_design() -> None:
    """설계 stage 가 둘이어도 부모가 결정도 설계도 아닌 stage(구현 아래의 보완 설계)는 design 이다."""
    definition = _definition(
        ("프로젝트", "세대", "컨셉", "구조", "구현", "보완", "시험", "반성"),
        {"프로젝트": ("세대",), "세대": ("컨셉",), "컨셉": ("구조",), "구조": ("구현",), "구현": ("보완", "시험"),
         "보완": ("시험",), "시험": ("반성",), "반성": ()},
        ("구조", "보완"),
    )
    assert designer_stages(definition.process_definition()) == (id_of("컨셉"), id_of("구조"), id_of("보완"))
    assert _places(definition)["구조"] == "design_structure"
    assert _places(definition)["보완"] == "design"


def test_a_stage_no_orderer_writes_alone_is_other_even_under_a_design_stage() -> None:
    """설계자와 구현자가 함께 쓰는 동작은 설계자의 stage 가 아니라 other 이고, 구조는 혼자 남아 design 이다."""
    roles = (_role(ids.DESIGNER_ID, ("세대", "컨셉", "구조", "동작"), orders_work=True),
             _role(ids.IMPLEMENTER_ID, ("동작", "구현", "시험", "반성")))
    definition = definition_of(
        ("프로젝트", "세대", "컨셉", "구조", "동작", "구현", "시험", "반성"), None, kinds=_KINDS, roles=roles)
    assert _places(definition)["구조"] == "design" and _places(definition)["동작"] == "other"


# ------------------------------------------------------------------ followed texts


def test_the_two_stages_follow_their_own_general_texts() -> None:
    process = _TWO.process_definition()
    assert followed_template(process, id_of("구조")) == general_text(_STRUCTURE)
    assert followed_template(process, id_of("동작")) == general_text(_BEHAVIOUR)
    assert followed_template(process, id_of("반성")) == general_text("tool.stage_guide.general.closing")


def test_the_structure_text_defines_parts_and_the_behaviour_text_their_connections() -> None:
    structure, behaviour = general_text(_STRUCTURE), general_text(_BEHAVIOUR)
    assert "It defines the parts, their boundaries, the invariants they keep and what is prohibited" in structure
    for part in ("the state transitions", "who enters it, who clears it and the actual command that clears it",
                 "how it acts where it crosses the existing commands", "its failure and recovery paths",
                 "It does not restate the items of the stage above in compressed form",
                 "nor describe one command alone and leave its crossings with the other commands empty",
                 "it is divided by command or by crossing instead of being compressed"):
        assert part in behaviour and part not in structure, part


@pytest.mark.parametrize("key", [_STRUCTURE, _BEHAVIOUR])
def test_both_texts_keep_every_sentence_of_the_design_text_in_its_order(key: str) -> None:
    said, design = general_text(key), general_text(_DESIGN)
    sentences = design.split(". ")
    positions = [said.index(one) for one in sentences]
    assert positions == sorted(positions) and _DENSITY in said


def test_the_closing_text_carries_the_audit_and_its_unverdicted_report() -> None:
    closing = general_text("tool.stage_guide.general.closing")
    assert _AUDIT in closing and _UNVERDICTED in closing
    assert closing.index("anything missing is written without one.") < closing.index(_AUDIT) < closing.index(_UNVERDICTED)
    assert closing.endswith("only tells which chain moved.")
    for place in ("division", "decision", "proof", "design", "design_structure", "design_behaviour", "other"):
        assert "design consistency" not in general_text(f"tool.stage_guide.general.{place}"), place


def test_stage_summaries_name_the_split_places() -> None:
    places = {one.name: one.place for one in stage_summaries(_TWO)}
    assert places["구조"] == "design_structure" and places["동작"] == "design_behaviour"
    first = {one.name: one.first_sentence for one in stage_summaries(_TWO)}
    assert first["구조"] == first["동작"] == "This stage takes the one above it a step closer to done: it states what it covers, what it leaves out, and what will show that it is finished."


# ------------------------------------------------------------------ custom texts and the product


def test_a_custom_text_based_on_the_old_design_text_is_told_its_base_moved() -> None:
    """옛 design 글을 바탕으로 쥔 지정 글은 2단 정의에서 바탕이 바뀌었다고 알리고, 새 글을 쥔 것은 알리지 않는다."""
    process = _TWO.process_definition()
    old = CustomText("우리의 구조 글", digest_of(general_text(_DESIGN)))
    new = CustomText("우리의 구조 글", digest_of(general_text(_STRUCTURE)))
    assert guide_of(process, old, id_of("구조")).base_changed is True
    assert guide_of(process, new, id_of("구조")).base_changed is False
    assert guide_of(process, old, id_of("구조")).template == "우리의 구조 글"
    single = _ONE.process_definition()
    assert guide_of(single, CustomText("한 단", digest_of(general_text(_DESIGN))), id_of("설계")).base_changed is False


def test_the_product_s_design_stages_keep_the_designer_item() -> None:
    process = PRODUCT_DEFINITION.process_definition()
    designer = followed_template(process, ids.STRUCTURE_ID)
    assert designer.startswith("**Designer**")
    assert followed_template(process, ids.BEHAVIOUR_ID) == designer == followed_template(process, ids.CONCEPT_ID)
    assert followed_template(process, ids.REFLECTION_ID).startswith("**Reviewer**")


# ------------------------------------------------------------------ the role manual


def _items() -> List[str]:
    return [" ".join(one.split()) for one in role_items(role_guidance())]


def test_the_manual_still_parses_into_three_items_with_their_placeholders() -> None:
    reviewer, designer, implementer = _items()
    assert reviewer.startswith("**Reviewer**") and designer.startswith("**Designer**")
    assert implementer.startswith("**Implementer and tester**")
    assert "{structure}" in designer and "{behaviour}" in designer and "{reflection}" in reviewer


_DESIGNER_CLAUSES = (
    ("A `{structure}` defines its parts, relations and boundaries, the invariants they keep and what is prohibited, not procedure; "
     "it states what it holds and leaves out, and the check that its invariants hold."),
    ("A `{behaviour}` specifies how those parts connect and run, leaving the implementer nothing to interpret: what it acts on, "
     "the conditions and inputs it handles and does not, what each leads to, the names and texts a caller sees, the values, the "
     "order, every refusal and what it returns, the state transitions, who enters and who clears every state or lock, with the "
     "command that clears it, how it crosses the existing commands, its failure and recovery paths, what stays as it is, and the "
     "check that each branch and refusal acts as written."),
    ("One that restates its `{structure}` in compressed form, leaves those crossings empty or can be built in two ways that act "
     "differently is not finished."),
    ("A body over its limit may hold more than one item: divide it by command, crossing or item instead of compressing it or "
     "dropping detail."),
)


_REVIEWER_CLAUSES = (
    ("Beyond comparing the wording with the decisions above, audit on your own the design consistency of every state, lock and "
     "contract the work introduced: that every exit from it can be reached, that a path a real call takes clears it, that who "
     "enters it and who clears it are named, that it cannot deadlock with an existing command, and that the `{behaviour}` does "
     "not merely restate the items of its `{structure}`."),
    ("When that audit finds a defect, do not close the chain through a verdict even when every listed item was built in code: "
     "write the defect as a `{reflection}` without a verdict."),
)


def test_the_designer_item_splits_in_part_1_and_says_what_structure_and_behaviour_hold_in_part_2() -> None:
    """나누는 조작은 Part 1에, 구조와 동작이 무엇을 담는가는 Part 2에 이 차례로 선다."""
    _, designer, implementer = _items()
    places = [designer.index(one) for one in (
        "- **Part 1) ", _DESIGNER_CLAUSES[3], "- **Part 2) ", "- Every design node states", f"- {_DESIGNER_CLAUSES[0]}",
        "`stdio_transport` ←", f"- {' '.join(_DESIGNER_CLAUSES[1:3])}", "- Bad: ")]
    assert places == sorted(places)
    assert not [one for one in _DESIGNER_CLAUSES if one in implementer]


def test_the_reviewer_item_carries_the_audit_before_the_defensive_test_clause() -> None:
    reviewer, designer, implementer = _items()
    joined = " ".join(_REVIEWER_CLAUSES)
    assert f"- {joined} - Verify defensive checks" in reviewer
    assert reviewer.index("Check each `covers_parent_tag` report.") < reviewer.index(joined)
    assert joined not in designer and joined not in implementer


def _declared(stage: SurfaceStage, role: str) -> Dict[str, Any]:
    answer = stage.write.declare_roles({"role_names": [role]})
    assert answer["ok"], answer
    return answer["result"]


def _rows_by_stage(result: Mapping[str, Any]) -> Dict[str, str]:
    return {name: row["text"] for row in result.get("stage_guides", ()) for name in row["stage_names"]}


def test_the_product_declaration_brings_the_new_clauses_under_the_names_of_now(tmp_path: Path) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"), declared_roles=())
    try:
        designer = " ".join(_rows_by_stage(_declared(stage, "designer"))["structure"].split())
        reviewer = " ".join(_rows_by_stage(_declared(stage, "reviewer"))["reflection"].split())
    finally:
        stage.close()
    named = {"{structure}": "structure", "{behaviour}": "behaviour", "{reflection}": "reflection"}

    def now(clause: str) -> str:
        for placeholder, name in named.items():
            clause = clause.replace(placeholder, name)
        return clause

    assert [one for one in _DESIGNER_CLAUSES if now(one) not in designer] == []
    assert [one for one in _REVIEWER_CLAUSES if now(one) not in reviewer] == []
    assert "{" not in designer and "{" not in reviewer


def test_a_custom_two_stage_store_declares_the_split_texts(tmp_path: Path) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"), initial_definition=_TWO, declared_roles=())
    try:
        designer = _rows_by_stage(_declared(stage, "role " + ids.DESIGNER_ID[-4:]))
    finally:
        stage.close()
    assert designer["구조"] == general_text(_STRUCTURE)
    assert designer["동작"] == general_text(_BEHAVIOUR)


# ------------------------------------------------------------------ the topic file


_TOPIC = Path(__file__).resolve().parents[2] / "src/lncontext/skills/software-design/ln-context-plugin/references/writing-nodes.md"


def _section(stage: str) -> str:
    [line] = [one for one in _TOPIC.read_text(encoding="utf-8").splitlines() if one.startswith(f"- **`{stage}`**")]
    return line


def test_the_topic_file_says_the_same_per_stage() -> None:
    assert "It defines the parts; how they connect and run is the `behaviour`'s." in _section("structure")
    behaviour = _section("behaviour")
    for part in ("who enters it, who clears it and the actual command that clears it",
                 "how it acts where it crosses the existing commands", "its failure and recovery paths",
                 "It does not restate the `structure` items in compressed form",
                 "one over the body limit is divided by command or by crossing, not compressed"):
        assert part in behaviour, part
    reflection = _section("reflection")
    for part in ("audits the design consistency of every state, lock and contract the work introduced",
                 "reachable exits", "a clearing path a real call takes", "no deadlock with an existing command",
                 "A defect found there is a `reflection` without a verdict, even when every listed item was built in code."):
        assert part in reflection, part
