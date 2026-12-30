"""Antigravity warm_up_manual direct injection and >7KB MCP spool->PreInvocation bridge."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hook_stage import HookStage
from write_stage import CONCEPT

from lncontext.body.notice import Notice
from lncontextservice.hooks import agy_response_render, agy_response_spool, antigravity
from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.installer import agy_wiring
from lncontextservice.installer.wiring_intent import WiringIntent
from lncontextservice.plugin_skill import warm_up_manual
from lncontextservice.surface import surface_response
from lncontextservice.surface.hook_wiring_check import HookWiringCheck
from lncontextservice.surface.mcp_server import McpServer, ToolSpec
from lncontextservice.surface.request_shape import RequestShape
from lninstallbase.locations import InstallerLocations
from lncontextservice.caller_names import AGY_NAMESPACE

AGY_CONV_1 = "11111111-1111-4111-8111-111111111111"
AGY_CONV_2 = "22222222-2222-4222-8222-222222222222"
AGY_CONV_3 = "33333333-3333-4333-8333-333333333333"
AGY_CONV_4 = "44444444-4444-4444-8444-444444444444"
AGY_CONV_5 = "55555555-5555-4555-8555-555555555555"


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _wire_agy_hooks(home: Path, *, events: tuple[str, ...] | None = None) -> HookWiringCheck:
    (home / ".gemini" / "antigravity-cli").mkdir(parents=True, exist_ok=True)
    config = agy_wiring.config_dir(home)
    config.mkdir(parents=True, exist_ok=True)
    if events is None:
        intent = WiringIntent(InstallerLocations.from_runtime())
        assert agy_wiring.install(home, intent, "test", mcp=False).state in ("wrote", "same")
    else:
        doc = {"ln-context": agy_wiring._hooks_for(events)}
        (config / agy_wiring.HOOK_FILE).write_text(json.dumps(doc), encoding="utf-8")
    return HookWiringCheck(home / "project", home, None, "python -m lninstaller")


def _tool_spec(name: str, payload: dict[str, Any]) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=f"test tool {name}",
        shape=RequestShape(name, ()),
        call=lambda _args: payload,
        access_tag="read",
    )


def _rpc_call(name: str, *, session_id: str | None = AGY_CONV_1) -> dict[str, Any]:
    params: dict[str, Any] = {"name": name, "arguments": {}}
    if session_id is not None:
        params["_meta"] = {agy_response_spool.AGY_CONVERSATION_META_KEY: session_id}
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}


def _run_agy(
    stage: HookStage,
    event: str,
    *,
    session_id: str = "agy-conv-1",
    transcript: Path | None = None,
    artifact_dir: Path | None = None,
    invocation_num: int = 0,
    initial_num_steps: int = 1,
) -> None:
    raw: dict[str, Any] = {
        "hookEventName": event,
        "conversationId": session_id,
        "cwd": str(stage.root),
        "invocationNum": invocation_num,
        "initialNumSteps": initial_num_steps,
    }
    if transcript is not None:
        raw["transcriptPath"] = str(transcript)
    if artifact_dir is not None:
        raw["artifactDirectoryPath"] = str(artifact_dir)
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


# ---------------------------------------------------------------- warm_up_manual direct injection


def test_session_start_and_compaction_inject_warm_up_manual_without_role_guides(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    stage.plant("warm manual concept", CONCEPT)
    artifact_dir = tmp_path / "brain" / "s1"
    transcript = artifact_dir / "transcript.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text(json.dumps({"step_index": 0, "type": "USER_INPUT"}) + "\n", encoding="utf-8")

    _run_agy(stage, "SessionStart", session_id="s1", transcript=transcript, artifact_dir=artifact_dir)
    start_out = json.loads(capsys.readouterr().out)
    start_text = start_out["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert start_text.startswith(warm_up_manual() + "\n\n[ln_context]")
    assert "warm manual concept" in start_text
    assert "designer_asking_policy" not in start_text
    assert "stage_guides" not in start_text

    # Trigger compaction CHECKPOINT and verify PreInvocation also injects warm_up_manual + coordinates.
    with transcript.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"step_index": 3, "type": "CHECKPOINT"}) + "\n")
    _run_agy(stage, "PreInvocation", session_id="s1", transcript=transcript, artifact_dir=artifact_dir)
    compact_out = json.loads(capsys.readouterr().out)
    compact_text = compact_out["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert compact_text.startswith(warm_up_manual() + "\n\n[ln_context]")
    assert "warm manual concept" in compact_text
    assert "stage_guides" not in compact_text


def test_coordinate_supply_failure_still_injects_warm_up_manual(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    def broken(*args: object, **kwargs: object) -> str:
        raise RuntimeError("coordinate failure witness")

    monkeypatch.setattr(antigravity.session_start, "supply_text", broken)
    _run_agy(stage, "SessionStart", session_id="s-fail")
    out = json.loads(capsys.readouterr().out)
    assert out["injectSteps"][0]["systemMessage"]["systemMessage"] == warm_up_manual()


# ---------------------------------------------------------------- renderer & chunking


def test_renderer_preserves_all_seven_bridge_tools_losslessly_and_splits_large_text() -> None:
    samples: dict[str, dict[str, Any]] = {
        "declare_roles": {
            "ok": True,
            "result": {
                "role_names": ["designer", "implementer"],
                "writing_stage_names": ["concept", "implementation"],
                "confronting_stage_names": ["concept"],
                "todo_stage_names": ["behaviour"],
                "changed_flag": True,
                "role_policy": "warn",
                "stage_guides": [{"stage_names": ["implementation"], "source_tag": "follows",
                                  "text": "FULL_GUIDE_MARKER_12345", "base_changed_flag": False}],
                "designer_asking_policy": {"ask_when": "together_at_end", "approval_when": "explicit_only",
                                           "text": "ASKING_POLICY_MARKER_67890"},
                "notices": [{"kind_tag": "context_epoch_cleared"}],
            },
        },
        "get_nodes": {
            "ok": True,
            "result": {
                "asked_count": 1, "current_count": 1, "deleted_count": 0, "absent_count": 0,
                "node_nos": [20886],
                "entries": [{
                    "node_no": 20886, "kind_tag": "current",
                    "item": {
                        "node_no": 20886, "stage_tag": "behaviour", "summary_text": "SUM_20886",
                        "body_text": "BODY_20886_COMPLETE", "body_state": "whole",
                        "citations": [{"cited_no": 20876, "stage_tag": "concept", "state_tag": "cited",
                                       "text": "CITED_TEXT_20876"}],
                        "notices": [{"kind_tag": "citations_truncated", "citations_total": 5}],
                        "node_state": {"work_state_tag": "waiting", "child_nos": ["20899o"]},
                    },
                }],
                "axis_nodes": [{"node_no": 20876, "stage_tag": "concept", "summary_text": "AXIS_SUM",
                                "body_text": "AXIS_BODY_20876"}],
            },
        },
        "retrieve_nodes": {
            "ok": True,
            "result": {
                "population": 100, "above_threshold_count": 2, "similar_nos": ["10o"],
                "similar_nodes": [{"node_no": 10, "stage_tag": "concept", "summary_text": "RET_SUM",
                                   "body_text": "RET_BODY_10"}],
                "nodes_by_parent": [{"parent_no": "1o", "parent_summary_text": "P1",
                                     "members": [{"node_no": 11, "stage_tag": "structure", "summary_text": "M11"}]}],
            },
        },
        "create_draft": {
            "ok": True,
            "result": {
                "draft_no": 21000, "expires_time": "2026-12-12T15:00:00Z",
                "commit_calls": {"commit_draft": {"arguments": {"draft_no": 21000, "parent_no": 20886}}},
                "similarity_report": {
                    "decision_fit_nos": [20876],
                    "listed_nodes": [{"node_no": 20886, "stage_tag": "behaviour",
                                      "summary_text": "PARENT_SUM", "body_text": "PARENT_BODY_FULL"}],
                    "similar_nodes": [{"node_no": 101, "stage_tag": "implementation",
                                       "summary_text": "SIM_101", "body_text": "SIM_BODY_101"}],
                },
            },
        },
        "get_upstream_report": {
            "ok": True,
            "result": {
                "report_id": "r1", "node_no": 20886, "piece_index": 0, "entry_count": 1,
                "complete_flag": True,
                "items": [
                    {"item_tag": "entry", "node_no": 20876, "stage_tag": "concept", "summary_text": "UP_SUM"},
                    {"item_tag": "text", "node_no": 20876, "revision_ordinal": 1, "body_offset": 0,
                     "continued_flag": False, "body_text": "UPSTREAM_TEXT_FULL"},
                ],
            },
        },
        "get_work_chain_omitting_bodies_in_context": {
            "ok": True,
            "result": {
                "node_nos": [20886], "piece_index": 0, "item_count": 1, "known_count": 0, "sent_count": 1,
                "complete_flag": True,
                "items": [{"node_no": 20886, "revision_ordinal": 1, "stage_tag": "behaviour",
                           "summary_text": "CHAIN_SUM", "body_state": "whole", "body_text": "CHAIN_BODY_FULL"}],
            },
        },
        "get_node_revision": {
            "ok": True,
            "result": {
                "node_no": 20886, "revision_ordinal": 1, "revision_count": 2, "past_flag": True,
                "verb_tag": "add", "summary_text": "REV_SUM", "body_text": "REV_BODY_FULL",
            },
        },
    }
    expected_markers = {
        "declare_roles": ("FULL_GUIDE_MARKER_12345", "ASKING_POLICY_MARKER_67890", "context_epoch_cleared"),
        "get_nodes": ("SUM_20886", "BODY_20886_COMPLETE", "CITED_TEXT_20876", "citations_truncated", "AXIS_BODY_20876"),
        "retrieve_nodes": ("RET_SUM", "RET_BODY_10", "M11"),
        "create_draft": ("[20876]", "PARENT_BODY_FULL", "SIM_BODY_101"),
        "get_upstream_report": ("UP_SUM", "UPSTREAM_TEXT_FULL"),
        "get_work_chain_omitting_bodies_in_context": ("CHAIN_SUM", "CHAIN_BODY_FULL"),
        "get_node_revision": ("REV_SUM", "REV_BODY_FULL"),
    }
    assert set(samples) == set(agy_response_render.BRIDGE_TOOLS)
    for tool_name, payload in samples.items():
        rendered = agy_response_render.render_tool_response_text(tool_name, payload)
        assert rendered.startswith(f"[ln_context:{tool_name}]")
        for marker in expected_markers[tool_name]:
            assert marker in rendered

    # Chunk splitting preserves 100% of lines in order under step ceiling.
    big_text = "\n".join(f"line-{idx:04d}-" + ("x" * 100) for idx in range(400))
    parts = agy_response_render.split_into_steps(big_text, max_chars=agy_response_render.SPOOL_STEP_MAX_CHARS)
    assert len(parts) >= 2
    assert all(len(part) <= agy_response_render.SPOOL_STEP_MAX_CHARS for part in parts)
    assert parts[0].startswith("[part 1/")
    assert "line-0000-" in parts[0]
    assert "line-0399-" in parts[-1]


# ---------------------------------------------------------------- spool ordering, isolation, stale cleanup, fail-open


def test_spool_preserves_parallel_order_consumes_once_isolates_sessions_and_prunes_stale(tmp_path: Path) -> None:
    spool_root = tmp_path / "spool"
    journal = HookJournal.beside(None, "antigravity")

    # Unsafe session id with path traversal is hashed safely under spool_root.
    traversal_dir = agy_response_spool.session_spool_dir("../../escape", spool_root)
    assert traversal_dir is not None and traversal_dir.parent == spool_root

    # Multiple sequential/parallel writes keep strict FIFO order.
    agy_response_spool.write_spooled_steps("sess-A", "declare_roles", ("A-1",), spool_root=spool_root)
    agy_response_spool.write_spooled_steps("sess-A", "get_nodes", ("A-2a", "A-2b"), spool_root=spool_root)
    agy_response_spool.write_spooled_steps("sess-B", "get_nodes", ("B-1",), spool_root=spool_root)

    # Plant a corrupt spool file inside sess-A to verify fail-open drop without losing valid entries.
    dir_a = agy_response_spool.session_spool_dir("sess-A", spool_root)
    assert dir_a is not None
    (dir_a / "000099_corrupt.json").write_text("{broken", encoding="utf-8")

    # Single-shot consume returns exact order and clears all files (including corrupt).
    assert agy_response_spool.consume_spooled_steps("sess-A", journal, spool_root=spool_root) == ("A-1", "A-2a", "A-2b")
    assert agy_response_spool.consume_spooled_steps("sess-A", journal, spool_root=spool_root) == ()
    assert agy_response_spool.consume_spooled_steps("sess-B", journal, spool_root=spool_root) == ("B-1",)
    assert agy_response_spool.consume_spooled_steps("sess-B", journal, spool_root=spool_root) == ()

    # Stale spool pruning removes old files and empty directories while keeping fresh ones.
    old_file = agy_response_spool.write_spooled_steps("sess-old", "get_nodes", ("OLD",), spool_root=spool_root)
    fresh_file = agy_response_spool.write_spooled_steps("sess-fresh", "get_nodes", ("FRESH",), spool_root=spool_root)
    old_ts = time.time() - (agy_response_spool.SPOOL_STALE_SECONDS + 120)
    os.utime(old_file, (old_ts, old_ts))
    os.utime(old_file.parent, (old_ts, old_ts))
    assert agy_response_spool.prune_stale_spools(spool_root) >= 1
    assert not old_file.exists()
    assert fresh_file.exists()


# ---------------------------------------------------------------- end-to-end McpServer -> PreInvocation


def test_mcp_server_spools_oversized_essential_tools_and_pre_invocation_injects_once(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    hook_check = _wire_agy_hooks(home)
    assert hook_check.agy_pre_invocation_wired()

    big_guide = "ROLE_GUIDE_BODY " + ("G" * 8_500) + " ROLE_GUIDE_END"
    big_node_body = "NODE_20886_START " + ("N" * 8_500) + " NODE_20886_END"
    big_subtree_text = "SUBTREE_BODY " + ("S" * 9_000)

    specs = (
        _tool_spec("declare_roles", {
            "ok": True,
            "result": {
                "role_names": ["implementer"],
                "writing_stage_names": ["implementation", "integration"],
                "changed_flag": True,
                "role_policy": "warn",
                "stage_guides": [{"stage_names": ["implementation"], "source_tag": "follows", "text": big_guide}],
            },
        }),
        _tool_spec("get_nodes", {
            "ok": True,
            "result": {
                "asked_count": 1, "current_count": 1, "deleted_count": 0, "absent_count": 0,
                "node_nos": [20886],
                "entries": [{"node_no": 20886, "kind_tag": "current",
                             "item": {"node_no": 20886, "stage_tag": "behaviour", "summary_text": "S",
                                      "body_text": big_node_body, "body_state": "whole"}}],
            },
        }),
        _tool_spec("get_subtree", {
            "ok": True,
            "result": {"root_no": 20842, "text": big_subtree_text},
        }),
        _tool_spec("get_node_revision", {
            "ok": True,
            "result": {"node_no": 1, "revision_ordinal": 1, "summary_text": "small", "body_text": "tiny"},
        }),
    )
    server = McpServer(specs, context_id="ctx-agy-1", hook_check=hook_check)

    # 1. Oversized declare_roles + get_nodes in same turn -> slim envelopes with client_context, spooled in order.
    ans_roles = server.handle(_rpc_call("declare_roles", session_id=AGY_CONV_1))
    ans_nodes = server.handle(_rpc_call("get_nodes", session_id=AGY_CONV_1))
    assert ans_roles is not None and ans_nodes is not None
    roles_text = ans_roles["result"]["content"][0]["text"]
    nodes_text = ans_nodes["result"]["content"][0]["text"]
    assert len(roles_text.encode("utf-8")) < agy_response_spool.SPOOL_THRESHOLD_BYTES
    assert len(nodes_text.encode("utf-8")) < agy_response_spool.SPOOL_THRESHOLD_BYTES
    roles_doc = json.loads(roles_text)
    nodes_doc = json.loads(nodes_text)
    assert roles_doc["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG
    assert roles_doc["client_context"] == "ctx-agy-1"
    assert roles_doc["result"]["role_names"] == ["implementer"]
    assert nodes_doc["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG
    assert nodes_doc["client_context"] == "ctx-agy-1"
    assert nodes_doc["result"]["node_nos"] == [20886]

    # 2. Excluded list/graph tool (get_subtree) >7KB is NOT spooled.
    ans_sub = server.handle(_rpc_call("get_subtree", session_id=AGY_CONV_1))
    assert ans_sub is not None
    sub_doc = json.loads(ans_sub["result"]["content"][0]["text"])
    assert "delivered_via" not in sub_doc
    assert sub_doc["result"]["text"] == big_subtree_text

    # 3. Small essential tool (<=7KB) is NOT spooled.
    ans_small = server.handle(_rpc_call("get_node_revision", session_id=AGY_CONV_1))
    assert ans_small is not None
    small_doc = json.loads(ans_small["result"]["content"][0]["text"])
    assert "delivered_via" not in small_doc and small_doc["result"]["body_text"] == "tiny"

    # 4. PreInvocation consumes both spooled responses in FIFO order and injects via injectSteps.
    _run_agy(stage, "PreInvocation", session_id=AGY_CONV_1)
    pre_out = json.loads(capsys.readouterr().out)
    steps = pre_out["injectSteps"]
    assert len(steps) == 2
    assert "ROLE_GUIDE_BODY" in steps[0]["systemMessage"]["systemMessage"]
    assert "ROLE_GUIDE_END" in steps[0]["systemMessage"]["systemMessage"]
    assert "NODE_20886_START" in steps[1]["systemMessage"]["systemMessage"]
    assert "NODE_20886_END" in steps[1]["systemMessage"]["systemMessage"]

    # 5. Next PreInvocation emits {} (single-shot consumption, zero duplicate).
    _run_agy(stage, "PreInvocation", session_id=AGY_CONV_1)
    assert json.loads(capsys.readouterr().out) == {}


def test_mcp_server_fails_open_when_unwired_non_agy_or_spool_unwritable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_body = "B" * 8_500
    spec = _tool_spec("get_nodes", {
        "ok": True,
        "result": {
            "asked_count": 1, "current_count": 1, "deleted_count": 0, "absent_count": 0,
            "node_nos": [1],
            "entries": [{"node_no": 1, "kind_tag": "current",
                         "item": {"node_no": 1, "stage_tag": "concept", "summary_text": "S",
                                  "body_text": big_body, "body_state": "whole"}}],
        },
    })

    # 1. Old 4-event hooks.json (PreInvocation missing) -> fail-open, full response returned.
    old_home = tmp_path / "old-home"
    old_check = _wire_agy_hooks(old_home, events=agy_wiring.PREVIOUS_HOOK_EVENTS)
    assert not old_check.agy_pre_invocation_wired()
    ans_old = McpServer((spec,), hook_check=old_check).handle(_rpc_call("get_nodes", session_id=AGY_CONV_2))
    assert ans_old is not None and big_body in ans_old["result"]["content"][0]["text"]

    # 2. Non-agy caller (no conversation_id in _meta) -> full response returned.
    wired_home = tmp_path / "wired-home"
    wired_check = _wire_agy_hooks(wired_home)
    ans_other = McpServer((spec,), hook_check=wired_check).handle(_rpc_call("get_nodes", session_id=None))
    assert ans_other is not None and big_body in ans_other["result"]["content"][0]["text"]

    # 3. Unwritable spool path (regular file where the spool directory would stand) -> fail-open, full response returned.
    blocked = agy_response_spool.default_spool_root(wired_home)
    blocked.parent.mkdir(parents=True, exist_ok=True)
    blocked.write_text("blocking-file", encoding="utf-8")
    ans_blocked = McpServer((spec,), hook_check=wired_check).handle(_rpc_call("get_nodes", session_id=AGY_CONV_2))
    assert ans_blocked is not None and big_body in ans_blocked["result"]["content"][0]["text"]
    assert blocked.read_text(encoding="utf-8") == "blocking-file"


# ---------------------------------------------------------------- review follow-ups


def test_top_level_surface_notices_preserved_losslessly_through_the_spool(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """surface_response.answered places notices at top-level payload['notices']; preserve 100%."""
    home = tmp_path / "notices-home"
    monkeypatch.setattr(Path, "home", lambda: home)
    hook_check = _wire_agy_hooks(home)

    big_body = "NOTICE_BODY_START " + ("N" * 8_500) + " NOTICE_BODY_END"
    top_notices = (
        Notice(
            kind="upstream_report_available",
            values={"node_nos": [20886], "next_tool": "get_upstream_report"},
        ),
        Notice(kind="session_unbound", values={"reason_tag": "not_bound", "message_text": "bind context first"}),
        Notice(kind="bodies_sent_in_full", values={"reason_tag": "no_session", "message_text": "omission paused"}),
    )
    surface_payload = surface_response.answered(
        "get_nodes",
        {
            "asked_count": 1, "current_count": 1, "deleted_count": 0, "absent_count": 0,
            "node_nos": [20886],
            "entries": [{
                "node_no": 20886, "kind_tag": "current",
                "item": {
                    "node_no": 20886, "stage_tag": "behaviour", "summary_text": "Top notice test",
                    "body_text": big_body, "body_state": "whole",
                },
            }],
        },
        notices=top_notices,
    )
    assert "notices" in surface_payload and "notices" not in surface_payload["result"]

    # 1. Direct McpServer path preserves top-level notices in both slim envelope and injected PreInvocation text.
    server = McpServer((_tool_spec("get_nodes", surface_payload),), context_id="ctx-n", hook_check=hook_check)
    direct_out = server.handle(_rpc_call("get_nodes", session_id=AGY_CONV_4))
    assert direct_out is not None
    direct_text = direct_out["result"]["content"][0]["text"]
    assert len(direct_text.encode("utf-8")) < agy_response_spool.SPOOL_THRESHOLD_BYTES
    direct_env = json.loads(direct_text)
    assert direct_env["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG
    assert direct_env["notices"] == surface_payload["notices"]

    _run_agy(stage, "PreInvocation", session_id=AGY_CONV_4)
    direct_injected = json.loads(capsys.readouterr().out)["injectSteps"][0]["systemMessage"]["systemMessage"]
    for marker in (
        "NOTICE_BODY_START", "NOTICE_BODY_END",
        "upstream_report_available", "get_upstream_report", "[20886]",
        "session_unbound", "not_bound", "bind context first",
        "bodies_sent_in_full", "omission paused",
    ):
        assert marker in direct_injected

class _BoundAttribution:
    def __init__(self, bound: str) -> None:
        self._bound = bound

    def lookup(self, tool_use_id: str) -> str | None:
        del tool_use_id
        return None

    def bound_session(self) -> str:
        return self._bound


def test_spool_requires_actual_agy_namespace_attribution(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """non-agy bound caller carrying conversation_id meta must not spool; genuine AGY_NAMESPACE must spool."""
    home = tmp_path / "attr-home"
    monkeypatch.setattr(Path, "home", lambda: home)
    hook_check = _wire_agy_hooks(home)
    spool_root = agy_response_spool.default_spool_root(home)

    big_body = "ATTR_BODY_START " + ("A" * 8_500) + " ATTR_BODY_END"
    payload = surface_response.answered(
        "get_nodes",
        {
            "asked_count": 1, "current_count": 1, "deleted_count": 0, "absent_count": 0,
            "node_nos": [20926],
            "entries": [{
                "node_no": 20926, "kind_tag": "current",
                "item": {"node_no": 20926, "stage_tag": "reflection", "summary_text": "Attr",
                         "body_text": big_body, "body_state": "whole"},
            }],
        },
        notices=(),
    )
    spec = _tool_spec("get_nodes", payload)

    # 1. Direct McpServer bound to codex:bound with a valid agy UUID in _meta -> NOT spooled, 0 spool files.
    codex_server = McpServer((spec,), attribution=_BoundAttribution("codex:bound"), hook_check=hook_check)
    codex_out = codex_server.handle(_rpc_call("get_nodes", session_id=AGY_CONV_4))
    assert codex_out is not None
    codex_doc = json.loads(codex_out["result"]["content"][0]["text"])
    assert "delivered_via" not in codex_doc
    assert big_body in codex_out["result"]["content"][0]["text"]
    assert not spool_root.exists() or not list(spool_root.rglob("*.json"))

    # 2. Direct McpServer with non-UUID conversation_id string -> rejected by resolve_agy_caller, 0 spool files.
    plain_server = McpServer((spec,), hook_check=hook_check)
    non_uuid_out = plain_server.handle(_rpc_call("get_nodes", session_id="not-a-valid-uuid"))
    assert non_uuid_out is not None
    assert "delivered_via" not in json.loads(non_uuid_out["result"]["content"][0]["text"])
    assert not spool_root.exists() or not list(spool_root.rglob("*.json"))

    # 3. Direct McpServer genuinely attributed to AGY_NAMESPACE -> spools normally & injects once.
    agy_attr = _BoundAttribution(f"{AGY_NAMESPACE}:{AGY_CONV_4}")
    agy_server = McpServer((spec,), attribution=agy_attr, hook_check=hook_check)
    agy_out = agy_server.handle(_rpc_call("get_nodes", session_id=AGY_CONV_4))
    assert agy_out is not None
    agy_doc = json.loads(agy_out["result"]["content"][0]["text"])
    assert agy_doc["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG
    _run_agy(stage, "PreInvocation", session_id=AGY_CONV_4)
    injected = json.loads(capsys.readouterr().out)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "ATTR_BODY_START" in injected and "ATTR_BODY_END" in injected

