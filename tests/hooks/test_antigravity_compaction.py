"""Antigravity PreInvocation CHECKPOINT compaction injection and inode replacement tracking."""

from __future__ import annotations

import io
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hook_stage import HookStage
from write_stage import CONCEPT

from lncontextservice.hooks import agy_response_spool, antigravity, antigravity_compaction
from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.plugin_skill import warm_up_manual
from lncontextservice.surface.session_state import SessionKey
from lncontextservice.caller_names import AGY_NAMESPACE


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _write_jsonl(path: Path, rows: list[dict[str, Any]], *, append: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with path.open(mode, encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def _replace_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(f".{path.name}.replacement")
    _write_jsonl(staged, rows)
    staged.replace(path)


def _run_agy(
    stage: HookStage,
    event: str,
    *,
    session_id: str = "agy-sess-1",
    transcript: Path | None = None,
    artifact_dir: Path | None = None,
    invocation_num: int | None = None,
    initial_num_steps: int | None = None,
    tool_call: dict[str, Any] | None = None,
    result: Any = None,
) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "hookEventName": event,
        "conversationId": session_id,
        "cwd": str(stage.root),
    }
    if transcript is not None:
        raw["transcriptPath"] = str(transcript)
    if artifact_dir is not None:
        raw["artifactDirectoryPath"] = str(artifact_dir)
    if invocation_num is not None:
        raw["invocationNum"] = invocation_num
    if initial_num_steps is not None:
        raw["initialNumSteps"] = initial_num_steps
    if tool_call is not None:
        raw["toolCall"] = tool_call
    if result is not None:
        raw["result"] = result
    code = run_hook(
        "antigravity",
        antigravity.handle,
        raw=json.dumps(raw),
        namespace=AGY_NAMESPACE,
        parse_payload=antigravity.parse,
        without_store=antigravity.without_store,
        use_process_cwd=False,
    )
    assert code == 0
    return raw


def test_session_start_baseline_and_incremental_checkpoint_end_to_end(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    stage.plant("agy compaction concept", CONCEPT)
    artifact_dir = tmp_path / "brain" / "agy-sess-1"
    transcript = artifact_dir / ".system_generated" / "logs" / "transcript.jsonl"
    _write_jsonl(transcript, [
        {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "start"},
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "ok"},
    ])

    _run_agy(stage, "SessionStart", transcript=transcript, artifact_dir=artifact_dir)
    start_out = json.loads(capsys.readouterr().out)
    assert "injectSteps" in start_out
    start_text = start_out["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert warm_up_manual() in start_text
    assert "[ln_context]" in start_text
    assert "agy compaction concept" in start_text

    state_file = artifact_dir / "scratch" / antigravity_compaction.STATE_FILE_NAME
    assert state_file.is_file()
    ledger = stage.bound_ledger(AGY_NAMESPACE, "agy-sess-1")
    ledger.record(1, 1)
    assert ledger.remembers(1, 1)
    session_key = SessionKey(AGY_NAMESPACE, "agy-sess-1").text()
    initial_epoch = stage.session_state().session_epoch_token(session_key)
    assert initial_epoch is not None and initial_epoch[1] == 1
    state_doc = json.loads(stage.session_state().path.read_text(encoding="utf-8"))
    assert state_doc["sessions"][session_key]["source"] == "startup"

    # Normal steps (including USER_INPUT mentioning "CHECKPOINT" text) must not trigger compaction.
    _write_jsonl(transcript, [
        {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT",
         "content": 'please inspect "CHECKPOINT" rows'},
        {"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "done"},
    ], append=True)
    _run_agy(stage, "PreInvocation", transcript=transcript, artifact_dir=artifact_dir,
             invocation_num=0, initial_num_steps=4)
    assert json.loads(capsys.readouterr().out) == {}

    # Unchanged transcript size hits fast path and emits {}.
    _run_agy(stage, "PreInvocation", transcript=transcript, artifact_dir=artifact_dir,
             invocation_num=1, initial_num_steps=4)
    assert json.loads(capsys.readouterr().out) == {}

    # Real CHECKPOINT step triggers context_epoch("compact") + WarmSupply injection exactly once.
    _write_jsonl(transcript, [
        {"step_index": 4, "source": "SYSTEM", "type": "CHECKPOINT", "status": "DONE",
         "created_at": "2026-12-12T12:00:00Z"},
    ], append=True)
    _run_agy(stage, "PreInvocation", transcript=transcript, artifact_dir=artifact_dir,
             invocation_num=2, initial_num_steps=5)
    compact_out = json.loads(capsys.readouterr().out)
    assert list(compact_out.keys()) == ["injectSteps"]
    assert len(compact_out["injectSteps"]) == 1
    compact_text = compact_out["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert warm_up_manual() in compact_text
    assert "[ln_context]" in compact_text
    assert "agy compaction concept" in compact_text
    compact_epoch = stage.session_state().session_epoch_token(session_key)
    assert compact_epoch is not None and compact_epoch[1] == initial_epoch[1] + 1
    compact_doc = json.loads(stage.session_state().path.read_text(encoding="utf-8"))
    assert compact_doc["sessions"][session_key]["source"] == "compact"
    assert ledger.refreshed()
    assert not ledger.remembers(1, 1)

    # Subsequent PreInvocation must not duplicate injection.
    _run_agy(stage, "PreInvocation", transcript=transcript, artifact_dir=artifact_dir,
             invocation_num=3, initial_num_steps=6)
    assert json.loads(capsys.readouterr().out) == {}

    # A later second CHECKPOINT triggers again cleanly.
    _write_jsonl(transcript, [
        {"step_index": 12, "source": "SYSTEM", "type": "CHECKPOINT", "status": "DONE"},
    ], append=True)
    _run_agy(stage, "PreInvocation", transcript=transcript, artifact_dir=artifact_dir,
             invocation_num=0, initial_num_steps=13)
    second_out = json.loads(capsys.readouterr().out)
    assert "injectSteps" in second_out


def test_state_is_updated_before_supply_so_failed_supply_does_not_loop(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    artifact_dir = tmp_path / "brain" / "sess-fail"
    transcript = artifact_dir / "transcript.jsonl"
    _write_jsonl(transcript, [{"step_index": 0, "type": "USER_INPUT"}])
    _run_agy(stage, "SessionStart", session_id="sess-fail", transcript=transcript, artifact_dir=artifact_dir)
    capsys.readouterr()

    _write_jsonl(transcript, [{"step_index": 5, "type": "CHECKPOINT"}], append=True)
    calls = 0

    def failing_supply(*args: object, **kwargs: object) -> str:
        nonlocal calls
        calls += 1
        raise RuntimeError("transient supply outage")

    monkeypatch.setattr(antigravity.session_start, "supply_text", failing_supply)
    _run_agy(stage, "PreInvocation", session_id="sess-fail", transcript=transcript,
             artifact_dir=artifact_dir, invocation_num=0, initial_num_steps=6)
    assert calls == 1
    first_out = json.loads(capsys.readouterr().out)
    assert "injectSteps" in first_out

    # Next PreInvocation sees updated checkpoint baseline and does not retry the same compaction.
    _run_agy(stage, "PreInvocation", session_id="sess-fail", transcript=transcript,
             artifact_dir=artifact_dir, invocation_num=1, initial_num_steps=7)
    assert calls == 1
    assert json.loads(capsys.readouterr().out) == {}


@pytest.mark.parametrize("initial_steps,expected_adopted", [
    (50, True),
    (52, True),
    (53, True),
    (54, False),
    (49, False),
    (None, False),
])
def test_cold_start_adopts_only_recent_checkpoint_within_three_steps(
    stage: HookStage,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    initial_steps: int | None,
    expected_adopted: bool,
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    artifact_dir = tmp_path / "brain" / f"cold-{initial_steps}"
    transcript = artifact_dir / "transcript.jsonl"
    _write_jsonl(transcript, [
        {"step_index": 10, "type": "CHECKPOINT"},
        {"step_index": 50, "type": "CHECKPOINT"},
    ])
    session_id = f"cold-{initial_steps}"
    _run_agy(stage, "PreInvocation", session_id=session_id, transcript=transcript,
             artifact_dir=artifact_dir, invocation_num=0, initial_num_steps=initial_steps)
    first_out = json.loads(capsys.readouterr().out)
    assert ("injectSteps" in first_out) is expected_adopted

    # Regardless of adoption, baseline is recorded so a repeated PreInvocation never fires.
    _run_agy(stage, "PreInvocation", session_id=session_id, transcript=transcript,
             artifact_dir=artifact_dir, invocation_num=1, initial_num_steps=initial_steps)
    assert json.loads(capsys.readouterr().out) == {}

    # A genuinely newer CHECKPOINT (step 60 > 50) always triggers.
    _write_jsonl(transcript, [{"step_index": 60, "type": "CHECKPOINT"}], append=True)
    _run_agy(stage, "PreInvocation", session_id=session_id, transcript=transcript,
             artifact_dir=artifact_dir, invocation_num=0, initial_num_steps=61)
    assert "injectSteps" in json.loads(capsys.readouterr().out)


def test_file_shrink_and_inode_replacement_detect_new_checkpoints_without_retriggering_old(
    tmp_path: Path,
) -> None:
    """shrinking or replacing transcript.jsonl (same size or larger) rescans from 0 by inode."""
    artifact_dir = tmp_path / "brain" / "replace"
    transcript = artifact_dir / "transcript.jsonl"
    journal = HookJournal.beside(None, "antigravity")
    _write_jsonl(transcript, [{"step_index": 5, "type": "CHECKPOINT"}])
    assert transcript.stat().st_size == 40
    start = antigravity.parse(json.dumps({
        "hookEventName": "SessionStart",
        "conversationId": "replace-1",
        "transcriptPath": str(transcript),
        "artifactDirectoryPath": str(artifact_dir),
    }))
    antigravity_compaction.record_session_start(start, journal)

    pre = antigravity.parse(json.dumps({
        "hookEventName": "PreInvocation",
        "conversationId": "replace-1",
        "transcriptPath": str(transcript),
        "artifactDirectoryPath": str(artifact_dir),
        "initialNumSteps": 10,
    }))

    # 1. Replace with exact same size (40B) carrying newer checkpoint step 9 -> detected once.
    _replace_jsonl(transcript, [{"step_index": 9, "type": "CHECKPOINT"}])
    assert transcript.stat().st_size == 40
    first_same = antigravity_compaction.check_and_advance_compaction(pre, journal)
    assert first_same.compacted and first_same.checkpoint_step == 9
    assert not antigravity_compaction.check_and_advance_compaction(pre, journal).compacted

    # 2. Replace with larger file (43B) carrying newer checkpoint step 12 -> detected once.
    _replace_jsonl(transcript, [{"step_index": 12, "type": "CHECKPOINT"}, {}])
    assert transcript.stat().st_size > 40
    first_larger = antigravity_compaction.check_and_advance_compaction(pre, journal)
    assert first_larger.compacted and first_larger.checkpoint_step == 12
    assert not antigravity_compaction.check_and_advance_compaction(pre, journal).compacted

    # 3. Replace with same-or-larger file carrying only old checkpoint step <= 12 -> must NOT retrigger.
    _replace_jsonl(transcript, [{"step_index": 12, "type": "CHECKPOINT"}, {"type": "USER_INPUT"}])
    assert not antigravity_compaction.check_and_advance_compaction(pre, journal).compacted

    # 4. In-place shrink with old checkpoint -> must NOT retrigger; shrink with newer step 15 -> detected.
    _write_jsonl(transcript, [{"step_index": 12, "type": "CHECKPOINT"}])
    assert not antigravity_compaction.check_and_advance_compaction(pre, journal).compacted
    _write_jsonl(transcript, [{"step_index": 13, "type": "PLANNER_RESPONSE", "content": "x" * 200}], append=True)
    assert not antigravity_compaction.check_and_advance_compaction(pre, journal).compacted
    _write_jsonl(transcript, [{"step_index": 15, "type": "CHECKPOINT"}])
    shrunk = antigravity_compaction.check_and_advance_compaction(pre, journal)
    assert shrunk.compacted and shrunk.checkpoint_step == 15


def test_partial_trailing_line_waits_until_complete(tmp_path: Path) -> None:
    artifact_dir = tmp_path / "brain" / "partial"
    transcript = artifact_dir / "transcript.jsonl"
    journal = HookJournal.beside(None, "antigravity")
    _write_jsonl(transcript, [{"step_index": 0, "type": "USER_INPUT"}])
    start = antigravity.parse(json.dumps({
        "hookEventName": "SessionStart",
        "conversationId": "partial-1",
        "transcriptPath": str(transcript),
        "artifactDirectoryPath": str(artifact_dir),
    }))
    antigravity_compaction.record_session_start(start, journal)

    with transcript.open("ab") as stream:
        stream.write(b'{"step_index": 7, "type": "CHECK')
    pre = antigravity.parse(json.dumps({
        "hookEventName": "PreInvocation",
        "conversationId": "partial-1",
        "transcriptPath": str(transcript),
        "artifactDirectoryPath": str(artifact_dir),
    }))
    assert not antigravity_compaction.check_and_advance_compaction(pre, journal).compacted

    with transcript.open("ab") as stream:
        stream.write(b'POINT"}\n')
    result = antigravity_compaction.check_and_advance_compaction(pre, journal)
    assert result.compacted and result.checkpoint_step == 7


def test_real_post_tool_use_emits_empty_json_and_compaction_combines_with_mcp_spool(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """real PostToolUse runs stages and emits {}; PreInvocation combines compaction + MCP spool."""
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    artifact_dir = tmp_path / "brain" / "combo-sess"
    transcript = artifact_dir / "transcript.jsonl"
    _write_jsonl(transcript, [{"step_index": 0, "type": "USER_INPUT"}])
    _run_agy(stage, "SessionStart", session_id="combo-sess", transcript=transcript, artifact_dir=artifact_dir)
    capsys.readouterr()

    # Real unmocked PostToolUse runs bind/files/reminder stages and emits strictly {}.
    target_file = stage.root / "src.py"
    target_file.write_text("x = 1\n", encoding="utf-8")
    _run_agy(
        stage,
        "PostToolUse",
        session_id="combo-sess",
        transcript=transcript,
        artifact_dir=artifact_dir,
        tool_call={"id": "call-1", "name": "read_file", "args": {"Path": str(target_file)}},
    )
    assert json.loads(capsys.readouterr().out) == {}

    # Spool a real MCP response step alongside a CHECKPOINT; PreInvocation injects both once.
    agy_response_spool.write_spooled_steps(
        "combo-sess", "get_nodes", ("[ln_context:get_nodes]\nSPOOLED_NODE_CONTENT",),
        spool_root=agy_response_spool.default_spool_root(home),
    )
    _write_jsonl(transcript, [{"step_index": 8, "type": "CHECKPOINT"}], append=True)
    _run_agy(stage, "PreInvocation", session_id="combo-sess", transcript=transcript,
             artifact_dir=artifact_dir, invocation_num=0, initial_num_steps=9)
    out = json.loads(capsys.readouterr().out)
    steps = out["injectSteps"]
    assert len(steps) == 2
    assert warm_up_manual() in steps[0]["systemMessage"]["systemMessage"]
    assert "SPOOLED_NODE_CONTENT" in steps[1]["systemMessage"]["systemMessage"]

    # Following PreInvocation emits {} (both compaction and spool consumed once).
    _run_agy(stage, "PreInvocation", session_id="combo-sess", transcript=transcript,
             artifact_dir=artifact_dir, invocation_num=1, initial_num_steps=10)
    assert json.loads(capsys.readouterr().out) == {}


def test_session_isolation_and_fallback_path_beside_transcript(tmp_path: Path) -> None:
    journal = HookJournal.beside(None, "antigravity")
    shared_dir = tmp_path / "shared"
    transcript_a = shared_dir / "a.jsonl"
    transcript_b = shared_dir / "b.jsonl"
    _write_jsonl(transcript_a, [{"step_index": 0, "type": "USER_INPUT"}])
    _write_jsonl(transcript_b, [{"step_index": 0, "type": "USER_INPUT"}])

    # Fallback beside transcriptPath (no artifactDirectoryPath).
    payload_a = antigravity.parse(json.dumps({
        "hookEventName": "PreInvocation",
        "conversationId": "sess-a",
        "transcriptPath": str(transcript_a),
    }))
    payload_b = antigravity.parse(json.dumps({
        "hookEventName": "PreInvocation",
        "conversationId": "sess-b",
        "transcriptPath": str(transcript_b),
    }))
    antigravity_compaction.record_session_start(payload_a, journal)
    antigravity_compaction.record_session_start(payload_b, journal)

    _write_jsonl(transcript_a, [{"step_index": 4, "type": "CHECKPOINT"}], append=True)
    assert antigravity_compaction.check_and_advance_compaction(payload_a, journal).compacted
    assert not antigravity_compaction.check_and_advance_compaction(payload_b, journal).compacted


def test_without_store_pre_invocation_outputs_empty_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from lncontextservice.hooks import hook_entry

    artifact_dir = tmp_path / "brain" / "nostore"
    transcript = artifact_dir / "transcript.jsonl"
    _write_jsonl(transcript, [{"step_index": 5, "type": "CHECKPOINT"}])
    work = tmp_path / "no_store_project"
    work.mkdir()
    monkeypatch.setattr(hook_entry, "reconfigure_stdio_utf8", lambda: None)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({
        "hookEventName": "PreInvocation",
        "conversationId": "nostore-1",
        "cwd": str(work),
        "transcriptPath": str(transcript),
        "artifactDirectoryPath": str(artifact_dir),
        "invocationNum": 0,
        "initialNumSteps": 5,
    })))
    assert antigravity.main() == 0
    assert json.loads(capsys.readouterr().out) == {}


def test_fail_open_on_corrupt_state_and_unwritable_dir(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    # 1. Corrupt state JSON resets safely without crashing.
    artifact_dir = tmp_path / "brain" / "corrupt"
    scratch = artifact_dir / "scratch"
    scratch.mkdir(parents=True)
    (scratch / antigravity_compaction.STATE_FILE_NAME).write_text("{broken", encoding="utf-8")
    transcript = artifact_dir / "transcript.jsonl"
    _write_jsonl(transcript, [{"step_index": 2, "type": "USER_INPUT"}])

    _run_agy(stage, "PreInvocation", session_id="corrupt-1", transcript=transcript,
             artifact_dir=artifact_dir, invocation_num=0, initial_num_steps=3)
    assert json.loads(capsys.readouterr().out) == {}

    # 2. Regular file blocking scratch directory triggers fail-open without raising.
    blocked_root = tmp_path / "brain" / "blocked"
    blocked_root.mkdir(parents=True)
    (blocked_root / "scratch").write_text("file-blocking-dir", encoding="utf-8")
    blocked_transcript = blocked_root / "transcript.jsonl"
    _write_jsonl(blocked_transcript, [{"step_index": 1, "type": "CHECKPOINT"}])
    _run_agy(stage, "PreInvocation", session_id="blocked-1", transcript=blocked_transcript,
             artifact_dir=blocked_root, invocation_num=0, initial_num_steps=1)
    assert json.loads(capsys.readouterr().out) == {}
    assert (blocked_root / "scratch").read_text(encoding="utf-8") == "file-blocking-dir"

    # 3. Missing transcriptPath fails open cleanly.
    _run_agy(stage, "PreInvocation", session_id="missing-1",
             transcript=tmp_path / "does-not-exist.jsonl", artifact_dir=tmp_path / "brain" / "missing",
             invocation_num=0, initial_num_steps=1)
    assert json.loads(capsys.readouterr().out) == {}

    # 4. Completely empty identity returns no path and fails open cleanly.
    empty_payload = HookPayload({"hook_event_name": "PreInvocation"})
    journal = HookJournal.beside(None, "antigravity")
    assert not antigravity_compaction.check_and_advance_compaction(empty_payload, journal).compacted
