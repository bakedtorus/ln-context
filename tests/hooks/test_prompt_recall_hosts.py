"""The prompt recall at each command-line host: what the hook reads from its payload and what it answers."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from hook_stage import HookStage

from lncontext.body.product_stage_ids import CONCEPT_ID
from lncontextservice.hooks import antigravity, claude_prompt_recall, codex_prompt_recall
from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.caller_names import AGY_NAMESPACE

TIDE = "항구 조석 관측 기록을 남기는 순서"
SOURCE_ROOT = Path(antigravity.__file__).resolve().parents[2]


@pytest.fixture()
def stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[HookStage]:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _submit(module: Any, tmp_path: Path, payload: str) -> Dict[str, Any]:
    """The installed command: the module run as a program with the host's JSON on its standard input."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    done = subprocess.run(
        [sys.executable, "-m", module.__name__], input=payload, capture_output=True, encoding="utf-8", timeout=60,
        env={**os.environ, "HOME": str(home), "USERPROFILE": str(home), "PYTHONPATH": str(SOURCE_ROOT)},
        check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("module", [claude_prompt_recall, codex_prompt_recall])
def test_a_submitted_prompt_is_answered_with_additional_context(
    stage: HookStage, tmp_path: Path, module: Any,
) -> None:
    tide = stage.plant(TIDE, CONCEPT_ID)
    payload = {"hook_event_name": "UserPromptSubmit", "session_id": "s-1", "prompt": f"{TIDE}를 다시 확인해 주세요"}
    answer = _submit(module, tmp_path, stage.payload(**payload))
    assert set(answer) == {"hookSpecificOutput"}
    assert answer["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert f"#{tide} [concept]" in answer["hookSpecificOutput"]["additionalContext"]
    assert _submit(module, tmp_path, stage.payload(**payload, agent_id="a-1")) == {}
    assert _submit(module, tmp_path, stage.payload(**{**payload, "prompt": "네, 그대로요"})) == {}


def test_a_place_without_a_store_answers_an_empty_object(tmp_path: Path) -> None:
    empty = tmp_path / "elsewhere"
    empty.mkdir()
    payload = json.dumps({"cwd": str(empty), "session_id": "s-1", "prompt": f"{TIDE}를 다시 확인해 주세요"})
    assert _submit(claude_prompt_recall, tmp_path, payload) == {}


def _invoke(stage: HookStage, capsys: pytest.CaptureFixture[str], **fields: Any) -> List[str]:
    raw = {"hookEventName": "PreInvocation", "conversationId": "agy-1", "cwd": str(stage.root), **fields}
    assert run_hook("antigravity", antigravity.handle, raw=json.dumps(raw), namespace=AGY_NAMESPACE,
                    parse_payload=antigravity.parse, without_store=antigravity.without_store,
                    use_process_cwd=False) == 0
    return [step["systemMessage"]["systemMessage"]
            for step in json.loads(capsys.readouterr().out).get("injectSteps", [])]


def test_antigravity_recalls_at_the_first_model_call_of_a_turn_only(
    stage: HookStage, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    tide = stage.plant(TIDE, CONCEPT_ID)
    asked: List[Any] = []
    inner = HookSite.prompt_recall
    monkeypatch.setattr(HookSite, "prompt_recall", lambda self, parts: asked.append(parts) or inner(self, parts))
    message = f"{TIDE}를 다시 확인해 주세요"
    steps = _invoke(stage, capsys, invocationNum=0, lastUserInput=message, transcriptPath=None)
    assert len(steps) == 1 and f"#{tide} " in steps[0]
    assert _invoke(stage, capsys, invocationNum=1, lastUserInput=message) == []
    assert _invoke(stage, capsys, lastUserInput=message) == []
    assert _invoke(stage, capsys, invocationNum=0) == []
    assert _invoke(stage, capsys, invocationNum=0, lastUserInput=f"<system-reminder>{message}</system-reminder>") == []
    assert asked == [(message,)]
