"""프로젝트 사이 메시지의 문 둘 — 실 조립 둘 사이의 왕복."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

import pytest

from lncontext.body.project_message import MessageRow, thread_states, unanswered
from lncontextservice.access.project_registry import ProjectRegistry, RegistryEntry
from lncontextservice.installer.project_registry_step import project_registry_step
from lncontextservice.installer.store_label_step import store_label_step
from lncontextservice.surface.other_project_reads import PROJECT_COORDINATE
from lncontextservice.surface.project_message_doors import SIDE_OTHER_PROJECT, SIDE_THIS_PROJECT
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontext.store.store_qualification import STORE_FILE_NAME
from lncontextservice.surface.session_state import SessionKey, SessionStateFile
from lncontextservice.surface.tool_catalog import ToolSpec, build_conversation_catalog
from surface_stage import SurfaceStage


def _store(root: Path) -> str:
    (root / STORE_DIRECTORY_NAME).mkdir(parents=True)
    return str(root / STORE_DIRECTORY_NAME / STORE_FILE_NAME)


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Tuple[SurfaceStage, SurfaceStage]]:
    """등록부에 오른 조립 둘 — alpha 와 beta."""
    home = tmp_path / "runtime"
    monkeypatch.setenv("LN_CONTEXT_RUNTIME_HOME", str(home))
    alpha = SurfaceStage(_store(tmp_path / "alpha"))
    beta = SurfaceStage(_store(tmp_path / "beta"))
    try:
        for name in ("alpha", "beta"):
            store_label_step(tmp_path / name)
            project_registry_step(tmp_path / name, home)
        yield alpha, beta
    finally:
        alpha.close()
        beta.close()


SESSION_ID = "turns"
SESSION = f"claude:{SESSION_ID}"


def _tools(stage: SurfaceStage) -> Dict[str, ToolSpec]:
    """세션에 결속된 연결 문맥 하나의 문."""
    return bound_tools(stage, SESSION_ID)


def bound_tools(stage: SurfaceStage, session_id: str) -> Dict[str, ToolSpec]:
    context = f"context-{session_id}"
    database = stage.assembly.database_path()
    assert database is not None
    state = SessionStateFile.beside(database)
    assert state is not None
    assert state.bind(SessionKey("claude", session_id), context).kind in {"bound", "idempotent"}
    surfaces = stage.assembly.conversation(stage.assembly.session_ledger(context),
                                           stage.assembly.session_writes(context))
    return {tool.name: tool for tool in build_conversation_catalog(stage.assembly, surfaces)}


def _send(stage: SurfaceStage, project: str, body: str, thread: str = "") -> Dict[str, Any]:
    arguments: Dict[str, Any] = {"project_text": project, "body_text": body}
    if thread:
        arguments["thread_id"] = thread
    answer = _tools(stage)["send_project_message"].call(arguments)
    assert answer["ok"], answer
    return dict(answer["result"])


def _get(stage: SurfaceStage, project: str, thread: str = "") -> Dict[str, Any]:
    arguments: Dict[str, Any] = {"project_text": project}
    if thread:
        arguments["thread_id"] = thread
    answer = _tools(stage)["get_project_messages"].call(arguments)
    assert answer["ok"], answer
    return dict(answer["result"])


def test_a_message_goes_there_and_an_answer_comes_back(two: Tuple[SurfaceStage, SurfaceStage]) -> None:
    alpha, beta = two

    sent = _send(alpha, "beta", "TSA 를 따로 세울 수 있나요?")
    received = _get(beta, "alpha", sent["thread_id"])
    answer = _send(beta, "alpha", "네, 따로 세웁니다.", sent["thread_id"])
    seen = _get(alpha, "beta", sent["thread_id"])

    assert sent[PROJECT_COORDINATE]["name"] == "beta" and sent["seq"] == 1 and "reply_to_seq" not in sent
    (thread,) = received["threads"]
    assert [(one["side_tag"], one["body_text"]) for one in thread["messages"]] == [
        (SIDE_OTHER_PROJECT, "TSA 를 따로 세울 수 있나요?")]
    assert received["unanswered_thread_ids"] == [sent["thread_id"]]
    assert answer["seq"] == 1 and answer["reply_to_seq"] == 1
    (both,) = seen["threads"]
    assert [one["side_tag"] for one in both["messages"]] == [SIDE_THIS_PROJECT, SIDE_OTHER_PROJECT]
    assert seen["unanswered_thread_ids"] == [sent["thread_id"]]


def test_reply_to_seq_is_the_other_sides_last_turn(two: Tuple[SurfaceStage, SurfaceStage]) -> None:
    alpha, beta = two
    first = _send(alpha, "beta", "하나")
    again = _send(alpha, "beta", "둘", first["thread_id"])
    _send(beta, "alpha", "받았어요", first["thread_id"])
    _send(beta, "alpha", "하나 더", first["thread_id"])

    third = _send(alpha, "beta", "셋", first["thread_id"])

    assert (first["seq"], again["seq"], third["seq"]) == (1, 2, 3)
    assert "reply_to_seq" not in again and third["reply_to_seq"] == 2
    assert _get(beta, "alpha")["unanswered_thread_ids"] == [first["thread_id"]]
    assert _get(alpha, "beta")["unanswered_thread_ids"] == []


def test_reading_and_sending_leave_the_other_store_file_unchanged(
    two: Tuple[SurfaceStage, SurfaceStage], tmp_path: Path
) -> None:
    alpha, beta = two
    thread = _send(beta, "alpha", "먼저 보냅니다")["thread_id"]
    database = tmp_path / "beta" / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    beta.close()
    before = hashlib.sha256(database.read_bytes()).hexdigest()

    _get(alpha, "beta", thread)
    _send(alpha, "beta", "답장입니다", thread)
    _get(alpha, "beta")

    assert hashlib.sha256(database.read_bytes()).hexdigest() == before


def test_an_unknown_thread_and_an_unresolved_project_are_refused(two: Tuple[SurfaceStage, SurfaceStage]) -> None:
    alpha, _ = two
    tools = _tools(alpha)

    unknown = tools["get_project_messages"].call({"project_text": "beta", "thread_id": "0" * 32})
    sent_unknown = tools["send_project_message"].call(
        {"project_text": "beta", "body_text": "x", "thread_id": "0" * 32})
    nowhere = tools["send_project_message"].call({"project_text": "nowhere", "body_text": "x"})
    own = tools["send_project_message"].call({"project_text": "alpha", "body_text": "x"})

    for refused, argument, reason in (
        (unknown, "thread_id", "thread_unknown"),
        (sent_unknown, "thread_id", "thread_unknown"),
        (nowhere, "project_text", "project_unregistered"),
        (own, "project_text", "project_is_self"),
    ):
        (fault,) = refused["rejection"]["faults"]
        assert (fault["code"], fault["argument_name"], fault["reason_tag"]) == ("FIX_ARGUMENT", argument, reason)
    assert _get(alpha, "beta")["threads"] == []


def test_a_thread_going_to_another_project_is_not_continued_toward_this_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "runtime"
    monkeypatch.setenv("LN_CONTEXT_RUNTIME_HOME", str(home))
    stages = {name: SurfaceStage(_store(tmp_path / name)) for name in ("alpha", "beta", "gamma")}
    try:
        for name in stages:
            store_label_step(tmp_path / name)
            project_registry_step(tmp_path / name, home)
        to_beta = _send(stages["alpha"], "beta", "beta 에게")["thread_id"]
        _send(stages["beta"], "alpha", "답", to_beta)

        crossed = _tools(stages["gamma"])["send_project_message"].call(
            {"project_text": "alpha", "body_text": "끼어들기", "thread_id": to_beta})

        (fault,) = crossed["rejection"]["faults"]
        assert fault["reason_tag"] == "thread_unknown"
    finally:
        for stage in stages.values():
            stage.close()


def _row(thread: str, seq: int, reply: object = None) -> MessageRow:
    return MessageRow(thread, "p" * 32, seq, reply, None, None, float(seq), "글")  # type: ignore[arg-type]


def test_unanswered_is_the_partners_last_turn_past_the_own_last_answer() -> None:
    own = [_row("a" * 32, 1), _row("b" * 32, 1, 2), _row("c" * 32, 1, 1)]
    partner = [_row("a" * 32, 1), _row("b" * 32, 1), _row("b" * 32, 2), _row("c" * 32, 1), _row("c" * 32, 2),
               _row("d" * 32, 1)]

    states = thread_states(own, partner)

    assert unanswered(own, partner) == ["a" * 32, "c" * 32, "d" * 32]
    assert states["b" * 32].partner_last_seq == 2 and states["b" * 32].own_last_reply_to_seq == 2
    assert unanswered(own, []) == []


def _unread(stage: SurfaceStage) -> Dict[str, Any]:
    answer = _tools(stage)["get_unread_project_messages"].call({})
    assert answer["ok"], answer
    return dict(answer["result"])


def test_unread_messages_are_found_in_the_senders_stores_until_they_are_read(
    two: Tuple[SurfaceStage, SurfaceStage],
) -> None:
    alpha, beta = two
    assert _unread(alpha) == {"projects": [], "unread_thread_count": 0}
    thread = _send(beta, "alpha", "첫 글")["thread_id"]
    _send(beta, "alpha", "둘째 글", thread)

    (project,) = _unread(alpha)["projects"]
    assert project[PROJECT_COORDINATE]["name"] == "beta"
    assert [(one["thread_id"], one["unread_count"]) for one in project["threads"]] == [(thread, 2)]
    assert _unread(beta)["unread_thread_count"] == 0

    _get(alpha, "beta", thread)
    assert _unread(alpha)["unread_thread_count"] == 0


def test_unread_names_a_registered_project_it_could_not_read(
    two: Tuple[SurfaceStage, SurfaceStage], tmp_path: Path,
) -> None:
    """The defence: one registered store that is not there does not hide the messages of the others."""
    alpha, beta = two
    registry = ProjectRegistry(tmp_path / "runtime")
    registry.replace_entries((*registry.entries(), RegistryEntry(
        store_id="a" * 32, mode="direct", name="gone", registered_at=1.0, registered_from=str(tmp_path / "gone"),
        store_directory=str(tmp_path / "gone" / STORE_DIRECTORY_NAME))))
    _send(beta, "alpha", "글")

    unread = _unread(alpha)

    assert unread["unread_thread_count"] == 1
    assert unread["unreadable_projects"] == [{"name": "gone", "reason_tag": "project_registry_stale"}]


def test_a_wait_answers_when_a_message_arrives_and_when_the_time_passes(
    two: Tuple[SurfaceStage, SurfaceStage],
) -> None:
    alpha, beta = two
    thread = _send(alpha, "beta", "물음")["thread_id"]
    wait = _tools(alpha)["wait_for_project_message"].call
    asked = {"project_text": "beta", "thread_id": thread, "seconds_max": 1}

    empty = wait(asked)
    assert empty["ok"] and empty["result"]["arrived_flag"] is False

    _send(beta, "alpha", "답", thread)
    arrived = wait(asked)
    assert arrived["ok"] and arrived["result"]["arrived_flag"] is True
    assert [one["body_text"] for one in arrived["result"]["messages"]] == ["답"]
