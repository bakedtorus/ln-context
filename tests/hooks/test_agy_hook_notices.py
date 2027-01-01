"""Antigravity hears in its tool answers that its hooks do not work, end to end.

Each case writes the ``hooks.json`` our installer writes, or a damaged one, drives a real ``McpServer`` tool call and,
where the hook matters, runs the real ``PreInvocation`` entry.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from hook_stage import HookStage

from lncontext.interface_text import NOTICE_AGY_HOOK_DEGRADED
from lncontextservice.caller_names import AGY_NAMESPACE
from lncontextservice.hooks import agy_response_spool, antigravity
from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.installer import agy_wiring
from lncontextservice.surface import agy_hook_notices
from lncontextservice.surface.hook_wiring_check import HookWiringCheck
from lncontextservice.surface.mcp_server import McpServer, ToolSpec
from lncontextservice.surface.request_shape import RequestShape

INSTALL = "python -m lninstaller"
CONVERSATION = "11111111-1111-4111-8111-111111111111"
OTHER_CONVERSATION = "22222222-2222-4222-8222-222222222222"
BIG = "BODY_START " + "B" * 9_000 + " BODY_END"
LOG = agy_hook_notices.__name__

Caller = Callable[..., dict[str, Any]]


def _wired() -> dict[str, Any]:
    """The five events as the installer writes them, in a copy of their own."""
    document = json.loads(json.dumps({"ln-context": agy_wiring.hooks()}))
    assert isinstance(document, dict)
    return document


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    place = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: place)
    return place


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _hooks_file(home: Path) -> Path:
    return home / ".gemini" / "config" / "hooks.json"


def _wire(home: Path, document: object) -> None:
    path = _hooks_file(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document if isinstance(document, str) else json.dumps(document), encoding="utf-8")


def _unknown_wrapper() -> dict[str, Any]:
    document = _wired()
    for groups in document["ln-context"].values():
        for group in groups:
            for entry in group.get("hooks", [group]):
                entry["command"] = "/opt/site/run-hooks"
    return document


def _without(event: str) -> dict[str, Any]:
    document = _wired()
    del document["ln-context"][event]
    return document


def _payload(body: str) -> dict[str, Any]:
    return {"ok": True, "result": {
        "asked_count": 1, "node_nos": [1],
        "entries": [{"node_no": 1, "kind_tag": "current", "item": {
            "node_no": 1, "stage_tag": "concept", "summary_text": "S", "body_text": body, "body_state": "whole"}}]}}


def _message(body: str, session: str | None) -> dict[str, Any]:
    params: dict[str, Any] = {"name": "get_nodes", "arguments": {"body": body}}
    if session:
        params["_meta"] = {agy_response_spool.AGY_CONVERSATION_META_KEY: session}
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}


def _surface(answer: dict[str, Any] | None) -> dict[str, Any]:
    assert answer is not None
    surface = json.loads(answer["result"]["content"][0]["text"])
    assert isinstance(surface, dict)
    return surface


def _check(home: Path) -> HookWiringCheck:
    return HookWiringCheck(home / "project", home, None, INSTALL)


def _server(home: Path) -> Caller:
    """A direct server whose ``get_nodes`` answers the asked body."""
    bodies: list[str] = []
    spec = ToolSpec(name="get_nodes", description="d", shape=RequestShape("get_nodes", ()),
                    call=lambda _arguments: _payload(bodies[-1]), access_tag="read")
    server = McpServer((spec,), context_id="ctx", hook_check=_check(home))

    def call(body: str = "small", session: str | None = CONVERSATION) -> dict[str, Any]:
        bodies.append(body)
        message = _message(body, session)
        message["params"]["arguments"] = {}
        return _surface(server.handle(message))

    return call


def _pre_invocation(stage: HookStage, capsys: pytest.CaptureFixture[str], session: str = CONVERSATION) -> list[str]:
    """Run the real hook entry and give the texts it injects."""
    capsys.readouterr()
    raw = json.dumps({"hookEventName": "PreInvocation", "conversationId": session, "cwd": str(stage.root),
                      "invocationNum": 1, "initialNumSteps": 1})
    assert run_hook("antigravity", antigravity.handle, raw=raw, namespace=AGY_NAMESPACE, parse_payload=antigravity.parse,
                    without_store=antigravity.without_store, use_process_cwd=False) == 0
    steps = json.loads(capsys.readouterr().out).get("injectSteps", [])
    return [step["systemMessage"]["systemMessage"] for step in steps]


def _reasons(surface: dict[str, Any]) -> list[str]:
    return [one["reason_tag"] for one in surface.get("notices", ()) if one["kind_tag"] == NOTICE_AGY_HOOK_DEGRADED]


def _records(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [one.getMessage() for one in caplog.records if one.name == LOG and one.levelno == level]


def test_a_whole_wiring_spools_and_says_nothing(
    stage: HookStage, home: Path, capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _wire(home, _wired())
    assert _pre_invocation(stage, capsys) == []
    call = _server(home)
    assert "notices" not in call()
    large = call(BIG)
    assert large["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG and "notices" not in large
    [injected] = _pre_invocation(stage, capsys)
    assert BIG in injected
    assert _records(caplog, logging.WARNING) == _records(caplog, logging.ERROR) == []


# ------------------------------------------------------------------ the wiring does not work


@pytest.mark.parametrize(("document", "reason", "named"), [
    ({}, "pre_invocation_not_wired", "PreInvocation"),
    (_without("PreInvocation"), "pre_invocation_not_wired", "PreInvocation"),
    (_unknown_wrapper(), "pre_invocation_not_wired", "PreInvocation"),
    ("{ not json", "hooks_unreadable", "JSONDecodeError"),
    (_wired(), "pre_invocation_not_observed", "runs on this machine"),
], ids=["absent", "no-pre-invocation", "unknown-wrapper", "unreadable", "never-ran"])
def test_every_answer_says_first_that_the_hooks_do_not_work_until_they_do(
    stage: HookStage, home: Path, capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture, document: object, reason: str, named: str,
) -> None:
    _wire(home, document)
    call = _server(home)
    for body in ("small", BIG, BIG, BIG):
        surface = call(body)
        assert list(surface)[:2] == ["ok", "notices"], "the notices stand ahead of the result"
        first = surface["notices"][0]
        assert (first["kind_tag"], first["reason_tag"], first["severity_tag"]) == (
            NOTICE_AGY_HOOK_DEGRADED, reason, "error")
        for part in ("Tell the user this now", str(_hooks_file(home)), named, INSTALL):
            assert part in first["notice_text"]
        assert surface["client_context"] == "ctx" and surface["result"]["node_nos"] == [1]
        assert surface["result"]["entries"][0]["item"]["body_text"] == body, "whole: nobody would read the spool"
    assert len(json.dumps(first)) < 1_000 + len(str(_hooks_file(home)))
    [logged] = _records(caplog, logging.ERROR)
    assert CONVERSATION in logged and reason in logged
    assert not list(agy_response_spool.default_spool_root(home).rglob("*.json"))
    _wire(home, _wired())
    assert _pre_invocation(stage, capsys) == []
    assert "notices" not in call(), "repaired: the notice stops"
    assert call(BIG)["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG


@pytest.mark.parametrize("document", [{}, _without("PreInvocation")], ids=["no-entry", "no-pre-invocation"])
def test_taking_the_hook_out_stops_the_spool_at_once_though_its_marker_is_fresh(
    stage: HookStage, home: Path, capsys: pytest.CaptureFixture[str],
    document: object,
) -> None:
    _wire(home, _wired())
    assert _pre_invocation(stage, capsys) == []
    call = _server(home)
    assert call(BIG)["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG
    assert len(_pre_invocation(stage, capsys)) == 1
    _wire(home, document)
    assert agy_response_spool.pre_invocation_observed(CONVERSATION)
    for _ in range(2):
        surface = call(BIG)
        assert surface["result"]["entries"][0]["item"]["body_text"] == BIG and "delivered_via" not in surface
        assert _reasons(surface) == ["pre_invocation_not_wired"]
    assert not list(agy_response_spool.default_spool_root(home).rglob("*.json"))


def test_a_partly_missing_wiring_still_spools_and_the_short_form_carries_the_notice(
    stage: HookStage, home: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    _wire(home, _without("Stop"))
    assert _pre_invocation(stage, capsys) == []
    call = _server(home)
    for _ in range(3):
        surface = call()
        assert _reasons(surface) == ["hooks_partially_missing"] and "Stop" in surface["notices"][0]["notice_text"]
    surface = call(BIG)
    assert surface["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG
    assert _reasons(surface) == ["hooks_partially_missing"]
    assert BIG in _pre_invocation(stage, capsys)[0]


@pytest.mark.parametrize("document", [_unknown_wrapper(), "{ not json"], ids=["unknown-wrapper", "unreadable"])
def test_an_observed_hook_behind_an_unconfirmed_wiring_keeps_the_spool_and_is_told_once_a_connection(
    stage: HookStage, home: Path, capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture, document: object,
) -> None:
    _wire(home, document)
    call = _server(home)
    assert len(_reasons(call())) == 1, "not observed yet"
    assert _pre_invocation(stage, capsys) == []
    told = call(BIG)
    assert told["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG
    assert _reasons(told) == ["unrecognized_hook_wrapper"] and told["notices"][0]["severity_tag"] == "warning"
    assert "notices" not in call() and "notices" not in call(BIG)
    injected = _pre_invocation(stage, capsys)
    assert len(injected) == 2 and all(BIG in one for one in injected)
    assert len(_records(caplog, logging.WARNING)) == 1
    assert _reasons(_server(home)()) == ["unrecognized_hook_wrapper"], "another connection is told too"


# ------------------------------------------------------------------ the spool cannot take the answer


@pytest.mark.environment("posix", "not_root", reason="a directory its owner may not write")
def test_a_read_only_spool_is_told_on_the_answer_and_once_more_on_the_next_inline_one(
    stage: HookStage, home: Path, capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _wire(home, _wired())
    for session in (CONVERSATION, OTHER_CONVERSATION):
        assert _pre_invocation(stage, capsys, session) == []
    call = _server(home)
    spool = agy_response_spool.session_spool_dir(CONVERSATION)
    assert spool is not None
    spool.chmod(0o500)
    try:
        failed = call(BIG)
        assert failed["result"]["entries"][0]["item"]["body_text"] == BIG, "whole, as before"
        [notice] = failed["notices"]
        assert (notice["reason_tag"], notice["severity_tag"]) == ("spool_write_failed", "warning")
        for part in ("get_nodes", "PermissionError", str(spool.parent), "Tell the user"):
            assert part in notice["notice_text"]
        assert "notices" not in call(session=OTHER_CONVERSATION), "another conversation lost nothing"
        assert call()["notices"] == [notice], "the next inline answer carries it"
        assert "notices" not in call(), "once"
        assert not list(spool.glob("*.json"))
        warned = [one.getMessage() for one in caplog.records
                  if one.name == agy_response_spool.__name__ and one.levelno == logging.WARNING]
        assert len(warned) == 1 and CONVERSATION in warned[0] and "get_nodes" in warned[0]
        assert _reasons(call(BIG)) == ["spool_write_failed"]
    finally:
        spool.chmod(0o700)
    recovered = call(BIG)
    assert recovered["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG
    assert recovered["notices"] == [notice], "the short form is read inline, so it tells of the answer before it"
    assert "notices" not in call(BIG) and "notices" not in call(), "told once"
    assert BIG in _pre_invocation(stage, capsys)[0]


def test_an_answer_whose_short_form_is_too_large_is_told_and_waits_past_another_large_answer(
    stage: HookStage, home: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    _wire(home, _wired())
    assert _pre_invocation(stage, capsys) == []
    notices = agy_hook_notices.AgyHookNotices(_check(home))

    def answer(surface: dict[str, Any], tool: str = "get_nodes") -> dict[str, Any]:
        message = _message("", CONVERSATION)
        message["params"]["name"] = tool
        text = json.dumps(surface)
        return _surface(notices.delivered(
            message, {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}]}}, CONVERSATION))

    wide = _payload(BIG)
    wide["result"]["node_nos"] = list(range(10_000, 13_000))
    told = answer(wide)
    assert _reasons(told) == ["slim_envelope_oversized"] and told["result"] == wide["result"]
    unbridged = {"ok": True, "result": {"text": BIG}}
    assert answer(unbridged, tool="get_subtree") == unbridged, "not read inline, so the notice waits"
    brimful = {"ok": True, "result": {"text": "B" * 6_900}}
    assert answer(brimful, tool="get_subtree") == brimful, "the notice would push it into a file, so the notice waits"
    assert _reasons(answer({"ok": False, "rejection": {"tool": "x"}})) == ["slim_envelope_oversized"]
    assert _reasons(answer(_payload("small"))) == []


@pytest.mark.parametrize("next_body", ["small", BIG], ids=["inline", "spooled"])
def test_a_wrapper_notice_on_an_answer_left_in_a_file_is_told_again_on_the_next_one_read_inline(
    stage: HookStage, home: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture, next_body: str,
) -> None:
    _wire(home, _unknown_wrapper())
    assert _pre_invocation(stage, capsys) == []
    notices = agy_hook_notices.AgyHookNotices(_check(home))

    def answer(surface: dict[str, Any], tool: str) -> tuple[dict[str, Any], int]:
        message = _message("", CONVERSATION)
        message["params"]["name"] = tool
        left = notices.delivered(
            message, {"jsonrpc": "2.0", "id": 1,
                      "result": {"content": [{"type": "text", "text": json.dumps(surface)}]}}, CONVERSATION)
        return _surface(left), len(left["result"]["content"][0]["text"].encode("utf-8"))

    limit = agy_response_spool.SPOOL_THRESHOLD_BYTES
    tree = {"ok": True, "result": {"text": "T" * 20_000}}
    for _ in range(2):
        surface, size = answer(tree, "get_subtree")
        assert _reasons(surface) == ["unrecognized_hook_wrapper"] and size > limit
    brimful = {"ok": True, "result": {"text": "B" * 6_900}}
    assert answer(brimful, "get_subtree")[0] == brimful, "a notice does not push an inline answer into a file"
    surface, size = answer(_payload(next_body), "get_nodes")
    assert _reasons(surface) == ["unrecognized_hook_wrapper"] and size <= limit
    assert ("delivered_via" in surface) == (next_body == BIG)
    assert _reasons(answer(_payload("small"), "get_nodes")[0]) == [], "told"
    assert len(_records(caplog, logging.WARNING)) == 1


def test_the_conversations_a_connection_remembers_are_bounded(home: Path) -> None:
    notices = agy_hook_notices.AgyHookNotices(_check(home))
    blank = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "{}"}]}}
    for number in range(agy_hook_notices.REMEMBERED_SESSIONS_MAX + 5):
        notices.delivered(_message("", None), blank, f"conversation-{number}")
    assert len(notices._standing) == agy_hook_notices.REMEMBERED_SESSIONS_MAX


def test_a_conversation_without_a_folder_is_observed_and_receives_its_spooled_answer(
    home: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    """The hook finds no store, while the server it talks to stands on one."""
    _wire(home, _wired())

    def invoke() -> dict[str, Any]:
        capsys.readouterr()
        raw = json.dumps({"hookEventName": "PreInvocation", "conversationId": CONVERSATION, "workspacePaths": [],
                          "invocationNum": 1, "initialNumSteps": 1})
        assert run_hook("antigravity", antigravity.handle, raw=raw, namespace=AGY_NAMESPACE,
                        parse_payload=antigravity.parse, without_store=antigravity.without_store,
                        use_process_cwd=False, resolve_site=lambda _payload, _journal: None) == 0
        answer = json.loads(capsys.readouterr().out)
        assert isinstance(answer, dict)
        return answer

    assert invoke() == {}
    call = _server(home)
    assert "notices" not in call()
    large = call(BIG)
    assert large["delivered_via"] == agy_response_spool.DELIVERED_VIA_TAG and "notices" not in large
    [step] = invoke()["injectSteps"]
    assert BIG in step["systemMessage"]["systemMessage"]
    assert invoke() == {}, "handed over once"


# ------------------------------------------------------------------ everyone else


def test_another_caller_is_not_told(home: Path) -> None:
    surface = _server(home)(BIG, session=None)
    assert "notices" not in surface and "delivered_via" not in surface


def test_a_notice_stands_ahead_of_the_answers_own_and_a_text_that_is_no_document_stays() -> None:
    notice = agy_hook_notices.degraded_notice("slim_envelope_oversized", "warning", tool_name="get_nodes")
    own = {"kind_tag": "query_capped"}
    answer = {"result": {"content": [{"type": "text", "text": json.dumps({"result": {}, "ok": True, "notices": [own]})}]}}
    assert _surface(agy_hook_notices.with_leading_notice(answer, notice))["notices"] == [notice.as_dict(), own]
    plain = {"result": {"content": [{"type": "text", "text": "not a document"}]}}
    assert agy_hook_notices.with_leading_notice(plain, notice) == plain
