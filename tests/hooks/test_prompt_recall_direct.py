"""The prompt recall of a store the hook opens itself: by words, read only, without an embedding model."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterator

import pytest
from hook_stage import HookStage

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    DESIGNER_ID,
    IMPLEMENTATION_ID,
    IMPLEMENTER_ID,
    STRUCTURE_ID,
)
from lncontextservice.hooks import prompt_recall_lexical
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.prompt_recall import recall_for_prompt
from lncontextservice.surface.session_state import SessionKey

TIDE = "항구 조석 관측 기록을 남기는 순서"
BREAD = "빵집 오븐 온도 일정표를 고치는 방법"
KEY = SessionKey("claude", "sess-1")


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _ask(stage: HookStage, prompt: str) -> str:
    site = HookSite(stage.database_path, KEY)
    return recall_for_prompt(site, HookPayload({}), prompt, site.journal("prompt_recall"))


def test_every_part_is_found_by_its_words(stage: HookStage) -> None:
    tide, bread = stage.plant(TIDE, CONCEPT_ID), stage.plant(BREAD, CONCEPT_ID)
    recalled = _ask(stage, f"1. {TIDE}\n2. {BREAD}")
    assert f"[item 1] #{tide} [concept]" in recalled and f"[item 2] #{bread} [concept]" in recalled


def test_far_nodes_and_the_building_stages_are_left_out(stage: HookStage) -> None:
    concept = stage.plant(BREAD, CONCEPT_ID)
    structure = stage.plant(TIDE, STRUCTURE_ID, concept)
    built = stage.plant(f"{TIDE} 구현", IMPLEMENTATION_ID, stage.plant(f"{TIDE} 동작", BEHAVIOUR_ID, structure))
    recalled = _ask(stage, f"{TIDE}를 다시 확인해 주세요")
    assert f"#{structure} " in recalled
    assert f"#{concept} " not in recalled and f"#{built} " not in recalled


def test_the_nodes_this_session_wrote_are_left_out(stage: HookStage) -> None:
    mine, other = stage.plant(TIDE, CONCEPT_ID), stage.plant(f"{TIDE} 둘", CONCEPT_ID)
    stage.session_state().note_written_for(KEY.text(), mine)
    recalled = _ask(stage, f"{TIDE}를 다시 확인해 주세요")
    assert f"#{other} " in recalled and f"#{mine} " not in recalled


@pytest.mark.parametrize("roles, answered", [((), True), ((DESIGNER_ID,), True), ((IMPLEMENTER_ID,), False)])
def test_the_declared_role_decides(stage: HookStage, roles: Any, answered: bool) -> None:
    stage.plant(TIDE, CONCEPT_ID)
    if roles:
        stage.session_state().set_role_ids_for(KEY.text(), roles)
    assert bool(_ask(stage, f"{TIDE}를 다시 확인해 주세요")) is answered


def test_a_message_that_is_not_searched_opens_no_store(stage: HookStage, monkeypatch: pytest.MonkeyPatch) -> None:
    def opened(*_: object, **__: object) -> None:
        raise AssertionError("the store was opened")

    monkeypatch.setattr(HookSite, "prompt_recall", opened)
    for prompt in ("1. 네. 2. 추천대로. 3. 그대로 진행해 주세요.", "네", f"<task-notification>{TIDE}를 다시 확인해 주세요</task-notification>"):
        assert _ask(stage, prompt) == ""


def test_a_failed_read_is_an_empty_text_and_a_journal_entry(
    stage: HookStage, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise OSError("the store file went away")

    monkeypatch.setattr(prompt_recall_lexical, "read_store", broken)
    assert _ask(stage, f"{TIDE}를 다시 확인해 주세요") == ""
    assert "the store file went away" in stage.journal_text()


def test_a_sealed_store_is_not_read(stage: HookStage, monkeypatch: pytest.MonkeyPatch) -> None:
    stage.plant(TIDE, CONCEPT_ID)
    monkeypatch.setattr(prompt_recall_lexical, "is_sealed_store", lambda connection: True)
    assert _ask(stage, f"{TIDE}를 다시 확인해 주세요") == ""


_CHILD = """
import json, sys
import socket
def refuse(*a, **k): raise AssertionError("a network connection was opened")
socket.socket.connect = refuse
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.prompt_recall import recall_for_prompt
text = recall_for_prompt(HookSite(sys.argv[1]), HookPayload({}), sys.argv[2], HookJournal.beside(None, "x"))
print(json.dumps({"text": text, "modules": sorted(sys.modules)}))
"""


def test_the_direct_recall_loads_no_embedder_and_makes_no_request(stage: HookStage) -> None:
    tide = stage.plant(TIDE, CONCEPT_ID)
    before = Path(stage.database_path).read_bytes()
    done = subprocess.run(
        [sys.executable, "-c", _CHILD, stage.database_path, f"{TIDE}를 다시 확인해 주세요"],
        capture_output=True, encoding="utf-8", timeout=60, check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")})
    assert done.returncode == 0, done.stderr
    answer = json.loads(done.stdout.splitlines()[-1])
    assert f"#{tide} " in answer["text"]
    assert not {"torch", "transformers", "onnxruntime", "lncontextservice.surface.service_assembly"} & set(
        answer["modules"])
    assert Path(stage.database_path).read_bytes() == before
