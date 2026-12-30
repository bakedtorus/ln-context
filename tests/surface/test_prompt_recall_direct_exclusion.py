"""What a direct store's prompt recall leaves out: the nodes this model context was shown or already got.

A real assembly answers the tools of one bound connection, and the hook reads the session state file beside the store.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from surface_stage import CONCEPT, SurfaceStage

from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.prompt_recall import recall_for_prompt
from lncontextservice.surface import session_state
from lncontextservice.surface.call_attribution import CallerResolution, attributed_as
from lncontextservice.surface.mcp_server import conversation_catalog
from lncontextservice.surface.session_state import (
    CONTEXT_NOS_MAX,
    EPOCH_SOURCE_CLEAR,
    SessionKey,
    SessionStateFile,
)

TIDE = "항구 조석 관측 기록을 남기는 순서"
MESSAGE = f"{TIDE}를 다시 확인해 주세요"
KEY = SessionKey("claude", "sess-1")
CONTEXT = "ctx-1"


class Direct:
    """One store, one bound connection's tools and the hook of the same session."""

    def __init__(self, root: Path) -> None:
        directory = root / ".ln_context"
        directory.mkdir(parents=True)
        self.database = str(directory / "store.sqlite3")
        self.stage = SurfaceStage(self.database)
        found = SessionStateFile.beside(self.database)
        assert found is not None
        self.state = found
        self.state.bind(KEY, CONTEXT)
        self.site = HookSite(self.database, KEY)
        self.tools = {tool.name: tool for tool in conversation_catalog(self.stage.assembly, CONTEXT)}

    def plant(self, gist: str) -> int:
        """A node another session wrote."""
        planted = self.stage.plant(gist, CONCEPT)
        assert planted["ok"], planted
        return int(planted["result"]["node_no"])

    def call(self, tool: str, arguments: Dict[str, Any], caller: str = "") -> Dict[str, Any]:
        with attributed_as(CallerResolution(caller_key=caller)):
            answer = self.tools[tool].call(arguments)
        assert answer["ok"], answer
        return dict(answer["result"])

    def read(self, number: int, caller: str = "") -> str:
        (entry,) = self.call("get_nodes", {"node_nos": [number]}, caller)["entries"]
        assert entry["item"]["body_state"] == "whole"
        return str(entry["item"]["body_text"])

    def ask(self) -> str:
        return recall_for_prompt(self.site, HookPayload({}), MESSAGE, self.site.journal("prompt_recall"))


@pytest.fixture()
def direct(tmp_path: Path) -> Iterator[Direct]:
    built = Direct(tmp_path / "project")
    try:
        yield built
    finally:
        built.stage.close()


@pytest.mark.parametrize("caller", ["", KEY.text()])
def test_a_node_of_another_writer_read_by_number_is_left_out(direct: Direct, caller: str) -> None:
    read, other = direct.plant(TIDE), direct.plant(f"{TIDE} 둘")
    direct.read(read, caller)
    recalled = direct.ask()
    assert f"#{other} " in recalled and f"#{read} " not in recalled
    assert direct.state.shown_nos_for(KEY.text()) == (read,)


def test_a_node_a_search_gave_whole_is_left_out(direct: Direct) -> None:
    number = direct.plant(TIDE)
    direct.call("retrieve_nodes", {"query_text": TIDE})
    assert number in direct.state.shown_nos_for(KEY.text())
    assert f"#{number} " not in direct.ask()


def test_what_a_subagent_read_is_not_what_its_parent_was_shown(direct: Direct) -> None:
    number = direct.plant(TIDE)
    direct.read(number, f"{KEY.text()}/agent:a1")
    assert direct.state.shown_nos_for(KEY.text()) == ()
    assert f"#{number} " in direct.ask()


def test_the_same_message_twice_gives_a_node_once(direct: Direct) -> None:
    number = direct.plant(TIDE)
    assert f"#{number} " in direct.ask()
    assert direct.state.recalled_nos_for(KEY.text()) == (number,)
    assert direct.ask() == ""


@pytest.mark.parametrize("source", ["compact", EPOCH_SOURCE_CLEAR])
def test_a_new_model_context_recalls_again(direct: Direct, source: str) -> None:
    read, recalled = direct.plant(TIDE), direct.plant(f"{TIDE} 둘")
    direct.read(read)
    assert f"#{recalled} " in direct.ask()
    assert direct.site.mark_context_epoch(0.0, source)
    assert direct.state.shown_nos_for(KEY.text()) == direct.state.recalled_nos_for(KEY.text()) == ()
    again = direct.ask()
    assert f"#{read} " in again and f"#{recalled} " in again


def test_a_node_read_again_after_a_compaction_is_left_out_again(direct: Direct) -> None:
    number = direct.plant(TIDE)
    direct.read(number)
    direct.site.mark_context_epoch(0.0, "compact")
    direct.read(number)
    assert direct.ask() == ""


def test_a_recall_does_not_fold_any_body_of_the_tools(direct: Direct) -> None:
    number = direct.plant(TIDE)
    body = direct.read(number)
    direct.site.mark_context_epoch(0.0, "compact")
    assert f"#{number} " in direct.ask()
    found = direct.call("retrieve_nodes", {"query_text": TIDE})
    assert body in json.dumps(found, ensure_ascii=False)
    assert direct.read(number) == body


def test_numbers_the_file_holds_do_not_fold_a_search(direct: Direct) -> None:
    number = direct.plant(TIDE)
    direct.state.note_shown_for(KEY.text(), [number])
    direct.state.note_recalled_for(KEY.text(), [number])
    found = direct.call("retrieve_nodes", {"query_text": TIDE})
    assert TIDE in json.dumps(found["similar_nodes"], ensure_ascii=False)


@pytest.mark.parametrize("failure", [OSError("read-only"), TimeoutError("locked")])
def test_a_state_file_that_cannot_be_written_fails_neither_the_read_nor_the_recall(
    direct: Direct, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, failure: Exception,
) -> None:
    number = direct.plant(TIDE)

    def refused(*_: Any, **__: Any) -> None:
        raise failure

    before = direct.state.path.read_bytes()
    monkeypatch.setattr(session_state, "replace_text", refused)
    with caplog.at_level(logging.ERROR):
        assert direct.read(number)
        assert f"#{number} " in direct.ask()
    assert "shown nodes" in caplog.text and "recalled nodes" in caplog.text
    assert direct.state.path.read_bytes() == before


def test_the_lists_keep_the_newest_numbers(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    numbers: List[int] = list(range(1, CONTEXT_NOS_MAX + 11))
    state.note_shown_for(KEY.text(), numbers)
    state.note_recalled_for(KEY.text(), numbers)
    assert state.shown_nos_for(KEY.text()) == state.recalled_nos_for(KEY.text()) == tuple(numbers[10:])
