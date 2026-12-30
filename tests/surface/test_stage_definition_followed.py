"""정의의 판은 부를 때마다 읽힌다 — 재기동 없이, 한 호출은 한 판으로."""

from __future__ import annotations

import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from stage_definition_stage import lay
from surface_stage import CONCEPT, STOREHOUSE, SurfaceStage, notices_of

from lncontext.body import product_stage_ids as ids
from lncontext.body.body_assembly import attach_body_context
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.stage_definition import CustomText, StageDefinition
from lncontext.body.stage_definition_apply import DefinitionMovedUnderApply, lay_definition
from lncontextservice.surface.role_gate import RoleGate

CHANGED = "stage_definition_changed"


def renamed(definition: StageDefinition, stage_id: str, name: str) -> StageDefinition:
    return replace(definition, stages=tuple(
        replace(one, name=name) if one.stage_id == stage_id else one for one in definition.stages
    ))


@pytest.fixture
def path(tmp_path: Path) -> str:
    return str(tmp_path / "store.sqlite3")


@pytest.fixture
def stage(path: str) -> Iterator[SurfaceStage]:
    built = SurfaceStage(path)
    try:
        yield built
    finally:
        built.close()


def _draft(stage: SurfaceStage, name: str, parent: int) -> Dict[str, Any]:
    answer: Dict[str, Any] = stage.write.create_draft({
        "summary_text": "요지", "body_text": "본문", "stage_name": name, "parent_no": parent,
    })
    return answer


def test_another_process_renames_a_stage_and_this_one_uses_the_name_at_once(stage: SurfaceStage, path: str) -> None:
    # idea 의 이름을 바꾼다 — concept 의 초안은 이름이 바뀌어도 그 전용 문으로만 열린다.
    generation = ROOT_ITEM_NO
    concept = stage.number_of("착상", STOREHOUSE, generation)
    program = (
        "import sys, time\n"
        "from dataclasses import replace\n"
        "from lncontext.body.body_assembly import attach_body_context\n"
        "from lncontext.body.stage_definition_apply import lay_definition\n"
        "ctx = attach_body_context(sys.argv[1])\n"
        "latest = ctx.stage_definitions().latest()\n"
        "stages = tuple(replace(one, name='방향') if one.name == 'idea' else one for one in latest.definition.stages)\n"
        "ctx.begin_immediate()\n"
        "lay_definition(ctx, replace(latest.definition, stages=stages), latest.revision_no, time.time(), 'peer')\n"
        "ctx.commit()\n"
        "ctx.close()\n"
    )
    source = Path(__file__).resolve().parents[2] / "src"
    subprocess.run([sys.executable, "-c", program, path], check=True, env={"PYTHONPATH": str(source)}, timeout=60)

    read = stage.read.get_nodes({"node_nos": [concept]})
    assert read["result"]["entries"][0]["item"]["stage_tag"] == "방향"
    assert _draft(stage, "방향", generation)["ok"]
    refused = _draft(stage, "idea", generation)
    fault = refused["rejection"]["faults"][0]
    assert (fault["argument_name"], fault["expected"], fault["actual"]) == ("stage_name", ["방향"], "idea")


def test_the_first_answer_after_a_change_says_it_once_per_conversation(stage: SurfaceStage, path: str) -> None:
    lay(path, lambda one: renamed(one, ids.CONCEPT_ID, "방향"))
    first = stage.read.get_subtree({})
    (notice,) = notices_of(first, CHANGED)
    assert notice["renamed"] == [["concept", "방향"]] and notice["added"] == [] and notice["retired"] == []
    assert "names now" in notice["message_text"]
    assert notices_of(stage.read.get_subtree({}), CHANGED) == ()
    assert notices_of(_draft(stage, "방향", stage.generation()), CHANGED) == ()


def test_a_change_of_texts_or_the_consultation_alone_is_not_announced(stage: SurfaceStage, path: str) -> None:
    lay(path, lambda one: replace(
        one, consultation="kept", custom_texts={ids.IDEA_ID: CustomText("우리의 글", "0" * 16)},
    ))
    assert notices_of(stage.read.get_subtree({}), CHANGED) == ()


def test_a_change_of_roles_names_what_else_changed(stage: SurfaceStage, path: str) -> None:
    lay(path, lambda one: replace(one, roles=one.roles[:2]))
    (notice,) = notices_of(stage.read.get_subtree({}), CHANGED)
    assert (notice["renamed"], notice["added"], notice["retired"], notice["others"]) == ([], [], [], ["roles"])


def test_an_open_draft_survives_a_rename_and_commits_unchanged(stage: SurfaceStage, path: str) -> None:
    opened = stage.draft("요지", CONCEPT, stage.generation())
    lay(path, lambda one: renamed(one, ids.CONCEPT_ID, "방향"))
    committed = stage.write.commit_draft({
        "draft_no": opened["result"]["draft_no"], "parent_no": stage.generation(), "author_text": "시험",
    })
    assert committed["ok"], committed
    assert committed["result"]["stage_tag"] == "방향"


def test_a_definition_applied_between_judging_and_writing_writes_nothing(
    stage: SurfaceStage, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    generation = stage.generation()
    stage.subject_noun()  # concept 초안의 주어는 먼저 세운다 — 거절된 호출이 번호를 쓰지 않는 것을 잰다.
    before = attach_body_context(path)
    largest = before.projection().tree_survey(ROOT_ITEM_NO).each()[-1].item_no
    before.close()
    laid: list[int] = []
    judge = RoleGate.judge_write

    def judged_then_moved(self: RoleGate, *arguments: Any, **keywords: Any) -> Any:
        if not laid:
            laid.append(lay(path, lambda one: renamed(one, ids.PROBE_ID, "관측")))
        return judge(self, *arguments, **keywords)

    monkeypatch.setattr(RoleGate, "judge_write", judged_then_moved)
    refused = stage.draft("요지", CONCEPT, generation)
    fault = refused["rejection"]["faults"][0]
    assert (fault["code"], fault["reason_tag"]) == ("RETRY_SAME", "definition_changed")
    assert "Retry the same call" in fault["manual_text"]
    assert notices_of(refused, CHANGED) == ()  # the call was judged and answered by the revision it began with
    again = stage.draft("요지", CONCEPT, generation)
    assert again["ok"], again
    assert int(again["result"]["draft_no"]) == largest + 1  # the refused call took no number


def test_a_change_of_what_closes_a_node_folds_the_states_again(stage: SurfaceStage, path: str) -> None:
    idea = stage.number_of("아이디어", STOREHOUSE)
    closing = stage.number_of("닫음", "idea_reflection", idea)
    # The closing no longer closes: idea_reflection gets a stage after it, so a node on it is no end of the chain.
    lay(path, lambda one: replace(one, transitions={**one.transitions, ids.IDEA_ID: (ids.IDEA_ID,)}, stages=tuple(
        stage_ for stage_ in one.stages
    )))
    ctx = attach_body_context(path)
    survey = {one.item_no: (one.state, one.close_no) for one in ctx.projection().tree_survey(ROOT_ITEM_NO).each()}
    table = {row.item_no: (row.state, row.close_no) for row in ctx.tree_state().each()}
    ctx.close()
    assert table == survey and closing in table


def test_a_revision_laid_on_a_definition_that_moved_is_refused(path: str, stage: SurfaceStage) -> None:
    ctx = attach_body_context(path)
    lay(path, lambda one: renamed(one, ids.PROBE_ID, "관측"))
    ctx.begin_immediate()
    with pytest.raises(DefinitionMovedUnderApply, match="read at revision 1 and stands at 2"):
        lay_definition(ctx, PRODUCT_DEFINITION, 1, time.time(), None)
    ctx.rollback()
    assert ctx.stage_definitions().latest_no() == 2
    ctx.close()
