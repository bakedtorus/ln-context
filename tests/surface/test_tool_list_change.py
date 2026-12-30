"""정의가 바뀌면 도구의 설명이 다시 지어지고 호스트가 안다 — 설계."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from stage_definition_stage import lay
from surface_stage import SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.role_table import RoleRecord
from lncontext.body.stage_definition import StageDefinition
from lncontextservice.surface.mcp_server import build_conversation_server
from lncontextservice.surface.tool_list_change import TOOL_LIST_CHANGED, says_definition_changed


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


def _renamed(definition: StageDefinition) -> StageDefinition:
    return replace(definition, stages=tuple(
        replace(one, name="결정") if one.stage_id == ids.CONCEPT_ID else one for one in definition.stages
    ))


def _a_role_more(definition: StageDefinition) -> StageDefinition:
    return replace(definition, roles=(
        *definition.roles, RoleRecord("role_clerk00000", "clerk", (ids.IDEA_ID,), (), ()),
    ))


def _call(identity: int, name: str, **arguments: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": identity, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


LIST = {"jsonrpc": "2.0", "id": 9, "method": "tools/list", "params": {}}


def _described(answer: Dict[str, Any], tool: str) -> str:
    return next(str(one["description"]) for one in answer["result"]["tools"] if one["name"] == tool)


def _lines(sink: io.StringIO) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in sink.getvalue().splitlines()]


def test_the_list_is_built_again_and_the_host_is_told_once(stage: SurfaceStage, path: str) -> None:
    server = build_conversation_server(stage.assembly, "ctx-a")
    source, sink = io.StringIO(), io.StringIO()
    server.serve(source, sink)  # the framing stands; nothing to read yet
    before = server.handle(LIST)
    assert before is not None and "concept → {structure, concept}" in _described(before, "create_draft")

    lay(path, _renamed)
    answered = server.handle(_call(1, "get_subtree"))
    assert says_definition_changed(answered)
    assert [one["method"] for one in _lines(sink)] == [TOOL_LIST_CHANGED]
    after = server.handle(LIST)
    assert after is not None and "결정 → {structure, 결정}" in _described(after, "create_draft")
    server.handle(_call(2, "get_subtree"))
    assert len(_lines(sink)) == 1


def test_a_role_more_is_told_and_stands_in_the_description(stage: SurfaceStage, path: str) -> None:
    server = build_conversation_server(stage.assembly, "ctx-a")
    sink = io.StringIO()
    server.serve(io.StringIO(), sink)
    lay(path, _a_role_more)
    answered = server.handle(_call(1, "get_subtree"))
    assert answered is not None
    notices = json.loads(answered["result"]["content"][0]["text"])["notices"]
    assert notices[0]["others"] == ["roles"] and notices[0]["renamed"] == []
    assert len(_lines(sink)) == 1
    listed = server.handle(LIST)
    assert listed is not None and "clerk — writes idea" in _described(listed, "declare_roles")


def test_a_call_still_reaches_the_same_conversation_after_the_list_was_built_again(
    stage: SurfaceStage, path: str,
) -> None:
    """설명만 새로 선다 — 부를 자리(역할의 칸, 보인 본문의 장부)는 그대로다."""
    server = build_conversation_server(stage.assembly, "ctx-a")
    assert server.handle(_call(1, "declare_roles", role_names=["implementer"])) is not None
    server.handle(LIST)
    answered = server.handle(_call(2, "get_unresolved_leaves"))
    assert answered is not None
    assert json.loads(answered["result"]["content"][0]["text"])["result"]["role_names"] == ["implementer"]
