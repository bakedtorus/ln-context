"""The declared roles are bound to the model context they were declared in, and refuse keeps the recorded role.

The stage is direct: the hook records each call's caller in the session state file and a conversation server answers it,
as Claude Code does. A context is the session's epoch in that file — SessionStart(compact) raises it, resume does not.

* a new connection of the same session, and a restarted server, still hold the role;
* compaction leaves the role undeclared, the same role declared again stands, with its guidance;
* under refuse a session after compaction declares again only the role recorded for it — another role is refused
  with that role in the refusal, and a role refusal of a write carries it too; under warn another role stands;
* a new session key (what /clear gives) declares any role;
* a slot written before the context token is undeclared, and under refuse it is the recorded role;
* SessionStart(clear) forgets the role of that session and its subagents, whether or not the host gave a new id, and
  compaction does not;
* a set carried to a new session key is its recorded role and undeclared, and a repeated carry leaves a role declared
  since as it stands.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.interface_text import REASON_ROLE_CHANGE_NEEDS_CLEAR, ROOT_NODE_NO
from lncontextservice.hooks import codex_session_start, post_tool_dispatch, reminder_hook, session_start
from lncontextservice.surface.call_attribution import TOOL_USE_META_KEY
from lncontextservice.surface.mcp_server import build_conversation_server, direct_attribution
from lncontextservice.surface.refusal_manual import case_paragraph
from lncontextservice.surface.session_state import (
    ROLES_EPOCH, ROLES_RULE, SessionKey, SessionStateFile,
)

DESIGNER = ["designer"]
IMPLEMENTER = ["implementer"]
REVIEWER = ["reviewer"]
# What the slots hold: ids, so a role renamed while a session runs stays that session's role.
IMPLEMENTER_IDS = (ids.IMPLEMENTER_ID,)
REVIEWER_IDS = (ids.REVIEWER_ID,)


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


def _database(project: Path) -> str:
    return str(project / ".ln_context" / "store.sqlite3")


@pytest.fixture()
def stage(project: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(_database(project))
    try:
        built.write.declare_roles({"role_names": DESIGNER})
        yield built
    finally:
        built.close()


class Connection:
    """One MCP connection of a Claude Code session — the hook attributes each call before the server answers it."""

    def __init__(self, stage: SurfaceStage, project: Path, context_id: str, session_id: str = "sess-a") -> None:
        self._project = project
        self._session = session_id
        self._context = context_id
        self._server = build_conversation_server(
            stage.assembly, context_id, attribution=direct_attribution(stage.assembly, context_id),
        )
        self._calls = 0

    def call(self, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        self._calls += 1
        tool_use = f"{self._context}-{self._calls}"
        assert reminder_hook.main("claude", json.dumps({
            "hook_event_name": "PreToolUse", "cwd": str(self._project), "session_id": self._session,
            "tool_name": f"mcp__ln-context__{tool}", "tool_input": {}, "tool_use_id": tool_use,
        })) == 0
        answered = self._server.handle({
            "jsonrpc": "2.0", "id": self._calls, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments, "_meta": {TOOL_USE_META_KEY: tool_use}},
        })
        assert answered is not None
        return json.loads(answered["result"]["content"][0]["text"])

    def declare(self, names: list) -> Dict[str, Any]:
        return self.call("declare_roles", {"role_names": names})

    def draft(self, stage_tag: str, parent_no: int) -> Dict[str, Any]:
        return self.call("create_draft", {
            "summary_text": f"{stage_tag} 하나", "body_text": f"{stage_tag} 하나의 본문", "stage_name": stage_tag,
            "parent_no": parent_no,
        })


def _compact(project: Path, session_id: str = "sess-a", source: str = "compact") -> None:
    state = SessionStateFile.beside(_database(project))
    assert state is not None
    state.announce_epoch(SessionKey("claude", session_id), source)


def _policy(project: Path, boundary: str) -> None:
    (project / ".ln_context" / "role_policy.json").write_text(json.dumps({"boundary": boundary}), encoding="utf-8")


def _fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    return dict(answer["rejection"]["faults"][0])


def test_a_new_connection_of_the_same_session_holds_the_role(project: Path, stage: SurfaceStage) -> None:
    stage.number_of("세대", "generation", ROOT_NODE_NO)
    # The session began as Claude Code begins one: SessionStart(startup) stood before the first call.
    _compact(project, source="startup")
    first = Connection(stage, project, "ctx-a")
    assert first.declare(DESIGNER)["ok"]
    assert first.draft("idea", ROOT_NODE_NO)["ok"]
    again = Connection(stage, project, "ctx-b")
    drafted = again.draft("idea", ROOT_NODE_NO)
    assert drafted["ok"], drafted


def test_a_restarted_server_holds_the_role(project: Path, stage: SurfaceStage) -> None:
    stage.number_of("세대", "generation", ROOT_NODE_NO)
    _compact(project, source="startup")
    assert Connection(stage, project, "ctx-a").declare(DESIGNER)["ok"]
    stage.close()  # the first server ends: one assembly owns a store in a process
    restarted = SurfaceStage(_database(project))
    try:
        drafted = Connection(restarted, project, "ctx-c").draft("idea", ROOT_NODE_NO)
        assert drafted["ok"], drafted
    finally:
        restarted.close()


def test_compaction_leaves_the_role_undeclared_and_the_same_role_stands_again(project: Path, stage: SurfaceStage) -> None:
    stage.number_of("세대", "generation", ROOT_NODE_NO)
    connection = Connection(stage, project, "ctx-a")
    assert connection.declare(DESIGNER)["ok"]
    _compact(project)
    fault = _fault(connection.draft("idea", ROOT_NODE_NO))
    assert fault["manual_text"] == case_paragraph("role_unset") and fault["expected"] == DESIGNER
    again = connection.declare(DESIGNER)
    assert again["result"]["changed_flag"] is True, again
    assert connection.draft("idea", ROOT_NODE_NO)["ok"]


def test_under_refuse_compaction_lets_the_session_declare_again_only_its_role(project: Path, stage: SurfaceStage) -> None:
    stage.number_of("세대", "generation", ROOT_NODE_NO)
    _policy(project, "refuse")
    connection = Connection(stage, project, "ctx-a")
    assert connection.declare(IMPLEMENTER)["ok"]
    _compact(project)
    write = _fault(connection.draft("idea", ROOT_NODE_NO))
    assert write["manual_text"] == case_paragraph("role_unset")
    assert write["expected"] == DESIGNER and write["previous_role_names"] == IMPLEMENTER
    assert write["next_tool"] == "declare_roles"
    other = _fault(connection.declare(REVIEWER))
    assert other["reason_tag"] == REASON_ROLE_CHANGE_NEEDS_CLEAR
    assert other["previous_role_names"] == IMPLEMENTER
    same = connection.declare(IMPLEMENTER)
    assert same["ok"] and same["result"]["changed_flag"] is True, same


def test_under_warn_compaction_lets_the_session_take_another_role(project: Path, stage: SurfaceStage) -> None:
    connection = Connection(stage, project, "ctx-a")
    assert connection.declare(IMPLEMENTER)["ok"]
    _compact(project)
    other = connection.declare(REVIEWER)
    assert other["ok"] and other["result"]["role_names"] == REVIEWER, other


def test_a_new_session_key_declares_any_role_under_refuse(project: Path, stage: SurfaceStage) -> None:
    _policy(project, "refuse")
    assert Connection(stage, project, "ctx-a").declare(IMPLEMENTER)["ok"]
    cleared = Connection(stage, project, "ctx-d", session_id="sess-after-clear").declare(REVIEWER)
    assert cleared["ok"] and cleared["result"]["role_names"] == REVIEWER, cleared


def test_a_slot_without_the_context_token_is_undeclared_and_under_refuse_it_is_the_recorded_role(
    project: Path, stage: SurfaceStage,
) -> None:
    stage.number_of("세대", "generation", ROOT_NODE_NO)
    connection = Connection(stage, project, "ctx-a")
    assert connection.declare(IMPLEMENTER)["ok"]
    state = SessionStateFile.beside(_database(project))
    assert state is not None
    raw = json.loads(state.path.read_text(encoding="utf-8"))
    record = raw["sessions"]["claude:sess-a"]
    record[ROLES_RULE] = 2
    del record[ROLES_EPOCH]
    state.path.write_text(json.dumps(raw), encoding="utf-8")
    assert state.role_ids_for("claude:sess-a") == ()
    assert state.recorded_role_ids_for("claude:sess-a") == IMPLEMENTER_IDS
    assert _fault(connection.draft("idea", ROOT_NODE_NO))["manual_text"] == case_paragraph("role_unset")
    _policy(project, "refuse")
    assert _fault(connection.declare(REVIEWER))["previous_role_names"] == IMPLEMENTER


def test_a_carried_set_is_the_recorded_role_and_a_repeat_leaves_a_role_declared_since(project: Path) -> None:
    state = SessionStateFile.beside(_database(project))
    assert state is not None
    assert state.carry_roles("hermes:A", "hermes:B", "event-1") == ()  # nothing to carry
    state.set_role_ids_for("hermes:A", IMPLEMENTER_IDS)
    assert state.carry_roles("hermes:A", "hermes:B", "event-1") == IMPLEMENTER_IDS
    assert state.role_ids_for("hermes:B") == ()
    assert state.recorded_role_ids_for("hermes:B") == IMPLEMENTER_IDS
    state.set_role_ids_for("hermes:B", IMPLEMENTER_IDS)
    assert state.carry_roles("hermes:A", "hermes:B", "event-1") == ()
    assert state.role_ids_for("hermes:B") == IMPLEMENTER_IDS


class BoundConnection:
    """A connection whose calls no hook attributed — its PostToolUse bound it to the session, nothing else did."""

    def __init__(
        self, stage: SurfaceStage, project: Path, context_id: str, session_id: str = "sess-a", host: str = "claude",
    ) -> None:
        self._server = build_conversation_server(stage.assembly, context_id)
        self._calls = 0
        probe = self._server.handle({"jsonrpc": "2.0", "id": 0, "method": "tools/call",
                                     "params": {"name": "get_subtree", "arguments": {}}})
        assert probe is not None
        assert post_tool_dispatch.dispatch(host, json.dumps({
            "hook_event_name": "PostToolUse", "cwd": str(project), "session_id": session_id,
            "tool_name": "mcp__ln-context__get_subtree", "tool_input": {}, "tool_response": probe["result"],
            "tool_use_id": f"{context_id}-bind",
        })) == 0

    def call(self, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        self._calls += 1
        answered = self._server.handle({"jsonrpc": "2.0", "id": self._calls, "method": "tools/call",
                                        "params": {"name": tool, "arguments": arguments}})
        assert answered is not None
        return json.loads(answered["result"]["content"][0]["text"])


def test_a_new_connection_bound_without_attribution_holds_the_role_and_compaction_unsets_it(
    project: Path, stage: SurfaceStage,
) -> None:
    stage.number_of("세대", "generation", ROOT_NODE_NO)
    # 역할만 재는 초안은 뿌리 아래 idea 다 — concept 의 초안은 그 전용 문으로만 열린다.
    concept = {"summary_text": "결정", "body_text": "결정의 본문", "stage_name": "idea", "parent_no": ROOT_NODE_NO}
    _compact(project, source="startup")
    assert BoundConnection(stage, project, "ctx-a").call("declare_roles", {"role_names": DESIGNER})["ok"]
    again = BoundConnection(stage, project, "ctx-b")
    drafted = again.call("create_draft", concept)
    assert drafted["ok"], drafted
    _compact(project)
    assert _fault(again.call("create_draft", concept))["manual_text"] == case_paragraph("role_unset")


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("source", ["clear", "compact"])
def test_the_session_start_hook_forgets_the_role_on_clear_even_when_the_session_id_stays(
    project: Path, stage: SurfaceStage, host: str, source: str,
) -> None:
    """The host's own hook says /clear — nothing rests on its giving a new id."""
    state = SessionStateFile.beside(_database(project))
    assert state is not None
    session, agent, other = f"{host}:sess-a", f"{host}:sess-a/agent:ag-1", f"{host}:sess-ab"
    for caller in (session, agent, other):
        state.set_role_ids_for(caller, IMPLEMENTER_IDS)
    hook = session_start if host == "claude" else codex_session_start
    assert hook.run_hook(hook.HOOK_NAME, hook.handle, json.dumps({
        "hook_event_name": "SessionStart", "cwd": str(project), "session_id": "sess-a", "source": source,
    }), namespace=host) == 0
    kept = () if source == "clear" else IMPLEMENTER_IDS
    assert [state.recorded_role_ids_for(one) for one in (session, agent)] == [kept, kept]
    assert [state.role_ids_for(one) for one in (session, agent)] == [(), ()]
    assert state.role_ids_for(other) == IMPLEMENTER_IDS


def test_under_refuse_a_clear_with_the_same_id_takes_any_role(project: Path, stage: SurfaceStage) -> None:
    _policy(project, "refuse")
    connection = Connection(stage, project, "ctx-a")
    assert connection.declare(IMPLEMENTER)["ok"]
    assert _fault(connection.declare(REVIEWER))["reason_tag"] == REASON_ROLE_CHANGE_NEEDS_CLEAR
    _compact(project, source="clear")
    after = connection.declare(REVIEWER)
    assert after["ok"] and after["result"]["role_names"] == REVIEWER, after


def _codex_starts(project: Path, session_id: str, source: str) -> None:
    assert codex_session_start.run_hook(codex_session_start.HOOK_NAME, codex_session_start.handle, json.dumps({
        "hook_event_name": "SessionStart", "cwd": str(project), "session_id": session_id, "source": source,
    }), namespace="codex") == 0
