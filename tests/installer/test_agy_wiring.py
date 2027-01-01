"""Antigravity installation, its wire formats and session isolation."""

import json
from uuid import uuid4

import pytest

from lncontextservice.hooks import antigravity
from lncontextservice.hooks.reminder_tools import record_name
from lncontextservice.hooks.agy_response_spool import (
    PRE_INVOCATION_ABSENT,
    PRE_INVOCATION_UNREADABLE,
    PRE_INVOCATION_UNRECOGNIZED,
    PRE_INVOCATION_WIRED,
)
from lncontextservice.installer import agy_wiring
from lncontextservice.installer.hook_presence import agy_presence
from lncontextservice.installer.wiring_intent import WiringIntent
from lncontextservice.surface.agy_call_attribution import resolve_agy_caller
from lncontextservice.surface.context_stamp import client_context_of
from lncontextservice.surface.hook_wiring_check import HookWiringCheck
from lninstallbase.locations import InstallerLocations


def test_install_merges_repeatably_and_reports_disabled_hooks(tmp_path):
    intent = WiringIntent(InstallerLocations.from_runtime())
    assert agy_wiring.install(tmp_path, intent, "1", mcp=True).state == "skipped"
    (tmp_path / ".gemini/antigravity-cli").mkdir(parents=True)
    config = agy_wiring.config_dir(tmp_path)
    config.mkdir()
    mcp = config / agy_wiring.MCP_FILE
    hook = config / agy_wiring.HOOK_FILE
    mcp.touch()  # agy 1.5.25 leaves an empty configuration after onboarding
    hook.write_text('{"another-hook": {}}', encoding="utf-8")
    for kind in (True, False):
        assert agy_wiring.install(tmp_path, intent, "1", mcp=kind).state == "wrote"
        assert agy_wiring.install(tmp_path, intent, "2", mcp=kind).state == "same"
    assert json.loads(mcp.read_text(encoding="utf-8"))["mcpServers"]["ln-context"]["env"] == intent.environment()
    assert agy_presence(tmp_path).complete()
    hooks = json.loads(hook.read_text(encoding="utf-8"))
    assert hooks["another-hook"] == {}
    hooks["ln-context"]["enabled"] = False
    hook.write_text(json.dumps(hooks), encoding="utf-8")
    assert not agy_presence(tmp_path).complete()
    assert agy_wiring.install(tmp_path, intent, "3", mcp=False).state == "different"
    assert json.loads(hook.read_text(encoding="utf-8")) == hooks


def test_invalid_existing_config_survives(tmp_path):
    (tmp_path / ".gemini/antigravity-cli").mkdir(parents=True)
    config = agy_wiring.config_dir(tmp_path)
    config.mkdir()
    path = config / agy_wiring.MCP_FILE
    path.write_bytes(b"{broken")
    with pytest.raises(ValueError):
        agy_wiring.install(tmp_path, WiringIntent(InstallerLocations.from_runtime()), "1", mcp=True)
    assert path.read_bytes() == b"{broken"


@pytest.mark.parametrize("lazy", [True, False])
def test_native_post_tool_and_call_agree_on_each_conversation(lazy):
    observed = set()
    for _ in range(2):
        session = str(uuid4())
        meta = {"antigravity.google/conversation_id": session}
        caller = resolve_agy_caller(meta, lambda: "")
        assert caller and caller.caller_key == f"agy:{session}"
        assert resolve_agy_caller(meta, lambda: "codex:other") is None
        call = {"name": "mcp_ln_context_get_nodes", "args": {}}
        if lazy:
            call = {"name": "call_mcp_tool", "args": {"ServerName": "ln-context", "ToolName": "get_nodes"}}
        payload = antigravity.parse(json.dumps({
            "conversationId": session, "hookEventName": "PostToolUse", "cwd": "/work",
            "toolCall": call, "result": json.dumps({"client_context": session}),
        }))
        assert record_name(payload.tool_name()) == "get_nodes"
        assert client_context_of(payload.tool_response_value()) == session
        assert caller.caller_key == f"agy:{payload.session()}"
        observed.add(caller.caller_key)
    assert len(observed) == 2


def test_failed_file_tool_and_foreign_server_are_not_recorded_as_success():
    payload = antigravity.parse(json.dumps({
        "hookEventName": "PostToolUse", "error": "permission denied",
        "toolCall": {"name": "write_file", "args": {"Path": "/work/a"}},
    }))
    assert payload.event() == "PostToolUseFailure"
    assert payload.tool_input() == {"file_path": "/work/a"}
    other = antigravity.parse(json.dumps({"toolCall": {
        "name": "call_mcp_tool", "args": {"ServerName": "other", "ToolName": "get_nodes"},
    }}))
    assert not record_name(other.tool_name())


def test_launcher_consults_the_hook_payload_cwd():
    from lncontextservice.installer.launcher_wiring import hook_storeless_modules

    assert antigravity.__name__ in hook_storeless_modules()


def test_rewire_relocates_python_and_keeps_user_env(tmp_path):
    (tmp_path / ".gemini/antigravity-cli").mkdir(parents=True)
    original = WiringIntent(InstallerLocations("/old/python3", "/old/src"))
    current = WiringIntent(InstallerLocations("/new/python3", "/new/src"))
    agy_wiring.install(tmp_path, original, "1", mcp=True)
    path = agy_wiring.config_dir(tmp_path) / agy_wiring.MCP_FILE
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["mcpServers"]["ln-context"]["env"]["EXTRA"] = "kept"
    path.write_text(json.dumps(doc), encoding="utf-8")
    outcome = agy_wiring.install(tmp_path, current, "2", mcp=True, rewire=True)
    assert outcome.state == "wrote"
    entry = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["ln-context"]
    assert entry["command"] == "/new/python3"
    assert entry["env"] == {**current.environment(), "EXTRA": "kept"}


@pytest.mark.parametrize("product", ["antigravity", "antigravity-cli", "antigravity-ide"])
def test_each_antigravity_product_alone_is_wired(tmp_path, product):
    intent = WiringIntent(InstallerLocations.from_runtime())
    (tmp_path / ".gemini").mkdir()
    (tmp_path / ".gemini" / product).write_text("a file is no product directory", encoding="utf-8")
    skipped = agy_wiring.install(tmp_path, intent, "1", mcp=True)
    assert skipped.state == "skipped" and not agy_wiring.config_dir(tmp_path).exists()
    (tmp_path / ".gemini" / product).unlink()
    (tmp_path / ".gemini" / product).mkdir()
    agy_wiring.config_dir(tmp_path).mkdir()
    for kind in (True, False):
        assert agy_wiring.install(tmp_path, intent, "1", mcp=kind).state == "wrote"
    assert agy_presence(tmp_path).complete()


def test_workspace_free_hook_does_not_attach_to_the_config_directory(monkeypatch, capsys):
    import io
    import sys
    from lncontextservice.hooks import agy_workspace_binding, hook_entry

    def unexpected(*args, **kwargs):
        pytest.fail("a workspace-free agy hook looked up a project")

    monkeypatch.setattr(hook_entry, "site_from_payload_cwd", unexpected)
    monkeypatch.setattr(agy_workspace_binding, "discover_store", unexpected)
    monkeypatch.setattr(hook_entry, "reconfigure_stdio_utf8", lambda: None)
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"hookEventName":"PreToolUse","cwd":""}'))
    assert antigravity.main() == 0
    assert json.loads(capsys.readouterr().out) == {"decision": "allow"}


def test_hooks_include_pre_invocation_and_auto_upgrade_from_four_events(tmp_path):
    intent = WiringIntent(InstallerLocations.from_runtime())
    (tmp_path / ".gemini/antigravity-cli").mkdir(parents=True)
    config = agy_wiring.config_dir(tmp_path)
    config.mkdir()
    hook_path = config / agy_wiring.HOOK_FILE
    legacy_four = {
        "custom-user-hook": {"PreInvocation": [{"type": "command", "command": "./custom.sh"}]},
        "ln-context": agy_wiring._hooks_for(agy_wiring.PREVIOUS_HOOK_EVENTS),
    }
    hook_path.write_text(json.dumps(legacy_four, indent=2) + "\n", encoding="utf-8")

    assert agy_wiring.missing_hooks(legacy_four) == ("PreInvocation",)
    presence_before = agy_presence(tmp_path)
    assert not presence_before.complete()
    assert presence_before.missing_events == ("PreInvocation",)
    check = HookWiringCheck(tmp_path / "project", tmp_path, None, "python -m lninstaller")
    warning_before = check.warning("antigravity-client")
    assert "PreInvocation" in warning_before

    outcome = agy_wiring.install(tmp_path, intent, "upgrade-1", mcp=False)
    assert outcome.state == "wrote"
    upgraded = json.loads(hook_path.read_text(encoding="utf-8"))
    assert upgraded["custom-user-hook"] == legacy_four["custom-user-hook"]
    assert tuple(upgraded["ln-context"].keys()) == (
        "SessionStart",
        "PreToolUse",
        "PostToolUse",
        "PreInvocation",
        "Stop",
    )
    assert isinstance(upgraded["ln-context"]["PreInvocation"], list)
    assert "command" in upgraded["ln-context"]["PreInvocation"][0]
    assert agy_presence(tmp_path).complete()
    assert check.warning("antigravity-client") == ""
    assert agy_wiring.install(tmp_path, intent, "upgrade-2", mcp=False).state == "same"


def test_customised_four_event_hooks_entry_still_reports_conflict(tmp_path):
    intent = WiringIntent(InstallerLocations.from_runtime())
    (tmp_path / ".gemini/antigravity-cli").mkdir(parents=True)
    config = agy_wiring.config_dir(tmp_path)
    config.mkdir()
    hook_path = config / agy_wiring.HOOK_FILE
    customised = agy_wiring._hooks_for(agy_wiring.PREVIOUS_HOOK_EVENTS)
    customised["SessionStart"][0]["timeout"] = 99
    doc = {"ln-context": customised}
    hook_path.write_text(json.dumps(doc), encoding="utf-8")

    outcome = agy_wiring.install(tmp_path, intent, "custom-1", mcp=False)
    assert outcome.state == "different"
    assert json.loads(hook_path.read_text(encoding="utf-8")) == doc


def test_parse_preserves_pre_invocation_and_transcript_fields():
    payload = antigravity.parse(json.dumps({
        "hookEventName": "PreInvocation",
        "conversationId": "conv-123",
        "cwd": "/work/proj",
        "transcriptPath": "/brain/conv-123/transcript.jsonl",
        "artifactDirectoryPath": "/brain/conv-123",
        "invocationNum": 2,
        "initialNumSteps": 47,
    }))
    assert payload.event() == "PreInvocation"
    assert payload.session() == "conv-123"
    assert payload.cwd() == "/work/proj"
    assert payload.text("transcript_path") == "/brain/conv-123/transcript.jsonl"
    assert payload.text("artifact_directory_path") == "/brain/conv-123"
    assert payload.integer("invocation_num") == 2
    assert payload.integer("initial_num_steps") == 47


@pytest.mark.parametrize(("entry", "state"), [
    (None, PRE_INVOCATION_ABSENT),
    ({}, PRE_INVOCATION_ABSENT),
    ({"PreInvocation": []}, PRE_INVOCATION_ABSENT),
    ({"PreInvocation": "text"}, PRE_INVOCATION_ABSENT),
    ({"PreInvocation": [None, {"type": "command"}, {"command": " "}, {"hooks": [7]}]}, PRE_INVOCATION_ABSENT),
    ({"Stop": [{"command": "/opt/site/run-hooks"}]}, PRE_INVOCATION_ABSENT),
    ({"PreInvocation": [{"command": "/opt/site/run-hooks"}], "enabled": False}, PRE_INVOCATION_ABSENT),
    ({"PreInvocation": [{"command": "/opt/site/run-hooks"}]}, PRE_INVOCATION_UNRECOGNIZED),
    ({"PreInvocation": [{"hooks": [{"command": "/opt/site/run-hooks"}]}]}, PRE_INVOCATION_UNRECOGNIZED),
    ({"PreInvocation": [{"command": "ln-context-hook --global lncontextservice.hooks.antigravity"}]},
     PRE_INVOCATION_WIRED),
])
def test_the_state_of_pre_invocation_in_our_entry(tmp_path, entry, state):
    """"""
    document = {"other": {"PreInvocation": [{"command": "/opt/else"}]}}
    if entry is not None:
        document["ln-context"] = entry
    assert agy_wiring.pre_invocation_state(document) == state
    check = HookWiringCheck(tmp_path, tmp_path, None, "python -m lninstaller")
    assert check.agy_pre_invocation_state() == PRE_INVOCATION_ABSENT, "no hooks.json"
    path = agy_wiring.config_dir(tmp_path) / agy_wiring.HOOK_FILE
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    assert check.agy_pre_invocation_state() == state
    path.write_text("{ not json", encoding="utf-8")
    assert check.agy_pre_invocation_state() == PRE_INVOCATION_UNREADABLE
