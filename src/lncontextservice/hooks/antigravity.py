"""Antigravity hook payloads and responses — the app, the CLI and the IDE.

A conversation can have several folders. :func:`_resolve_agy_site` writes the folders of the payload down for the MCP
server, which is told only the conversation id, and stands the hook on the store the two choose alike
(:mod:`~lncontextservice.hooks.agy_workspace_binding`).

At a ``PreInvocation`` that finds the host's compaction (a new ``CHECKPOINT``), the reminder state starts over and the
store's supply (manual and coordinates) goes in as ``injectSteps``. The MCP answers spooled for the session always go
in, and a turn's first model call also gets the prompt recall.
"""

import json
import logging
from pathlib import Path
from typing import Any, Optional

from lncontextservice.access.runtime_home import runtime_home_from_environment
from lncontextservice.hooks import reminder_hook, session_start
from lncontextservice.hooks.agy_response_spool import consume_spooled_steps
from lncontextservice.hooks.agy_workspace_binding import (
    CHOICE_AMBIGUOUS,
    read_agy_workspace,
    record_agy_workspace,
    resolve_workspace_store,
)
from lncontextservice.hooks.antigravity_compaction import (
    check_and_advance_compaction,
    record_session_start,
)
from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite, profile_home_policy
from lncontextservice.hooks.post_tool_budget import StageClock
from lncontextservice.hooks.post_tool_dispatch import run_stages
from lncontextservice.hooks.prompt_recall import recall_for_prompt
from lncontextservice.plugin_skill import references_directory, warm_up_manual
from lninstallbase.host_places import SERVER_KEY
from lncontextservice.caller_names import AGY_NAMESPACE
from lncontextservice.surface.session_state import SessionKey

logger = logging.getLogger(__name__)

# agy runs hook commands in their configuration directory. Only the payload knows the workspace.
RUNS_WITHOUT_STORE = True
FILE_TOOLS = {"read_file": "Read", "write_file": "Write", "edit_file": "Edit"}
EVENTS = ("SessionStart", "PreToolUse", "PostToolUse", "PreInvocation", "Stop")


def parse(raw: str) -> HookPayload:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("expected an Antigravity hook object")
    call = data.get("toolCall")
    call = call if isinstance(call, dict) else {}
    args = call.get("args")
    args = args if isinstance(args, dict) else {}
    name = call.get("name")
    tool, inputs = "", {}
    if name == "call_mcp_tool" and args.get("ServerName") == SERVER_KEY:
        operation = args.get("ToolName")
        if isinstance(operation, str):
            tool = f"mcp__ln-context__{operation}"
            inputs = args.get("Arguments", {})
    elif isinstance(name, str):
        for prefix in (f"mcp_{SERVER_KEY}_", f"mcp_{SERVER_KEY.replace('-', '_')}_"):
            if name.startswith(prefix):
                tool, inputs = f"mcp__ln-context__{name[len(prefix):]}", args
                break
        if name in FILE_TOOLS:
            tool, inputs = FILE_TOOLS[name], {"file_path": args.get("Path")}
        elif name == "run_command":
            tool, inputs = "Bash", {"command": args.get("CommandLine")}
            if "Cwd" in args:
                inputs["cwd"] = args["Cwd"]
    event = data.get("hookEventName")
    if event == "PostToolUse" and data.get("error"):
        event = "PostToolUseFailure"
    return HookPayload({
        "hook_event_name": event,
        "cwd": data.get("cwd"),
        "session_id": data.get("conversationId"),
        "workspace_paths": data.get("workspacePaths"),
        "root_session_id": data.get("rootConversationId"),
        "tool_use_id": call.get("id"),
        "tool_name": tool,
        "tool_input": inputs,
        "tool_response": data.get("result"),
        "source": session_start.SOURCE_STARTUP,
        "stop_hook_active": data.get("continuationActive"),
        "transcript_path": data.get("transcriptPath"),
        "artifact_directory_path": data.get("artifactDirectoryPath"),
        "invocation_num": data.get("invocationNum"),
        "last_user_input": data.get("lastUserInput"),
        "initial_num_steps": data.get("initialNumSteps"),
    })


def _runtime_root() -> Path:
    # server_environment 는 무거워 부를 때만 문다.
    from lncontextservice.surface.server_environment import process_environment

    return runtime_home_from_environment(process_environment()).root()


def _workspace_of(payload: HookPayload, journal: HookJournal) -> tuple[str, tuple[str, ...]]:
    """The folders of the payload's conversation, written down for the MCP server on the way.

    A conversation that names no folder takes those of its root conversation, as the server does. A record that cannot
    be written costs the server its route, not the hook its own: the payload's folders still stand.
    """
    cwd, paths, session = payload.cwd(), payload.workspace_paths(), payload.session()
    if not session or not (cwd or paths or payload.root_session()):
        return cwd, paths
    try:
        root = _runtime_root()
        record_agy_workspace(session, cwd, paths, payload.root_session(), runtime_root=root)
        if not cwd and not paths:
            binding = read_agy_workspace(session, runtime_root=root)
            if binding is not None:
                return binding.cwd, binding.workspace_paths
    except Exception as failure:  # noqa: BLE001 — the record serves the server; the hook goes on
        journal.failure("the workspace folders of this conversation could not be recorded", failure)
    return cwd, paths


def _resolve_agy_site(payload: HookPayload, journal: HookJournal) -> Optional[HookSite]:
    """The store this hook stands on, or ``None`` when there is none or it is not clear which."""
    choice = resolve_workspace_store(*_workspace_of(payload, journal))
    if choice.found() and choice.database_path is not None:
        if not Path(choice.database_path).is_file():
            return None
        return HookSite(choice.database_path, SessionKey(AGY_NAMESPACE, payload.session()),
                        global_reminder_policy=profile_home_policy())
    resolution = choice.resolution
    if resolution is not None and (choice.kind == CHOICE_AMBIGUOUS or resolution.repair_first()):
        logger.warning("antigravity hook stands on no store: %s", resolution.statement())
        journal.note(f"no store for this conversation ({resolution.absence_reason}): {resolution.statement()}")
    return None


def without_store(payload: HookPayload, journal: HookJournal) -> bool:
    """A hook that stands on no store still hands over the spooled MCP answers: a server started in a project serves a
    conversation that opened no folder, and the spool belongs to the conversation, not to a store."""
    event = payload.event()
    answer: dict[str, Any] = {"decision": "allow"} if event in ("PreToolUse", "Stop") else {}
    if event == "PreInvocation":
        steps = [_inject_step(chunk) for chunk in consume_spooled_steps(payload.session(), journal)]
        if steps:
            answer["injectSteps"] = steps
    print(json.dumps(answer, ensure_ascii=False))
    return True


def _inject_step(text: str) -> dict[str, Any]:
    return {"systemMessage": {"systemMessage": text}}


def _manual_and_coordinates(
    site: HookSite, payload: HookPayload, journal: HookJournal
) -> str:
    """Compose ``warm_up_manual()``, the directory of its topic files (agy reads no onboarding block that
    would name it) and the ``SessionSupplyNotice`` coordinates."""
    manual = warm_up_manual()
    try:
        manual += f"\n\nReferences directory: {references_directory()}"
    except Exception as failure:  # noqa: BLE001 — a missing directory must not block manual injection
        journal.failure("agy references directory unavailable; warm_up_manual is supplied without it", failure)
    coordinates = ""
    try:
        coordinates = session_start.supply_text(site, payload, journal)
    except Exception as failure:  # noqa: BLE001 — coordinate failure must not block manual injection
        journal.failure("agy coordinate supply failed; warm_up_manual is still supplied", failure)
    return manual + (f"\n\n{coordinates}" if coordinates else "")


def handle(site: HookSite, payload: HookPayload, journal: HookJournal) -> bool:
    event = payload.event()
    answer: dict[str, Any] = {}
    if event == "SessionStart":
        reminder_hook.start_session(AGY_NAMESPACE, site, payload)
        supply = _manual_and_coordinates(site, payload, journal)
        record_session_start(payload, journal)
        if supply:
            answer["injectSteps"] = [_inject_step(supply)]
    elif event == "PostToolUse":
        run_stages(AGY_NAMESPACE, site, payload, journal, StageClock())
    elif event == "PreInvocation":
        answer = _pre_invocation(site, payload, journal)
    elif event in ("PreToolUse", "Stop", "PostToolUseFailure"):
        output = reminder_hook.handle(AGY_NAMESPACE, site, payload) or {}
        specific = output.get("hookSpecificOutput")
        detail = specific if isinstance(specific, dict) else {}
        if event == "PreToolUse":
            answer["decision"] = "allow"
            if detail.get("permissionDecision") == "deny":
                answer = {"decision": "deny", "reason": detail["permissionDecisionReason"]}
        elif event == "Stop":
            notice = detail.get("additionalContext")
            answer = {"decision": "allow"}
            if notice and not payload.boolean("stop_hook_active"):
                answer = {"decision": "continue", "reason": notice}
    print(json.dumps(answer, ensure_ascii=False))
    return True


def _pre_invocation(site: HookSite, payload: HookPayload, journal: HookJournal) -> dict[str, Any]:
    """The steps one model call gets: the compaction supply, the spooled MCP answers, and at a turn's first call the
    prompt recall."""
    steps: list[dict[str, Any]] = []
    compaction = check_and_advance_compaction(payload, journal)
    answers = consume_spooled_steps(payload.session(), journal)
    if compaction.compacted:
        reminder_hook.start_session(AGY_NAMESPACE, site, payload)
        supply = _manual_and_coordinates(site, payload.with_source(session_start.SOURCE_COMPACT), journal)
        journal.note(f"PreInvocation compaction — step={compaction.checkpoint_step} "
                     f"cold_start={compaction.cold_start} supplied={len(supply)}")
        if supply:
            steps.append(_inject_step(supply))
    if answers:
        journal.note(f"PreInvocation consumed {len(answers)} spooled MCP response step(s)")
        steps.extend(_inject_step(chunk) for chunk in answers)
    if payload.integer("invocation_num") == 0:
        # the first model call of a turn — the person's message is recalled once, never again in the turn.
        recalled = recall_for_prompt(site, payload, payload.text("last_user_input"), journal)
        if recalled:
            steps.append(_inject_step(recalled))
    return {"injectSteps": steps} if steps else {}


def main() -> int:
    return run_hook("antigravity", handle, namespace=AGY_NAMESPACE, parse_payload=parse,
                    without_store=without_store, use_process_cwd=False,
                    resolve_site=_resolve_agy_site)


if __name__ == "__main__":
    raise SystemExit(main())
