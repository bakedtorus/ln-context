"""get_subtree 의 stage 거름.

거름은 행만 고른다: 걷기·깊이·훑은 수·행의 값은 거르지 않은 답과 같고, 페이지를 이은 행은 한 번에 받은 행과 같다.
이름의 입구와 거절은 다른 문과 같고, 이어 읽는 좌표가 목록을 함께 봉인한다.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List

import pytest
from stage_definition_stage import lay
from surface_stage import BEHAVIOUR, CONCEPT, GENERATION, STOREHOUSE, STRUCTURE, SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_id import StageId
from lncontext.body.tree_state_watermark import TreeStateWatermark
from lncontext.interface_text import ROOT_NODE_NO
from lncontextservice.surface.refusal_manual import case_paragraph
from lncontextservice.surface.subtree_cursor import (
    CursorUnreadable,
    SubtreeCursor,
    SubtreeCursorCodec,
    SubtreeQuery,
)
from lncontextservice.surface.tool_catalog import build_catalog

SMALL = 1_000
GONE = "potential_problem"


def renamed(definition: StageDefinition, stage_id: str, name: str) -> StageDefinition:
    return replace(definition, stages=tuple(
        replace(one, name=name) if one.stage_id == stage_id else one for one in definition.stages
    ))


def _result(stage: SurfaceStage, **payload: Any) -> Dict[str, Any]:
    answer = stage.read.get_subtree(payload)
    assert answer["ok"], answer
    return dict(answer["result"])


def _fault(stage: SurfaceStage, **payload: Any) -> Dict[str, Any]:
    answer = stage.read.get_subtree(payload)
    assert answer["ok"] is False, answer
    [fault] = answer["rejection"]["faults"]
    return dict(fault)


def _numbers(result: Dict[str, Any]) -> List[int]:
    return [row["node_no"] for row in result["rows"]]


def _rows(result: Dict[str, Any], *stages: str) -> List[Dict[str, Any]]:
    return [row for row in result["rows"] if row["stage_tag"] in stages]


def _tree(stage: SurfaceStage) -> Dict[str, int]:
    """컨셉 아래 컨셉과 구조, 구조 아래 동작 — 컨셉 사이에 다른 stage 가 끼지 않아도 걷기는 다른 가지를 지난다."""
    top = stage.number_of("모듈", CONCEPT)
    parts = [stage.number_of(f"부분 {one} — 요지를 조금 길게 적어 한 행이 제법 크다", CONCEPT, top) for one in range(6)]
    structure = stage.number_of("구조", STRUCTURE, parts[0])
    behaviour = stage.number_of("동작", BEHAVIOUR, structure)
    return {"top": top, "part": parts[0], "structure": structure, "behaviour": behaviour}


def test_the_roots_can_be_the_generations_only(stage: SurfaceStage) -> None:
    generation = stage.generation()
    other = stage.number_of("다른 세대", GENERATION, ROOT_NODE_NO)
    stage.number_of("생각", STOREHOUSE, ROOT_NODE_NO)

    result = _result(stage, depth_max=1, stage_names=[GENERATION])

    assert sorted(_numbers(result)) == [generation, other]
    assert result["stage_filter"] == [GENERATION] and result["section_tags"] == [GENERATION]
    assert result["complete_flag"] is True
    unfiltered = _result(stage, depth_max=1)
    assert result["surveyed_count"] == unfiltered["surveyed_count"]
    assert "stage_filter" not in unfiltered
    assert result["rows"] == _rows(unfiltered, GENERATION)


def test_the_rows_are_those_of_the_unfiltered_answer_and_the_walk_goes_past_the_others(stage: SurfaceStage) -> None:
    tree = _tree(stage)
    whole = _result(stage, subtree_root_no=stage.generation())
    concepts = _result(stage, subtree_root_no=stage.generation(), stage_names=[CONCEPT])
    assert concepts["rows"] == _rows(whole, CONCEPT) and len(concepts["rows"]) == 7
    assert concepts["surveyed_count"] == whole["surveyed_count"]

    # 목록 밖의 구조를 지나 그 아래 동작에 닿고, 깊이는 기점부터의 깊이다.
    [found] = _result(stage, subtree_root_no=tree["top"], stage_names=[BEHAVIOUR])["rows"]
    assert (found["node_no"], found["depth"]) == (tree["behaviour"], 3)
    # 받은 차례로 싣는다.
    assert _result(stage, subtree_root_no=tree["top"], stage_names=[STRUCTURE, CONCEPT])["stage_filter"] == [
        STRUCTURE, CONCEPT,
    ]


def test_depth_and_node_limits_cut_the_walk_before_the_filter(stage: SurfaceStage) -> None:
    tree = _tree(stage)
    assert _result(stage, subtree_root_no=tree["top"], depth_max=2, stage_names=[BEHAVIOUR])["rows"] == []
    cut = _result(stage, subtree_root_no=tree["top"], depth_max=1, stage_names=[CONCEPT])
    assert cut["truncated_nos"] == [tree["part"]]
    limited = _result(stage, subtree_root_no=tree["top"], node_max=3, stage_names=[CONCEPT])
    assert len(limited["rows"]) == 3 and limited["complete_flag"] is False


def test_both_filters_keep_what_matches_both(stage: SurfaceStage) -> None:
    tree = _tree(stage)
    both = _result(stage, subtree_root_no=tree["top"], stage_names=[CONCEPT], state_tags=["resolved"])
    assert both["rows"] == [] and both["empty_flag"] is True
    assert (both["stage_filter"], both["state_filter"]) == ([CONCEPT], ["resolved"])
    opened = _result(stage, subtree_root_no=tree["top"], stage_names=[STRUCTURE], state_tags=["open"])
    assert _numbers(opened) == [tree["structure"]]


def test_the_pages_joined_are_the_rows_of_one_answer_and_fit_the_budget(stage: SurfaceStage) -> None:
    tree = _tree(stage)
    whole = _result(stage, subtree_root_no=tree["top"], stage_names=[CONCEPT])
    pages: List[Dict[str, Any]] = []
    asked: Dict[str, Any] = {"subtree_root_no": tree["top"], "stage_names": [CONCEPT], "char_max": SMALL}
    for _ in range(1000):
        page = _result(stage, **asked)
        pages.append(page)
        assert page["stage_filter"] == [CONCEPT]
        assert len(json.dumps(page, ensure_ascii=False, separators=(",", ":"))) <= SMALL
        if "next_cursor_text" not in page:
            break
        asked = {"cursor_text": page["next_cursor_text"]}  # 안 오면 봉인한 목록을 쓴다.
    assert len(pages) > 1
    assert sorted(one for page in pages for one in _numbers(page)) == sorted(_numbers(whole))


def test_a_stage_list_with_a_cursor_must_be_the_sealed_one(stage: SurfaceStage) -> None:
    tree = _tree(stage)
    asked = {"subtree_root_no": tree["top"], "stage_names": [CONCEPT], "char_max": SMALL}
    cursor = _result(stage, **asked)["next_cursor_text"]
    assert _result(stage, **asked, cursor_text=cursor)["rows"]
    fault = _fault(stage, stage_names=[STRUCTURE], cursor_text=cursor)
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", "stage_names")
    assert (fault["expected"], fault["actual"]) == ([CONCEPT], [STRUCTURE])
    assert fault["manual_text"] == case_paragraph("cursor_query_mismatch")
    plain = _result(stage, subtree_root_no=tree["top"], char_max=SMALL)["next_cursor_text"]
    fault = _fault(stage, stage_names=[CONCEPT], cursor_text=plain)
    assert (fault["argument_name"], fault["expected"], fault["actual"]) == ("stage_names", None, [CONCEPT])


@pytest.mark.parametrize(
    "given, case",
    [
        (["nothing"], "stage_name_unknown"),
        ([CONCEPT, "nothing"], "stage_name_unknown"),
        ([ids.CONCEPT_ID], "stage_name_is_an_id"),
    ],
)
@pytest.mark.ids_in_text
def test_what_is_not_a_name_is_refused_as_by_every_door(stage: SurfaceStage, given: List[str], case: str) -> None:
    fault = _fault(stage, stage_names=[str(one) for one in given])
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", "stage_names")
    assert fault["manual_text"] == case_paragraph(case)


@pytest.mark.parametrize("given", [[], "", [1], {"a": 1}])
def test_another_form_is_refused_by_the_form_layer(stage: SurfaceStage, given: Any) -> None:
    fault = _fault(stage, stage_names=given)
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", "stage_names")


def test_a_renamed_stage_is_taken_by_its_name_now_and_a_cursor_outlives_the_name(tmp_path: Path) -> None:
    path = str(tmp_path / "store.sqlite3")
    stage = SurfaceStage(path)
    try:
        tree = _tree(stage)
        cursor = _result(stage, subtree_root_no=tree["top"], stage_names=[CONCEPT], char_max=SMALL)["next_cursor_text"]
        lay(path, lambda one: renamed(one, ids.CONCEPT_ID, "방향"))
        assert _result(stage, subtree_root_no=tree["top"], stage_names=["방향"])["stage_filter"] == ["방향"]
        fault = _fault(stage, stage_names=[CONCEPT])
        assert fault["manual_text"] == case_paragraph("stage_name_changed") and fault["expected"] == ["방향"]
        # 좌표는 식별자를 봉인하므로 이름이 바뀌어도 이어진다.
        assert _result(stage, cursor_text=cursor)["stage_filter"] == ["방향"]
    finally:
        stage.close()


def test_a_retired_stage_is_listed_by_its_name(tmp_path: Path) -> None:
    def in_use(one: StageDefinition) -> StageDefinition:
        return replace(
            one,
            stages=tuple(replace(stage, retirement=None) for stage in one.stages),
            roles=tuple(
                replace(role, writes=(*role.writes, ids.POTENTIAL_PROBLEM_ID)) if role.role_id == ids.DESIGNER_ID else role
                for role in one.roles
            ),
        )

    path = str(tmp_path / "store.sqlite3")
    stage = SurfaceStage(path, initial_definition=in_use(PRODUCT_DEFINITION))
    try:
        left = stage.number_of("남은 문제", GONE, ROOT_NODE_NO)
        lay(path, lambda one: PRODUCT_DEFINITION)
        assert _numbers(_result(stage, stage_names=[GONE])) == [left]
    finally:
        stage.close()


def test_another_project_takes_its_own_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
    from lncontext.store.store_qualification import STORE_FILE_NAME
    from lncontextservice.installer.project_registry_step import project_registry_step
    from lncontextservice.installer.store_label_step import store_label_step

    home = tmp_path / "runtime"
    monkeypatch.setenv("LN_CONTEXT_RUNTIME_HOME", str(home))
    built = {}
    for name in ("alpha", "beta"):
        (tmp_path / name / STORE_DIRECTORY_NAME).mkdir(parents=True)
        built[name] = SurfaceStage(str(tmp_path / name / STORE_DIRECTORY_NAME / STORE_FILE_NAME))
    alpha, beta = built["alpha"], built["beta"]
    try:
        concept = beta.number_of("beta의 결정", CONCEPT)
        lay(str(tmp_path / "beta" / STORE_DIRECTORY_NAME / STORE_FILE_NAME),
            lambda one: renamed(one, ids.CONCEPT_ID, "방향"))
        store_label_step(tmp_path / "beta")
        for name in ("beta", "alpha"):
            project_registry_step(tmp_path / name, home)
        door = {tool.name: tool for tool in build_catalog(alpha.assembly)}["get_subtree"]
        asked = {"project_text": "beta", "subtree_root_no": beta.generation()}
        answer = door.call({**asked, "stage_names": ["방향"]})
        assert answer["ok"], answer
        assert _numbers(answer["result"]) == [concept] and answer["result"]["stage_filter"] == ["방향"]
        assert door.call({**asked, "stage_names": [CONCEPT]})["ok"] is False
    finally:
        alpha.close()
        beta.close()


# ------------------------------------------------------------ 봉인기 단위


def _cursor(stages: Any) -> SubtreeCursor:
    return SubtreeCursor(
        query=SubtreeQuery(
            root_no=12, state_tags=None, depth_max=None, node_max=500, char_max=1_000, stage_tags=stages,
        ),
        generation=TreeStateWatermark(birth=10, migration_seq=2, parallel_seq=3),
        position=7,
    )


def test_the_cursor_carries_the_stage_ids_as_value_objects() -> None:
    codec = SubtreeCursorCodec(b"k" * 32, "/store/a.sqlite3")
    for stages in (None, (StageId("stg_1"), StageId("stg_2"))):
        opened = codec.opened(codec.sealed(_cursor(stages)))
        assert opened == _cursor(stages)
        assert all(isinstance(one, StageId) for one in opened.query.stage_tags or ())


@pytest.mark.parametrize("version, query", [(3, [12, None, None, 500, 1_000]), (4, [12, None, None, 500, 1_000]),
                                            (4, [12, None, None, 500, 1_000, "concept"]),
                                            (4, [12, None, None, 500, 1_000, [1]])])
def test_an_earlier_form_or_a_broken_stage_part_does_not_open(version: int, query: List[Any]) -> None:
    key, binding = b"k" * 32, "/store/a.sqlite3"
    body = _b64(json.dumps({"v": version, "q": query, "g": [1, 0, 0, 0, 1, 0], "p": 7}).encode("utf-8"))
    signature = _b64(hmac.new(key, binding.encode("utf-8") + b"\0" + body.encode("utf-8"), hashlib.sha256).digest())
    with pytest.raises(CursorUnreadable):
        SubtreeCursorCodec(key, binding).opened(f"{body}.{signature}")


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
