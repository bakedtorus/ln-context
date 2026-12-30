"""The send door counts no turns.

These success tests send the way a session does with no Stop in between and from a call bound to no session, and
assert that every send is written: the door reads no turn cell and refuses neither. The other project's messages
still carry their origin and the notice that they are not instructions.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

import pytest

from lncontext.interface_text import NOTICE_OTHER_PROJECT_AGENT_TEXT
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontext.store.store_qualification import STORE_FILE_NAME
from lncontextservice.installer.project_registry_step import project_registry_step
from lncontextservice.installer.store_label_step import store_label_step
from lncontextservice.surface.project_message_doors import ORIGIN_OTHER_PROJECT_AGENT
from lncontextservice.surface.tool_catalog import build_catalog
from surface_stage import SurfaceStage
from test_project_message_doors import bound_tools


def _store(root: Path) -> str:
    (root / STORE_DIRECTORY_NAME).mkdir(parents=True)
    return str(root / STORE_DIRECTORY_NAME / STORE_FILE_NAME)


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Tuple[SurfaceStage, SurfaceStage]]:
    home = tmp_path / "runtime"
    monkeypatch.setenv("LN_CONTEXT_RUNTIME_HOME", str(home))
    alpha = SurfaceStage(_store(tmp_path / "alpha"))
    beta = SurfaceStage(_store(tmp_path / "beta"))
    try:
        for name in ("alpha", "beta"):
            store_label_step(tmp_path / name)
            project_registry_step(tmp_path / name, home)
        yield alpha, beta
    finally:
        alpha.close()
        beta.close()


def _bodies(stage: SurfaceStage, project: str) -> list[str]:
    read = bound_tools(stage, "reader")["get_project_messages"].call({"project_text": project})
    assert read["ok"], read
    return [one["body_text"] for thread in read["result"]["threads"] for one in thread["messages"]]


def test_one_turn_sends_as_many_messages_as_it_needs(two: Tuple[SurfaceStage, SurfaceStage]) -> None:
    alpha, beta = two
    tools = bound_tools(alpha, "turns")

    first: Dict[str, Any] = dict(tools["send_project_message"].call({"project_text": "beta", "body_text": "하나"}))
    thread = first["result"]["thread_id"]
    second = dict(tools["send_project_message"].call({"project_text": "beta", "body_text": "둘", "thread_id": thread}))
    third = dict(tools["send_project_message"].call({"project_text": "beta", "body_text": "셋"}))

    assert first["ok"] and second["ok"] and third["ok"], (first, second, third)
    assert second["result"]["seq"] == 2
    assert sorted(_bodies(beta, "alpha")) == sorted(["하나", "둘", "셋"])


def test_a_call_bound_to_no_session_sends(two: Tuple[SurfaceStage, SurfaceStage]) -> None:
    alpha, beta = two
    unbound = {tool.name: tool for tool in build_catalog(alpha.assembly)}

    answer = dict(unbound["send_project_message"].call({"project_text": "beta", "body_text": "묶이지 않은 호출"}))

    assert answer["ok"], answer
    assert _bodies(beta, "alpha") == ["묶이지 않은 호출"]


def test_the_other_projects_messages_carry_their_origin_and_a_notice(two: Tuple[SurfaceStage, SurfaceStage]) -> None:
    alpha, beta = two
    sent = bound_tools(alpha, "turns")["send_project_message"].call({"project_text": "beta", "body_text": "보냅니다"})
    assert sent["ok"], sent

    read = bound_tools(beta, "turns")["get_project_messages"].call({"project_text": "alpha"})

    assert read["ok"], read
    (message,) = read["result"]["threads"][0]["messages"]
    assert message["origin_tag"] == ORIGIN_OTHER_PROJECT_AGENT
    notice = [one for one in read["notices"] if one["kind_tag"] == NOTICE_OTHER_PROJECT_AGENT_TEXT]
    assert notice and notice[0]["message_count"] == 1
    own = bound_tools(alpha, "turns")["get_project_messages"].call({"project_text": "beta"})
    assert "origin_tag" not in own["result"]["threads"][0]["messages"][0]
    assert not [one for one in own.get("notices", ()) if one["kind_tag"] == NOTICE_OTHER_PROJECT_AGENT_TEXT]
