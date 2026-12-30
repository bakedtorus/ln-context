"""The role's manual items in the answer to ``declare_roles``.

* each role gets its own item of the manual, letter for letter, and two roles get theirs in manual order;
* an item this context was shown is left out, however often the role changes; a new context and another caller get it;
* a set that holds no role, a refused declaration and an unreadable manual send nothing, and the last two change nothing.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator, List, Sequence, Tuple

import pytest
from stage_definition_stage import definition_of
from stage_definition_stage import stage_id as id_of
from surface_stage import GENERATION, SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.definition_templates import template_guides, template_of
from lncontext.body.designer_stages import designer_stages
from lncontext.body.product_stages import PRODUCT_DEFINITION, product_process_definition
from lncontext.body.role_table import RoleRecord
from lncontext.interface_text import NOTICE_CONTEXT_EPOCH_CLEARED, ROOT_NODE_NO
from lncontext.interface_text import text as general_text
from lncontextservice.hooks import post_tool_dispatch, reminder_hook
from lncontextservice.plugin_skill import PluginSkillError, role_guidance, warm_up_manual
from lncontextservice.surface import role_manual, stage_guides
from lncontextservice.surface.call_attribution import TOOL_USE_META_KEY
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.mcp_server import build_conversation_server, direct_attribution
from lncontextservice.surface.process_narration import ProcessNarration
from lncontextservice.surface.role_manual import role_items
from lncontextservice.surface.stage_guides import followed_template, guide_address, named_text



def _with_names(item: str) -> str:
    for name in ("concept", "structure", "behaviour", "implementation", "integration", "reflection", "idea", "noun"):
        item = item.replace("{" + name + "}", name)
    return item


REVIEWER, DESIGNER, IMPLEMENTER = (_with_names(one) for one in role_items(role_guidance()))


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


@pytest.fixture()
def stage(project: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(project / ".ln_context" / "store.sqlite3"), declared_roles=())
    try:
        yield built
    finally:
        built.close()


def _set(stage: SurfaceStage, *tags: str) -> Dict[str, Any]:
    return stage.write.declare_roles({"role_names": list(tags)})


def _text(answer: Dict[str, Any]) -> Any:
    assert answer["ok"], answer
    items = [one["text"] for one in answer["result"].get("stage_guides", ()) if one["text"].startswith("**")]
    return "\n\n".join(items) or None


def test_the_items_are_the_guidances_own_text_and_the_session_manual_holds_none() -> None:
    guidance = role_guidance()
    for item, heading in zip((REVIEWER, DESIGNER, IMPLEMENTER), role_manual.ROLE_HEADINGS):
        assert item in _with_names(guidance) and item.startswith(heading) and item == item.strip()
    # 세션 매뉴얼은 역할과 상관없는 공통 구조만 싣는다 — 역할 항목은 선언 응답이 나른다.
    for manual in (warm_up_manual(), warm_up_manual("hermes")):
        assert all(heading not in manual for heading in role_manual.ROLE_HEADINGS)
    assert "## Change an existing record" not in IMPLEMENTER
    assert "**Designer**" not in REVIEWER and "**Implementer" not in DESIGNER


@pytest.mark.parametrize(("tags", "expected"), [
    (("designer",), (DESIGNER,)),
    (("reviewer",), (REVIEWER,)),
    (("implementer",), (IMPLEMENTER,)),
    (("designer", "reviewer"), (DESIGNER, REVIEWER)),
    (("implementer", "designer", "reviewer"), (DESIGNER, IMPLEMENTER, REVIEWER)),
])
def test_a_declaration_carries_the_items_of_the_roles_it_holds(
    stage: SurfaceStage, tags: Tuple[str, ...], expected: Tuple[str, ...],
) -> None:
    assert _text(_set(stage, *tags)) == "\n\n".join(expected)


def test_changing_role_back_and_forth_shows_each_item_once(stage: SurfaceStage) -> None:
    assert _text(_set(stage, "designer")) == DESIGNER
    assert _text(_set(stage, "reviewer")) == REVIEWER
    assert _text(_set(stage, "designer")) is None
    assert _text(_set(stage, "reviewer", "implementer")) == IMPLEMENTER  # only what is new
    assert _text(_set(stage, "reviewer", "implementer")) is None
    assert _text(_set(stage, "reviewer")) is None


def test_a_new_context_is_shown_the_item_again_and_the_notice_says_why(project: Path) -> None:
    database = str(project / ".ln_context" / "store.sqlite3")
    stage = SurfaceStage(database, declared_roles=())
    try:
        assert _text(_set(stage, "designer")) == DESIGNER
        assert _text(_set(stage, "designer")) is None
        CompactionMark.beside(database).stamp(2_000_000_000.0)
        unshown = _set(stage, "designer")  # no body was shown before the boundary, so there is no notice to give
        assert _text(unshown) == DESIGNER
        assert NOTICE_CONTEXT_EPOCH_CLEARED not in [one["kind_tag"] for one in unshown.get("notices", ())]
        stage.number_of("a generation", GENERATION, ROOT_NODE_NO)
        CompactionMark.beside(database).stamp(2_000_000_001.0)
        again = _set(stage, "designer")
        # 새 문맥은 쓰기 집합도 비운다 — 다시 선언하면 다시 선다.
        assert _text(again) == DESIGNER and again["result"]["changed_flag"] is True
        assert NOTICE_CONTEXT_EPOCH_CLEARED in [one["kind_tag"] for one in again.get("notices", ())]
        assert _text(_set(stage, "designer")) is None
    finally:
        stage.close()


def test_a_subagent_is_shown_the_item_its_parent_was(project: Path, stage: SurfaceStage) -> None:
    server = build_conversation_server(
        stage.assembly, "ctx-a", attribution=direct_attribution(stage.assembly, "ctx-a"),
    )

    def call(tags: Tuple[str, ...], tool_use: str, agent: str = "") -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "hook_event_name": "PreToolUse", "cwd": str(project), "session_id": "sess-a",
            "tool_name": "mcp__ln-context__declare_roles", "tool_input": {}, "tool_use_id": tool_use,
        }
        if agent:
            payload["agent_id"] = agent
        assert reminder_hook.main("claude", json.dumps(payload)) == 0
        answered = server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "declare_roles", "arguments": {"role_names": list(tags)},
                       "_meta": {TOOL_USE_META_KEY: tool_use}},
        })
        assert answered is not None
        return json.loads(answered["result"]["content"][0]["text"])

    probe = server.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                           "params": {"name": "get_subtree", "arguments": {}}})
    assert probe is not None
    assert post_tool_dispatch.dispatch("claude", json.dumps({
        "hook_event_name": "PostToolUse", "cwd": str(project), "session_id": "sess-a",
        "tool_name": "mcp__ln-context__get_subtree", "tool_input": {},
        "tool_response": probe["result"], "tool_use_id": "bind",
    })) == 0
    assert _text(call(("designer",), "t1")) == DESIGNER
    assert _text(call(("designer",), "t2", agent="ag-1")) == DESIGNER
    assert _text(call(("designer",), "t3")) is None
    assert _text(call(("designer",), "t4", agent="ag-1")) is None


def test_a_set_that_holds_no_role_sends_nothing(stage: SurfaceStage) -> None:
    assert _text(_set(stage)) is None
    assert _text(_set(stage, "reviewer")) == REVIEWER


def test_a_refused_declaration_sends_nothing_and_remembers_nothing(project: Path, stage: SurfaceStage) -> None:
    (project / ".ln_context" / "role_policy.json").write_text(json.dumps({"boundary": "refuse"}), encoding="utf-8")
    assert _text(_set(stage, "implementer")) == IMPLEMENTER
    refused = _set(stage, "reviewer")
    assert refused["ok"] is False and "stage_guides" not in json.dumps(refused)
    unknown = _set(stage, "no_such_stage")
    assert unknown["ok"] is False and "stage_guides" not in json.dumps(unknown)
    (project / ".ln_context" / "role_policy.json").write_text(json.dumps({"boundary": "warn"}), encoding="utf-8")
    assert _text(_set(stage, "reviewer")) == REVIEWER


def test_the_items_follow_the_product_s_stages_whatever_the_role_is_called(tmp_path: Path) -> None:
    """항목은 제품의 stage 를 쓰는 역할의 것이고, 이름은 지금 이름으로 선다."""
    stages = tuple(
        replace(one, name="반성") if one.stage_id == ids.REFLECTION_ID else one for one in PRODUCT_DEFINITION.stages
    )
    closer = RoleRecord("role_closer0000", "closer", (ids.REFLECTION_ID,), (), ())
    stage = SurfaceStage(
        str(tmp_path / "vault.sqlite3"), initial_definition=replace(PRODUCT_DEFINITION, stages=stages, roles=(closer,)),
        declared_roles=(),
    )
    try:
        text = _text(_set(stage, "closer"))
        assert text.startswith("**Reviewer** — writes `반성`") and "{" not in text
    finally:
        stage.close()


def test_a_store_of_other_stages_gets_the_general_text_of_each_place() -> None:
    """제 이름을 쓰는 저장소의 stage 는 성격과 자리의 일반 글이다 — 소프트웨어용 글이 가지 않는다."""
    definition = definition_of(("프로젝트", "세대", "컨셉", "구조", "동작", "구현", "시험", "반성"))
    process = definition.process_definition()
    texts = {one.name: followed_template(process, one.stage_id) for one in definition.stages[1:]}
    assert texts["세대"].startswith("This stage divides the work")
    assert texts["컨셉"].startswith("This stage holds what was decided")
    assert texts["시험"].startswith("This stage shows that the work above it")
    assert texts["반성"].startswith("This stage closes its chain")
    # 설계 stage 가 셋인 사슬이라 결정 바로 아래는 구조의 글, 설계 stage 아래는 동작의 글이다.
    assert texts["구조"] == general_text("tool.stage_guide.general.design_structure")
    assert texts["동작"] == texts["구현"] == general_text("tool.stage_guide.general.design_behaviour")
    assert texts["구조"].startswith("This stage takes the one above") and texts["동작"].startswith("This stage takes the one above")
    assert all("**" not in one for one in texts.values())


def test_every_stage_of_the_product_has_its_own_text() -> None:
    process = PRODUCT_DEFINITION.process_definition()
    for one in PRODUCT_DEFINITION.stages[1:]:
        template = followed_template(process, one.stage_id)
        assert not template.startswith("This stage divides") and "This stage holds what was decided" not in template
        assert "{" not in named_text(template, process.names()), one.name


def test_stages_of_one_text_share_one_row(stage: SurfaceStage) -> None:
    rows = _set(stage, "designer")["result"]["stage_guides"]
    assert [row["stage_names"] for row in rows] == [
        ["generation"], ["idea"], ["idea_reflection", "probe_reflection", "noun_reflection"], ["probe"],
        ["concept", "structure", "behaviour"], ["noun"],
    ]
    assert {row["source_tag"] for row in rows} == {"follows"}
    assert not any("base_changed_flag" in row for row in rows)


def test_an_unreadable_manual_ends_loudly_and_the_writing_set_does_not_change(
    stage: SurfaceStage, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set(stage, "implementer")

    def unreadable(*_: Any) -> str:
        raise PluginSkillError("the plugin skill could not be read")

    with monkeypatch.context() as broken:
        broken.setattr(stage_guides, "role_guidance", unreadable)
        with pytest.raises(PluginSkillError, match="could not be read"):
            _set(stage, "reviewer")
        assert _text(_set(stage)) is None  # a caller without a role reads no manual
    assert _text(_set(stage, "reviewer")) == REVIEWER


@pytest.mark.parametrize("manual", [
    "no section",
    "# Work by role\n\n**Reviewer** — a\n\n**Designer** — b\n",
    "# Work by role\n\n**Designer** — b\n\n**Reviewer** — a\n\n**Implementer and tester** — c\n",
    "# Work by role\n\n**Reviewer** — a\n\n**Reviewer** — a\n\n**Designer** — b\n\n**Implementer and tester** — c\n",
    "# Work by role\n\n# Work by role\n",
])
def test_a_manual_of_another_shape_is_refused(manual: str) -> None:
    with pytest.raises(PluginSkillError):
        role_items(manual)


def test_a_changed_text_has_another_address() -> None:
    row = {"source_tag": "follows", "text": DESIGNER, "stage_names": ["concept"]}
    assert guide_address(row) != guide_address({**row, "text": DESIGNER + "x"})
    assert guide_address(row) != guide_address({**row, "source_tag": "custom"})
    assert guide_address(row) != guide_address({**row, "base_changed_flag": True})
    assert guide_address(row) == guide_address({**row, "stage_names": ["결정"]})


# The clauses of «Work by role» as dc447fd00 carried them, before the role items moved to references/roles.md.
# Left out: M.060, M.061, M.064, M.068 and M.069, which later decisions changed on purpose, and M.100 to
# M.102 of «Work that waits», which the move worded again (R.019, R.056, R.063). Every other clause still stands.
_MOVED_CLAUSES: Tuple[Tuple[str, str], ...] = (
    ('M.048', 'When the person states a decision, test it at once on real paths (empty state, new session, other hosts, size) and raise problems then.'),
    ('M.052', '`implementation` is also logical implementation, and `integration` logical proof: work that builds no code (checking an old design against newer work, a thought experiment) still goes behaviour → `implementation` (the propositions the conclusion rests on) → `integration` (their proof from nodes, code and tests) → `reflection`.'),
    ('M.053', 'Never park such a finding in an `idea` for lack of an integration.'),
    ('M.054', 'When a concept or design proves wrong or newer work overtakes it, close it, not leave it beside the new one: write the analysis down its own chain as far as it reaches (when newer work answers it, each stage under it says how that work answers each part, citing the newer same-stage node; references/shared-work.md), end in an integration or reflection, commit the reconsidered decision or design as a new node citing it, and supersede the old node with it before writing under it (references/changing-records.md).'),  # its two pointers moved with HOW_TO_USE
    ('M.055', '**Reviewer** — writes `reflection` on checked work under an `integration`.'),
    ('M.056', 'Compare what was built with every decision from the `concept` down (`get_upstream_report` gathers them), not only with the parent.'),
    ('M.057', 'Check only tests the design names as finishing conditions or the implementer added in scope, built and passing; a concept decision missing from the design or the build is the only test requirement.'),
    ('M.058', 'Write the commit and the test results in the body.'),
    ('M.059', 'A test no design names is not a review target: its absence holds no verdict.'),
    ('M.062', 'A risk measurable only after deployment goes in an open same-stage sibling, and the verdict covers what can be checked now.'),
    ('M.063', 'A failure in an area this work does not touch: record it as a reflection on that area; it does not hold this verdict.'),
    ('M.065', "Cases marked as problems in the reviewed chain's `integration` nodes, and problems found in review, go into reflections; design changes are raised from those."),
    ('M.066', '**Designer** — writes `concept`, `structure`, `behaviour`.'),
    ('M.067', 'Every design node states, finite and checkable, what it covers, its scope and the condition that finishes it: a `structure` its parts and relations, what it holds and leaves out, and the check that its invariants hold; a `behaviour` its operation, the conditions and inputs it handles and what it does not, and the check that each branch and refusal acts as written; each also recommends the proof strength it needs, such as specified tests.'),
    ('M.070', 'Narrowing that scope within your own design is yours: commit it now, even when asked to wait for approval.'),
    ('M.071', "Narrowing what a `concept` decided is the person's: ask, and commit no design that narrows it."),
    ('M.072', 'Cite the reflection in `cited_nos`, and in `followed_up_reflection_nos` when the work takes over all of it.'),
    ('M.073', 'An open design leaf overtaken by newer work is on your agenda too: have its chain written as above, then supersede it.'),
    ('M.074', 'Whether new work adds or replaces, the links show.'),
    ('M.075', 'Put what you leave out in an open same-stage sibling (`sibling_complement_nos`), not only in a sentence.'),
    ('M.076', 'When a premise above changes, judge again what rests on it.'),
    ('M.077', '**Implementer and tester** — write `implementation`, `integration`.'),
    ('M.078', 'Build and test each design in its own chain: an `implementation` under the design, an `integration` under that; additional work gets its own chain.'),
    ('M.079', 'Run only the unit tests your work touches and the boundary gates, never the full suite, even when asked to.'),
    ('M.080', 'A problem your own change did not cause: commit its case (a test case or a logical explanation) as an `integration` under your work, state in it that it is a problem, and return to your work.'),
    ('M.081', 'Write no reflection (the reviewer does) and do not change the design yourself.'),
    ('M.082', 'Fix within this work a defect your own change made.'),
)


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_every_clause_the_move_kept_still_stands_in_the_guidance_or_the_session_manual() -> None:
    here = _flat(_with_names(role_guidance())) + " " + _flat(warm_up_manual())
    missing = [clause_id for clause_id, text in _MOVED_CLAUSES if text not in here]
    assert missing == []


def test_the_designer_and_the_implementer_items_carry_the_two_clauses_the_move_had_dropped() -> None:
    assert "Whether new work adds or replaces, the links show." in _flat(DESIGNER)
    assert "(checking an old design against newer work, a thought experiment)" in _flat(IMPLEMENTER)


def test_a_product_text_that_names_a_stage_the_store_has_not_is_not_followed() -> None:
    """일부만 제품의 stage 를 쓰는 정의에 없는 stage 를 부르는 글은 나가지 않는다 — 일반 글이다."""
    part = definition_of(("root", "division", "kept", "closing"), ids={"closing": ids.REFLECTION_ID})
    text = followed_template(part.process_definition(), ids.REFLECTION_ID)
    assert text.startswith("This stage closes its chain")


# ------------------------------------------------------------------ 컨셉부터 읽는다

_FROM_THE_TOP = "a list by time, or a run of recent numbers, only tells which chain moved."


@pytest.mark.parametrize("item", [REVIEWER, DESIGNER, IMPLEMENTER], ids=["reviewer", "designer", "implementer"])
def test_every_role_reads_a_chain_from_its_concept_down(item: str) -> None:
    assert f"Read a chain from its `concept` down: {_FROM_THE_TOP}" in _flat(item)
    # 설계자에게는 전체를 나누라는 줄이 먼저다.
    own = 2 if item is DESIGNER else 1
    assert item.split("\n")[own].startswith("- Read a chain from its `concept` down")


def test_the_designer_reads_what_a_reflection_stands_on_before_designing_from_it() -> None:
    said = _flat(DESIGNER)
    assert (
        "Before you design from a `reflection`, or say what should change because of it, read in this context the `concept` "
        "and the designs it stands on; `get_nodes` gives them with it."
    ) in said
    assert "Say what an existing decision or design holds only from a sentence of it you have read in this context." in said
    assert (
        "A reviewer's `reflection` can contain false claims, misreadings, or fabricated findings: never take its claims at "
        "face value; inspect the code, tests, logs, and existing records directly and reinterpret the finding as the "
        "designer before deciding what, if anything, should change."
    ) in said
    assert said.index("Before you design from a") < said.index("A reviewer's `reflection` can contain false claims")
    assert said.index("A reviewer's `reflection` can contain false claims") < said.index(
        "Every reflection without a verdict is on your agenda"
    )
    for other in (REVIEWER, IMPLEMENTER):
        assert "Before you design from a" not in other and "Say what an existing decision" not in other
        assert "false claims, misreadings, or fabricated findings" not in other


def test_the_declaration_of_the_designer_warns_to_verify_and_reinterpret_reviewer_reflections(stage: SurfaceStage) -> None:
    stage.new_reading_context()
    said = _flat(str(_text(_set(stage, "designer"))))
    assert "A reviewer's `reflection` can contain false claims, misreadings, or fabricated findings" in said
    assert "reinterpret the finding as the designer" in said


def test_the_designer_eliminates_exception_cases_by_root_cause_redesign(stage: SurfaceStage) -> None:
    clause = (
        "Aim for practical, root-cause solutions: before adding branches or guards for an edge or exception case, "
        "redesign the structure or boundary so that the case cannot arise in the same use case, reserving explicit "
        "error handling for genuinely unavoidable external failures."
    )
    assert clause in _flat(DESIGNER)
    for other in (REVIEWER, IMPLEMENTER):
        assert "Aim for practical, root-cause solutions" not in other
    stage.new_reading_context()
    assert clause in _flat(str(_text(_set(stage, "designer"))))


def test_all_roles_keep_core_simple_and_separate_layers_by_role_and_concern(stage: SurfaceStage) -> None:
    expected = {
        "reviewer": (
            REVIEWER,
            "Check that the core implementing the essential concept stays simple and that exception handling and "
            "auxiliary responsibilities are separated into upper layers and distinct objects by role and concern "
            "rather than piled into the core.",
        ),
        "designer": (
            DESIGNER,
            "Keep the core that implements the essential concept minimal and simple, separating exception handling "
            "and auxiliary responsibilities into upper layers so objects and layers are cleanly divided by role and "
            "concern rather than accumulating branches inside the core.",
        ),
        "implementer": (
            IMPLEMENTER,
            "Keep the core implementing the essential concept simple while placing exception handling and auxiliary "
            "responsibilities in upper layers and separate objects divided by role and concern.",
        ),
    }
    for role, (item, clause) in expected.items():
        assert clause in _flat(item), role
        stage.new_reading_context()
        assert clause in _flat(str(_text(_set(stage, role)))), role


def test_the_declaration_brings_those_sentences(stage: SurfaceStage) -> None:
    for role in ("reviewer", "designer", "implementer"):
        stage.new_reading_context()
        assert _FROM_THE_TOP in _flat(str(_text(_set(stage, role)))), role


@pytest.mark.parametrize("place", ["decision", "proof", "closing", "design", "design_structure", "design_behaviour", "other"])
def test_the_general_text_says_it_too(place: str) -> None:
    assert f"Read a chain from its decision down: {_FROM_THE_TOP}" in general_text(f"tool.stage_guide.general.{place}")
    assert _FROM_THE_TOP not in general_text("tool.stage_guide.general.division")


@pytest.mark.parametrize("name", ["project", "research"])
def test_every_guide_of_a_template_but_the_division_says_it(name: str) -> None:
    template = template_of(name)
    divisions = {one.stage_id for one in template.definition.stages if one.kind == "division"}
    decisions = [one.stage_id for one in template.definition.stages if one.kind == "decision"]
    assert divisions and decisions
    for stage_id, said in template.guides.items():
        sentence = "Read a chain from its {" + decisions[0] + "} down: " + _FROM_THE_TOP
        assert (sentence in said) is (stage_id not in divisions)


# ------------------------------------------------------------------ 설계의 밀도와 크기

_DENSITY = (
    "Write a design in enough detail that the implementer has nothing to interpret: what it acts on, the names and texts a "
    "caller sees, the values, the order, what each condition and input leads to, every refusal and what it returns, and what "
    "stays as it is.",
    "A sentence that can be built in two ways that act differently is not finished: write which.",
    "How the code is laid out inside a module is the implementer's.",
    "Name each thing so that a newcomer can tell from the name alone what it is and what sets it apart from others like it.",
    "Name an operation by its verb, its object and the condition that sets it apart.",
    "Call the same object by the same word in every name.",
    "If an argument would choose between two kinds of work, make two operations.",
    "Use the standard terms of the field, not words known only in this project.",
    "A name may be as long as it needs to be.",
)
_SIZE = (
    "That is why a design has two stages: a `structure` describes the parts within its `concept`, and each `behaviour` takes "
    "one operation, small enough to be written out in full in one node.",
    "When it does not fit, divide the `behaviour` rather than leave detail out, and divide the `structure` when it would hold "
    "more of them than a parent may.",
    "A body over its limit may hold more than one item: do not shorten it, give each item a node of its own.",
)

_WHOLE = (
    "You are the architect: above all keep the conceptual integrity of the whole.",
    "Divide the whole by responsibility into modules, and say of each what it is responsible for, what it offers the others and "
    "which way it depends.",
    "Concepts are structured too: a child `concept` is one part its parent `concept` is divided into, in more detail or more "
    "concretely, and the division is made before anything is written in it.",
    "A decision without a place, or concepts that form a line, means the concepts have not been classified into modules: "
    "classify them first.",
    "Put each decision where its responsibility is, not after the one it was said after, nor with what it resembles or where "
    "there is room.",
    "A `structure` stands under a `concept` that is one module, and describes the structure of that one only.",
)


_OPEN = (
    "When the `concept` leaves something open, search the internet and earlier research where you can and choose on your best "
    "effort the typical best practice of commercial products in the field.",
    "When the field itself argues over it, as a policy or a direction, it is the person's: show them the choices compared, with "
    "what conflicts between them.",
    "When it is so new that there is neither a typical practice nor a debate in the field, with nothing on the internet and no "
    "earlier research, it is frontier research: talk it through with the person to break new ground together.",
    "When your own designs conflict, between two or with an earlier one, show the person a comparison of which to put first.",
    "When a design or a new decision would change what the person decided earlier, say what changes and ask them to confirm "
    "that the earlier decision should change this way, not as one of two equal choices; once they confirm, supersede the "
    "earlier decision with the new one.",
)
_OPEN_OF_A_STAGE = (
    "leaves something open, the internet and earlier research are searched where that can be done, and the typical best practice "
    "of commercial products in the field is chosen on best effort. When the field itself argues over it, as a policy or a "
    "direction, it is put to the person with the choices compared. When designs conflict, between two or with an earlier one, a "
    "comparison of which to put first is put to the person. When a design or a new decision would change what the person "
    "decided earlier, the change is said and the person is asked to confirm that the earlier decision should change this way, "
    "not offered as one of two equal choices; once confirmed, the earlier decision is superseded by the new one. What is so "
    "new that there is "
    "neither a typical practice nor a debate in the field, with nothing on the internet and no earlier research, is frontier "
    "research, talked through with the person to break new ground together."
)


def test_the_designer_is_first_told_to_divide_the_whole() -> None:
    """설계자 글의 첫 목록 줄이고 여섯 문장이 이 차례이며, 다른 역할의 글에는 없다."""
    assert f"**Designer** — writes `concept`, `structure`, `behaviour`. - {' '.join(_WHOLE)} - Read a chain from" in _flat(DESIGNER)
    assert not [one for one in _WHOLE for other in (REVIEWER, IMPLEMENTER) if one in _flat(other)]
    # 이 줄은 사람에게 보이라고 하지 않는다.
    assert "person" not in " ".join(_WHOLE)


def test_the_declaration_of_the_designer_brings_the_whole_first(stage: SurfaceStage) -> None:
    said = _flat(str(_text(_set(stage, "designer"))))
    assert said.index(" ".join(_WHOLE)) < said.index("Every design node states")


def test_no_text_leaves_the_division_into_modules_to_a_structure_or_a_generation_to_a_version_alone() -> None:
    """나누는 일은 컨셉의 것이고 구조는 그 안의 부분을 말하며, 세대는 모듈×메이저 판이다."""
    root = Path(__file__).resolve().parents[2]
    places = [root / "src/lncontext/interface_text.py", *sorted((root / "src/lncontext").rglob("*.md"))]
    said = {place: _flat(place.read_text(encoding="utf-8")) for place in places}
    gone = ("divides its `{concept}` into parts", "divides the `concept` into parts", "Divides its concept into parts",
            "How the code is laid out is", "How the code is laid out belongs", "major-version divider", "The major version")
    assert not [(place.name, part) for place, text in said.items() for part in gone if part in text]
    assert "A `{generation}` is a module at a major version." in said[root / "src/lncontext/interface_text.py"]
    assert '"{generation}" — a module at a major version.' in said[root / "src/lncontext/interface_text.py"]
    assert "a module at a major version" in said[root / "src/lncontext/skills/software-design/ln-context-plugin/references/writing-nodes.md"]


def test_every_text_on_the_relation_of_concepts_speaks_of_parent_and_child() -> None:
    """자식 컨셉은 부모 컨셉을 나눈 일부의 더 자세한 내용이고, 방향으로도 «다시 정하는 컨셉»으로도 말하지 않는다."""
    root = Path(__file__).resolve().parents[2]
    places = [root / "src/lncontext/interface_text.py", *sorted((root / "src/lncontext").rglob("*.md"))]
    said = {place: _flat(place.read_text(encoding="utf-8").replace("\\n", " ").replace('" "', "")) for place in places}
    gone = ("divides or redefines", "redefines its order", "divides an upper concept", "new upper concept", "under another concept",
            "under another `concept`", "one under another", "parts under one `{concept}`", "concept that divides")
    assert not [(place.name, part) for place, text in said.items() for part in gone if part in text]
    prose = _flat(ProcessNarration(product_process_definition()).default_prose())
    assert ("A concept may be the child of another concept: a child concept is one part its parent is divided into, in more detail "
            "or more concretely.") in prose
    assert "a child {stage_tag} is one part its" in said[root / "src/lncontext/interface_text.py"]
    assert general_text("tool.stage_guide.general.decision").count(
        "a child decision is one part its parent is divided into, in more detail or more concretely.") == 1
    assert ("A child concept is one part its parent concept is divided into, in more detail or more concretely."
            in said[root / "src/lncontext/skills/software-design/ln-context-plugin/references/writing-nodes.md"])
    assert "Move a concept, with its whole subtree, to another parent, a concept or a generation;" in said[root / "src/lncontext/interface_text.py"]


def test_the_designer_settles_by_best_practice_and_puts_policies_and_conflicts_to_the_person() -> None:
    """크기의 줄 바로 다음의 한 줄이고 네 문장이 이 차례다."""
    said = _flat(DESIGNER)
    assert f"{_SIZE[-1]} - {' '.join(_OPEN)} - Before you design from a" in said
    assert not [one for one in _OPEN for other in (REVIEWER, IMPLEMENTER) if one in _flat(other)]
    # 빈자리와 best practice 를 나란한 두 조건으로 쓴 옛 문장과, 무엇에 걸리는지 흐리던 찾기의 문장과 첫 문장에 이어지지
    # 않던 둘째 문장은 어느 글에도 없다.
    texts = [_flat(one) for one in (DESIGNER, REVIEWER, IMPLEMENTER)] + [general_text("tool.stage_guide.general.design")]
    texts += list(template_guides().values()) + [
        one.read_text(encoding="utf-8") for one in sorted((Path(__file__).resolve().parents[2] / "src/lncontext/skills/software-design/ln-context-plugin/references").glob("*.md"))]
    # 올리는 법의 조항은 선언 응답의 정책 글이 대신한다.
    for old in (
        "have a typical best practice for it", "leaves open is settled by", "before you say so", "before that is said",
        "Where it takes a policy", "leaves something open, choose", "leaves something open, the typical",
        "Until they decide, commit no design", "When decisions conflict", "or when decisions conflict",
    ):
        assert not [one for one in texts if old in one], old
    # 상충의 비교안은 설계자의 설계 사이의 것이고, 결정을 바꾸면 그 변경의 확인을 받는다.
    # 컨셉을 좁히는 것을 묻는 조항은 그대로다.
    assert "Narrowing what a `concept` decided is the person's: ask, and commit no design that narrows it." in said


def test_the_declaration_of_the_designer_brings_what_is_put_to_the_person(stage: SurfaceStage) -> None:
    said = _flat(str(_text(_set(stage, "designer"))))
    assert all(one in said for one in _OPEN)


def test_the_installer_help_says_where_the_asking_policy_is_and_what_its_values_mean() -> None:
    """The asking policy's file and values stand in the installer's profile-home topic; the
    designer's guidance and the declaration's policy text carry the rest (HOW_TO_USE 2.6 is gone)."""
    root = Path(__file__).resolve().parents[2]
    said = _flat((root / "src/lninstallbase/help_topics/profile-home.txt").read_text(encoding="utf-8"))
    for one in ("designer_asking_policy.json", "together_at_end", "each_as_met", "explicit_only", "unless_denied", "profile home",
                "Hermes reads only the code default and the project file", "no tool changes them"):
        assert one in said, one


def test_the_designer_writes_densely_and_takes_one_operation_at_a_time() -> None:
    """이 문장들이 이 차례로, 범위 조항 뒤와 반성 조항 앞에 이어져 선다."""
    said = _flat(DESIGNER)
    assert f"{' '.join(_DENSITY)} - {' '.join(_SIZE)}" in said
    assert said.index("Every design node states") < said.index(_DENSITY[0])
    assert said.index(_SIZE[-1]) < said.index("Before you design from a")


@pytest.mark.parametrize("item", [REVIEWER, IMPLEMENTER], ids=["reviewer", "implementer"])
def test_the_other_roles_do_not_carry_them(item: str) -> None:
    assert not [one for one in (*_DENSITY, *_SIZE) if one in _flat(item)]


def test_no_text_an_agent_reads_takes_an_over_long_body_for_more_than_one_item() -> None:
    """사용자의 말은 «여지가 있으므로»다 — 넘쳤다는 사실을 항목이 여럿이라는 사실로 바꾸지 않는다."""
    root = Path(__file__).resolve().parents[2]
    places = [*sorted((root / "src" / "lncontext").rglob("*.md")), root / "src/lncontext/interface_text.py"]
    said = {place: _flat(place.read_text(encoding="utf-8")) for place in places}
    assert [place for place, text in said.items() if "holds more than one item" in text] == []
    assert len([place for place, text in said.items() if "may hold more than one item" in text]) == 2


def test_only_the_designer_s_item_says_how_to_name() -> None:
    """이름의 조항은 설계자 안내에만 선다 — 일반 글, template, 도구 설명, HOW_TO_USE 는 말하지 않는다."""
    root = Path(__file__).resolve().parents[2]
    places = [
        root / "src/lncontext/interface_text.py", *sorted((root / "src" / "lncontext").rglob("*.md")),
        *sorted((root / "src" / "lncontext" / "definition_templates").glob("*.json")),
    ]
    said = {place: _flat(place.read_text(encoding="utf-8")) for place in places}
    for part in _DENSITY[3:]:
        assert [place.name for place, text in said.items() if part in text] == ["roles.md"], part
    gone = ("its name shows what it is", "share its word", "told apart by their conditions", "none coined here", "that is its own.")
    assert not [(place, part) for place, text in said.items() for part in gone if part in text]
    # ln-context 만의 낱말 규칙은 프로젝트의 API 이름 규칙이라 옮기지 않는다.
    naming = " ".join(_DENSITY[3:])
    assert not [word for word in ("get_", "by_", "if_", "un-", "_no", "_text", "leaf", "subtree", "draft") if word in naming]


def test_the_declaration_of_the_designer_brings_them_under_the_names_of_now(stage: SurfaceStage) -> None:
    said = _flat(str(_text(_set(stage, "designer"))))
    assert all(one in said for one in (*_DENSITY, *_SIZE))
    stage.new_reading_context()
    for role in ("reviewer", "implementer"):
        assert _DENSITY[0] not in _flat(str(_text(_set(stage, role))))


def test_the_general_text_of_a_designer_s_stage_says_it_and_no_other_does() -> None:
    """밀도는 설계자의 문면이다 — 일반 글에서도 설계자의 stage 가 받는 글만 말한다."""
    sentence = (
        "It is written in enough detail that whoever does the stage below has nothing to interpret, and takes a part small "
        "enough for that: a wider one is divided into nodes beside it."
    )
    said = general_text("tool.stage_guide.general.design")
    settled = f"When its decision {_OPEN_OF_A_STAGE}"
    assert said.replace(f" {sentence} {settled}", "") == general_text("tool.stage_guide.general.other")
    assert said.index("what will show that it is finished.") < said.index(sentence) < said.index("Read a chain from its decision down")
    for place in ("division", "decision", "proof", "closing", "other"):
        assert "nothing to interpret" not in general_text(f"tool.stage_guide.general.{place}")
        assert "leaves something open" not in general_text(f"tool.stage_guide.general.{place}")
        assert "frontier research" not in general_text(f"tool.stage_guide.general.{place}")


_OWN_CHAIN = ("프로젝트", "세대", "컨셉", "구조", "동작", "구현", "시험", "반성", "창고")
_OWN_TABLE = {
    "프로젝트": ("세대", "창고"), "세대": ("컨셉",), "컨셉": ("구조",), "구조": ("동작",), "동작": ("구현",), "구현": ("시험",),
    "시험": ("반성",), "반성": (), "창고": ("창고",),
}


def _who_reads_the_density(*roles: RoleRecord) -> List[str]:
    """제 이름의 사슬에서 밀도의 문장을 선언의 글로 받는 stage 들."""
    kinds = {"세대": "division", "컨셉": "decision", "시험": "proof"}
    definition = definition_of(_OWN_CHAIN, _OWN_TABLE, kinds=kinds, roles=roles)
    process = definition.process_definition()
    return [one.name for one in definition.stages[1:] if "nothing to interpret" in followed_template(process, one.stage_id)]


def _role_of(which: str, writes: Sequence[str], orders_work: bool = False) -> RoleRecord:
    return RoleRecord(which, f"role {which[-4:]}", writes=tuple(id_of(one) for one in writes), confronts=(), todo=(),
                      orders_work=orders_work)


def test_the_stages_of_the_implementer_and_the_storehouse_do_not_read_the_density() -> None:
    designer = _role_of(ids.DESIGNER_ID, ("세대", "컨셉", "구조", "동작", "창고"), orders_work=True)
    assert _who_reads_the_density(
        designer, _role_of(ids.IMPLEMENTER_ID, ("구현", "시험")), _role_of(ids.REVIEWER_ID, ("반성",))) == ["구조", "동작"]


def test_a_stage_the_implementer_writes_too_does_not_read_the_density() -> None:
    designer = _role_of(ids.DESIGNER_ID, ("세대", "컨셉", "구조", "동작", "창고"), orders_work=True)
    assert _who_reads_the_density(designer, _role_of(ids.IMPLEMENTER_ID, ("동작", "구현", "시험", "반성"))) == ["구조"]


def test_where_no_role_orders_the_work_no_general_text_says_the_density() -> None:
    assert _who_reads_the_density(_role_of(ids.DESIGNER_ID, ("세대", "컨셉", "구조", "동작", "구현", "시험", "반성", "창고"))) == []


@pytest.mark.parametrize("name", ["software_design", "project", "research"])
def test_only_the_designer_s_stages_of_a_template_read_the_density(name: str) -> None:
    process = template_of(name).definition.process_definition()
    heard = {one.stage_id for one in template_of(name).definition.stages[1:]
             if "nothing to interpret" in followed_template(process, one.stage_id)}
    assert heard and heard <= set(designer_stages(process))


@pytest.mark.parametrize(("name", "stage_id", "sentence"), [
    ("project", "stg_erz1w15q5n", "A plan is written in enough detail that whoever carries it out has nothing to interpret, and "
     "takes a part small enough for that: a wider one is divided into plans beside it."),
    ("research", "stg_fnasxrm1ks", "A method is written in enough detail that whoever follows it has nothing to interpret, and "
     "takes a part small enough for that: a wider one is divided into methods beside it."),
])
def test_the_plan_and_the_method_of_a_template_say_it(name: str, stage_id: str, sentence: str) -> None:
    guides = template_of(name).guides
    assert guides[stage_id].index(sentence) < guides[stage_id].index("Read a chain from its")
    assert [one for one, said in guides.items() if "nothing to interpret" in said] == [stage_id]
    decision = next(one.stage_id for one in template_of(name).definition.stages if one.kind == "decision")
    assert f"{sentence} When its {{{decision}}} {_OPEN_OF_A_STAGE} Read a chain from its" in guides[stage_id]
    assert [one for one, said in guides.items() if "leaves something open" in said or "frontier research" in said] == [stage_id]
