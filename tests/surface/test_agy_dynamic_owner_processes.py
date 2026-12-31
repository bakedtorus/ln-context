"""The Antigravity app's one MCP server, for real: one server process, real hooks and a real owner for each project.

The server stands in a directory that is no project, as the app starts it. Every folder of a conversation reaches it
only through the hook command, run as its own process with the host's JSON. What is checked:

1. conversations on projects A and B write and read each their own store through one server;
2. two conversations on one project have two contexts at one owner: both bind to their sessions, neither has the
   other's role, and a body shown to one is still sent whole to the other;
3. folders with different stores, and a project without a store, are refused with their own folders and nothing is
   written; once the store stands, the same server serves the conversation;
4. a conversation the hooks did not record is told so, and moves to the store of the server's own place once that
   stands; so does a conversation recorded with no folder open;
5. a conversation that waits for a message holds up no other project, and the tools are listed in the words of the
   store last used, or in the default ones when that store is busy past the time limit;
6. at the end of input the server releases every context, and no owner process is left.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Tuple
from uuid import uuid4

import pytest
from direct_owner_stage import Server, Stage, end_owners, owner_stage, owners_under

from lncontext.store.store_qualification import STORE_FILE_NAME
from lncontextservice.access.direct_owner_service import DOOR_STATUS
from lncontextservice.access.direct_owner_client import TOOL_LIST_TIMEOUT_SECONDS
from lncontextservice.access.local_owner_ipc import default_client_transport, endpoint_for
from lncontextservice.surface.session_state import SessionKey, SessionStateFile

pytestmark = pytest.mark.environment("posix", reason="the owner processes are found by their command lines")
RENAME_IDEA = """
import sys, time
from dataclasses import replace
from lncontext.body.body_assembly import attach_body_context
from lncontext.body.stage_definition_apply import lay_definition
context = attach_body_context(sys.argv[1])
latest = context.stage_definitions().latest()
stages = tuple(replace(one, name="sketchbook") if one.name == "idea" else one for one in latest.definition.stages)
context.begin_immediate()
lay_definition(context, replace(latest.definition, stages=stages), latest.revision_no, time.time(), "test")
context.commit()
context.close()
"""


class App:
    """The app's one server, and the hook command its conversations run."""

    def __init__(self, stage: Stage) -> None:
        self.stage = stage
        home, stand = stage.base / "home", stage.base / "stand"
        home.mkdir()
        stand.mkdir()
        stage.environment.update({"HOME": str(home), "USERPROFILE": str(home)})
        self.stand = stand
        self.server = Server(SimpleNamespace(base=stage.base, python=stage.python, project=stand,  # type: ignore[arg-type]
                                             environment=stage.environment), "antigravity-client")
        self.server.initialize()

    def project(self, name: str) -> Path:
        folder = self.stage.base / name
        folder.mkdir(exist_ok=True)
        return folder

    def stand_store(self, folder: Path) -> None:
        made = subprocess.run([self.stage.python, "-m", "lninstaller", "project"], cwd=folder,
                              env=self.stage.environment, capture_output=True, text=True, timeout=120,
                              encoding="utf-8")
        assert (folder / ".ln_context" / STORE_FILE_NAME).is_file(), made.stdout + made.stderr

    def hook(self, conversation: str, event: str, **fields: Any) -> Dict[str, Any]:
        done = subprocess.run([self.stage.python, "-m", "lncontextservice.hooks.antigravity"], cwd=self.stand,
                              input=json.dumps({"hookEventName": event, "conversationId": conversation, **fields}),
                              env=self.stage.environment, capture_output=True, text=True, timeout=60,
                              encoding="utf-8", check=False)
        assert done.returncode == 0, done.stderr
        answer: Dict[str, Any] = json.loads(done.stdout)
        return answer

    def contexts(self, folder: Path) -> int:
        endpoint = endpoint_for(folder / ".ln_context", self.stage.runtime)
        return int(default_client_transport(endpoint).call(DOOR_STATUS, {}, 10.0)["contexts"])


class Conversation:
    """One conversation of the app: each tool call goes with its hooks before and after, as the host runs them."""

    def __init__(self, app: App, *folders: Path, cwd: str = "") -> None:
        self.app, self.id = app, str(uuid4())
        self.place = {"cwd": cwd, "workspacePaths": [str(folder) for folder in folders]}

    def tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        call = {"name": f"mcp_ln-context_{name}", "args": arguments, "id": str(uuid4())}
        assert self.app.hook(self.id, "PreToolUse", toolCall=call, **self.place) == {"decision": "allow"}
        answered = self.app.server.rpc("tools/call", {"name": name, "arguments": arguments, "_meta": {
            "antigravity.google/conversation_id": self.id}})
        assert "result" in answered, answered
        said = answered["result"]["content"][0]["text"]
        self.app.hook(self.id, "PostToolUse", toolCall=call, result=said, **self.place)
        payload: Dict[str, Any] = json.loads(said)
        return payload

    def write(self, label: str) -> int:
        assert self.tool("declare_roles", {"role_names": ["designer"]})["ok"]
        drafted = self.draft(label)
        assert drafted["ok"], drafted
        committed = self.tool("commit_draft", drafted["result"]["commit_calls"]["commit_draft"]["arguments"])
        assert committed["ok"], committed
        return int(committed["result"]["node_no"])

    def draft(self, label: str) -> Dict[str, Any]:
        return self.tool("create_draft", {"summary_text": f"{label} 세대", "body_text": f"{label} 대화가 쓴 세대",
                                          "stage_name": "generation", "parent_no": 0})

    def summaries(self, numbers: List[int]) -> List[str]:
        answered = self.tool("get_nodes", {"node_nos": numbers})
        assert answered["ok"], answered
        return [entry["item"]["summary_text"] if entry["kind_tag"] == "current" else entry["kind_tag"]
                for entry in answered["result"]["entries"]]


@pytest.fixture
def app() -> Iterator[App]:
    with owner_stage() as stage:
        made = App(stage)
        try:
            yield made
        finally:
            if made.server.process.poll() is None:
                made.server.end()
            assert end_owners(stage.runtime) == [], "no owner process is left"


def test_one_server_serves_two_projects_each_from_its_own_store(app: App) -> None:
    first, second = app.stage.project, app.project("b")
    app.stand_store(second)
    in_a, in_b = Conversation(app, first), Conversation(app, app.project("notes"), second)
    written_a, written_b = in_a.write("가"), in_b.write("나")
    assert in_a.summaries([written_a]) == ["가 세대"] and in_b.summaries([written_b]) == ["나 세대"]
    later = in_a.write("다")
    assert later not in (written_a, written_b) and in_a.summaries([written_a, later]) == ["가 세대", "다 세대"]
    assert in_b.summaries([written_b, later]) == ["나 세대", "absent"], "what A wrote in between is not in B"
    assert (app.contexts(first), app.contexts(second)) == (1, 1)
    assert len(owners_under(app.stage.runtime)) == 2, "one owner for each project"
    assert app.server.end() == 0
    assert (app.contexts(first), app.contexts(second)) == (0, 0), "the end of input released the contexts"


def test_two_conversations_on_one_project_stay_apart(app: App) -> None:
    project = app.stage.project
    one, two = Conversation(app, project), Conversation(app, cwd=str(project))
    number = one.write("하나")
    refused = two.draft("둘")
    assert refused["ok"] is False and "role" in json.dumps(refused["rejection"]), "the first one's role is its own"
    contexts = {talk.id: talk.tool("get_nodes", {"node_nos": [number]})["client_context"] for talk in (one, two)}
    assert len(set(contexts.values())) == 2 and app.contexts(project) == 2
    state = SessionStateFile.beside(str(project / ".ln_context" / STORE_FILE_NAME))
    assert state is not None
    for conversation, context in contexts.items():
        assert state.bind(SessionKey("agy", conversation), context).kind == "idempotent", "the hook bound it, no conflict"
    query = {"query_text": "하나 세대\n하나 대화가 쓴 세대"}
    three, four = Conversation(app, project), Conversation(app, project)
    for talk in (three, four):
        talk.tool("get_nodes", {"node_nos": [number + 1000]})  # any first answer binds the context to its session
    first, again, other = (talk.tool("retrieve_nodes", query)["result"] for talk in (three, three, four))
    assert [hit["node_no"] for hit in first["similar_nodes"]] == [number]
    assert "similar_nodes" not in again and again["already_shown_nos"].startswith(str(number)), again
    assert other["similar_nodes"] == first["similar_nodes"], "what one was shown is not taken from the other"
    assert len(owners_under(app.stage.runtime)) == 1, "one owner serves them all"


def test_folders_with_different_stores_are_refused_and_nothing_is_written(app: App) -> None:
    first, second = app.stage.project, app.project("b")
    app.stand_store(second)
    fault = Conversation(app, first, second).tool("get_nodes", {"node_nos": [1]})["rejection"]["faults"][0]
    assert fault["absence_tag"] == "multiple_workspace_stores"
    assert str(first) in fault["detail"] and str(second) in fault["detail"] and "project_text" in fault["detail"]
    assert owners_under(app.stage.runtime) == [], "neither store was opened"
    chosen = Conversation(app, first, second, cwd=str(second))
    assert chosen.summaries([chosen.write("둘째")]) == ["둘째 세대"], "the working directory settles it"
    assert app.contexts(second) == 1 and len(owners_under(app.stage.runtime)) == 1


def test_a_project_without_a_store_is_refused_by_its_folder_and_served_once_it_has_one(app: App) -> None:
    folder = app.project("c")
    talk = Conversation(app, folder)
    fault = talk.tool("get_nodes", {"node_nos": [1]})["rejection"]["faults"][0]
    assert fault["absence_tag"] == "no_store_here_and_outside_git"
    assert str(folder) in fault["detail"] and str(app.stand) not in json.dumps(fault)
    done = subprocess.run(fault["remedy_command"], shell=True, cwd=app.stand, env=app.stage.environment,
                          capture_output=True, text=True, timeout=120, encoding="utf-8", check=False)
    assert (folder / ".ln_context" / STORE_FILE_NAME).is_file(), done.stdout + done.stderr
    assert talk.summaries([talk.write("처음")]) == ["처음 세대"], "the same server serves it without a restart"


def test_calls_that_name_no_conversation_still_move_to_the_store_of_the_server_s_own_place(app: App) -> None:
    refused = app.server.tool("get_nodes", {"node_nos": [1]})
    assert refused["rejection"]["faults"][0]["absence_tag"] == "no_store_here_and_outside_git"
    app.stand_store(app.stand)
    number = app.server.write_generation("여기")
    talk = Conversation(app, app.stage.project)
    assert talk.summaries([talk.write("저기")]) == ["저기 세대"]
    assert app.server.tool("get_nodes", {"node_nos": [number]})["result"]["entries"][0]["item"]["summary_text"] == "여기 세대"
    assert (app.contexts(app.stand), app.contexts(app.stage.project)) == (1, 1)


def test_a_conversation_the_hooks_did_not_record_is_told_so_and_moves_to_the_store_of_the_server_s_place(
        app: App) -> None:
    unrecorded = {"name": "get_nodes", "arguments": {"node_nos": [1]},
                  "_meta": {"antigravity.google/conversation_id": str(uuid4())}}
    answered = app.server.rpc("tools/call", unrecorded)["result"]
    fault = json.loads(answered["content"][0]["text"])["rejection"]["faults"][0]
    assert answered["isError"] is True and fault["absence_tag"] == "workspace_not_recorded"
    assert "python -m lninstaller" in fault["detail"] and "remedy_command" not in fault
    app.stand_store(app.stand)
    answered = app.server.rpc("tools/call", unrecorded)["result"]
    assert answered["isError"] is False and app.contexts(app.stand) == 1


def test_a_conversation_with_no_folder_open_is_told_to_open_one_and_moves_to_the_store_of_the_server_s_place(
        app: App) -> None:
    talk = Conversation(app)
    talk.place["rootConversationId"] = talk.id
    fault = talk.tool("get_nodes", {"node_nos": [1]})["rejection"]["faults"][0]
    assert fault["absence_tag"] == "no_workspace_folder" and "remedy_command" not in fault
    assert "Open the project's folder" in fault["detail"]
    answered = app.server.rpc("tools/call", _request(0, talk, "get_nodes", {"node_nos": [1]})["params"])["result"]
    assert answered["isError"] is True
    app.stand_store(app.stand)
    assert talk.tool("get_nodes", {"node_nos": [1]})["ok"] and app.contexts(app.stand) == 1


def test_a_conversation_that_waits_for_another_project_is_reached_by_it(app: App) -> None:
    second = app.project("b")
    app.stand_store(second)
    waits, works = Conversation(app, app.stage.project), Conversation(app, second)
    works.tool("get_nodes", {"node_nos": [1]})
    sent = waits.tool("send_project_message", {"project_text": "b", "body_text": "질문"})["result"]
    project = app.stage.project.name
    process = app.server.process
    assert process.stdin is not None and process.stdout is not None
    guard = threading.Timer(60, process.kill)  # a server that answers nothing does not hold the test
    guard.start()

    def send(message: Dict[str, Any]) -> None:
        process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()

    def answered() -> Tuple[int, Dict[str, Any]]:
        while True:
            line = process.stdout.readline()
            assert line, "the server ended"
            message = json.loads(line)
            if message.get("id") is not None:
                return message["id"], json.loads(message["result"]["content"][0]["text"])

    try:
        send(_request(900, waits, "wait_for_project_message", {
            "project_text": "b", "thread_id": sent["thread_id"], "seconds_max": 40}))
        send(_request(901, works, "get_nodes", {"node_nos": [1]}))
        assert answered()[0] == 901, "the call that came later does not wait for the one that waits"
        send(_request(902, works, "send_project_message", {
            "project_text": project, "thread_id": sent["thread_id"], "body_text": "대답"}))
        answers = dict([answered(), answered()])
    finally:
        guard.cancel()
    assert answers[902]["ok"] and answers[900]["ok"], answers
    assert answers[900]["result"]["arrived_flag"] is True, "the answer came through the same server while it waited"


def _request(identity: int, talk: Conversation, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": identity, "method": "tools/call", "params": {
        "name": name, "arguments": arguments, "_meta": {"antigravity.google/conversation_id": talk.id}}}


def _rename_idea(app: App, project: Path) -> None:
    subprocess.run([app.stage.python, "-c", RENAME_IDEA, str(project / ".ln_context" / STORE_FILE_NAME)], check=True,
                   env=app.stage.environment, timeout=60)


def _drafting(app: App) -> str:
    listed = app.server.rpc("tools/list", {})["result"]["tools"]
    return str(next(tool["description"] for tool in listed if tool["name"] == "create_draft"))


def test_the_tools_are_listed_in_the_stage_names_of_the_store_last_used(app: App) -> None:
    plain, renamed = app.stage.project, app.project("b")
    app.stand_store(renamed)
    _rename_idea(app, renamed)

    assert "sketchbook" not in _drafting(app), "no store is used yet"
    in_renamed, in_plain = Conversation(app, renamed), Conversation(app, plain)
    in_renamed.tool("get_nodes", {"node_nos": [1]})
    assert "sketchbook" in _drafting(app)
    in_plain.tool("get_nodes", {"node_nos": [1]})
    assert "sketchbook" not in _drafting(app)
    in_renamed.tool("get_nodes", {"node_nos": [1]})
    assert "sketchbook" in _drafting(app)


def test_a_store_held_by_another_conversation_s_wait_does_not_hold_the_tool_list(app: App) -> None:
    project = app.stage.project
    app.stand_store(app.project("b"))
    _rename_idea(app, project)
    waits, lists = Conversation(app, project), Conversation(app, project)
    sent = waits.tool("send_project_message", {"project_text": "b", "body_text": "질문"})["result"]
    lists.tool("get_nodes", {"node_nos": [1]})  # the store's last answer went to this one, so it lists the tools
    assert "sketchbook" in _drafting(app)
    process = app.server.process
    assert process.stdin is not None and process.stdout is not None
    guard = threading.Timer(60, process.kill)  # a server that answers nothing does not hold the test
    guard.start()
    try:
        process.stdin.write(json.dumps(_request(900, waits, "wait_for_project_message", {
            "project_text": "b", "thread_id": sent["thread_id"], "seconds_max": 12})) + "\n")
        process.stdin.flush()
        owner = default_client_transport(endpoint_for(project / ".ln_context", app.stage.runtime))
        until = time.monotonic() + 5
        while owner.call(DOOR_STATUS, {}, 10.0)["in_flight"] == 0:
            assert time.monotonic() < until, "the wait did not reach the owner"
            time.sleep(0.02)
        asked = time.monotonic()
        assert "sketchbook" not in _drafting(app), "the default list, while the store is held"
        took = time.monotonic() - asked
        assert TOOL_LIST_TIMEOUT_SECONDS - 0.5 < took < TOOL_LIST_TIMEOUT_SECONDS + 3, took
        assert owner.call(DOOR_STATUS, {}, 10.0)["in_flight"] >= 1, "the wait is still running"
        assert "tools/list is answered in the default words" in app.server.log.read_text(encoding="utf-8")
        said = []
        while not said or said[-1].get("id") != 900:
            line = process.stdout.readline()
            assert line, "the server ended"
            said.append(json.loads(line))
    finally:
        guard.cancel()
    assert said[-1]["result"]["isError"] is False
    assert "notifications/tools/list_changed" in [one.get("method") for one in said], "the host is told to read again"
    assert "sketchbook" in _drafting(app)
