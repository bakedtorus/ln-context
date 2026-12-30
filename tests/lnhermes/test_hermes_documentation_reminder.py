"""Hermes 상기 — 세션별 계수·정확한 세션 귀속·미지원 호스트의 경계."""

from types import SimpleNamespace
from typing import Any
import json
import logging

import pytest

from lnportableio.file_lock import exclusive_file_lock
from lncontext.interface_text import text
from lnhermes.documentation_reminder import (
    HermesReminder,
    register_reminder,
    CONTRACT,
)
from lnhermes.session_registry import SessionRegistry
from lnhermes.session_store import SessionStore
from lnhermes.window_context_engine import WindowContextEngine


def _reminder(tmp_path, monkeypatch, *sessions: str, policy: dict[str, Any] | None = None):
    """실 세션 표 한 벌 — 주어진 세션만 이 사본으로 선다(정확 일치)."""
    store = SessionStore(
        database_path=str(tmp_path / "store.sqlite3"),
        cache_path=str(tmp_path / "cache.sqlite3"),
        absence="",
    )
    engine = SimpleNamespace(store_for_call=lambda: store)
    registry: SessionRegistry[Any] = SessionRegistry()
    for session in sessions or ("s",):
        registry.remember(session, engine)
    monkeypatch.setattr(WindowContextEngine, "registry", lambda: registry)
    if policy is not None:
        (tmp_path / "reminder_policy.json").write_text(json.dumps(policy), encoding="utf-8")
    return HermesReminder()


def _stop(session: str = "s", **extra: Any) -> dict[str, Any]:
    facts = dict(
        session_id=session, task_id="task", turn_id="turn", contract_version=CONTRACT,
        actor_kind="main", can_continue=True, plugin_stop_active=False,
    )
    facts.update(extra)
    return facts


def _call(reminder: HermesReminder, tool: str, result: Any = None, session: str = "s",
          **extra: Any) -> None:
    facts = dict(session_id=session, task_id="task", turn_id="turn",
                 tool_call_id="call", tool_name=tool, **extra)
    assert reminder.pre(**facts) is None
    reminder.post(**facts, result=result, status="ok")


WRITE = dict(tool_name="write_file", tool_call_id="w", session_id="s",
             task_id="task", turn_id="turn", args={"path": "x", "content": "v"})


def test_a_tool_call_reminds_once_in_the_same_session(tmp_path, monkeypatch):
    reminder = _reminder(tmp_path, monkeypatch, "ours", "other")
    for _ in range(4):
        _call(reminder, "read_file", {"content": "private-body"}, session="ours")
    assert reminder.stop(**_stop("ours")) is None
    _call(reminder, "read_file", {"content": "private-body"}, session="ours")
    assert reminder.stop(**_stop("ours", actor_kind="subagent")) is None
    assert reminder.stop(**_stop("other")) is None
    assert reminder.stop(**_stop("unregistered")) is None
    answer = reminder.stop(**_stop("ours"))
    assert answer["reason_id"] == "ln_context.documentation"
    assert answer["text"] == text("hook.documentation_reminder")
    assert reminder.stop(**_stop("ours", plugin_stop_active=True)) is None
    assert reminder.stop(**_stop("ours")) is None
    raw = (tmp_path / "reminder_state.json").read_text(encoding="utf-8")
    assert "private-body" not in raw and "hermes:ours" in raw


def test_a_surface_tool_resets_and_session_start_resets(tmp_path, monkeypatch):
    reminder = _reminder(tmp_path, monkeypatch)
    _call(reminder, "terminal", {"exit_code": 0}, args={"command": "ls"})
    _call(reminder, "get_nodes", json.dumps({"ok": True, "result": {}}))
    assert reminder.stop(**_stop()) is None
    _call(reminder, "terminal", {"exit_code": 0}, args={"command": "ls"})
    reminder.start(session_id="s", model="m", platform="")
    assert reminder.stop(**_stop()) is None


def test_quiet_turns_remind_to_record_once(tmp_path, monkeypatch):
    reminder = _reminder(tmp_path, monkeypatch, policy={"conversation_turns": 2})
    assert reminder.stop(**_stop()) is None
    question = reminder.stop(**_stop())
    assert question["action"] == "continue"
    assert question["text"] == text("hook.conversation_reminder")
    assert reminder.stop(**_stop(plugin_stop_active=True)) is None
    assert reminder.stop(**_stop()) is None


def test_record_grade_unlocks_writing_after_a_confirmed_commit(tmp_path, monkeypatch):
    reminder = _reminder(tmp_path, monkeypatch, policy={"preparation": "record"})
    blocked = reminder.pre(**WRITE)
    assert blocked == {"action": "block", "message": text("hook.preparation.record")}
    _call(reminder, "get_nodes", json.dumps({"ok": True, "result": {}}))
    assert reminder.pre(**WRITE)["action"] == "block"
    _call(reminder, "commit_draft", json.dumps({"ok": True, "result": {"node_no": 4}}))
    assert reminder.pre(**WRITE) is None
    reminder.start(session_id="s")
    assert reminder.pre(**WRITE)["action"] == "block"


def test_lookup_grade_unlocks_writing_after_any_surface_call(tmp_path, monkeypatch):
    reminder = _reminder(tmp_path, monkeypatch, policy={"preparation": "lookup"})
    assert reminder.pre(**WRITE) == {
        "action": "block", "message": text("hook.preparation.lookup"),
    }
    _call(reminder, "retrieve_nodes", json.dumps({"ok": True, "result": {}}))
    assert reminder.pre(**WRITE) is None


def test_an_unreadable_row_blocks_the_gated_write(tmp_path, monkeypatch, caplog):
    reminder = _reminder(tmp_path, monkeypatch, policy={"preparation": "lookup"})
    lock = (tmp_path / "reminder_state.json").with_suffix(".lock")
    with exclusive_file_lock(lock, timeout=None), caplog.at_level(logging.ERROR):
        assert reminder.pre(**WRITE) == {
            "action": "block", "message": text("hook.preparation.unavailable"),
        }
        assert reminder.stop(**_stop()) is None  # Stop 은 막히지 않는다
    assert "preparation check unavailable" in caplog.text


def test_missing_capability_preserves_existing_plugin(caplog):
    assert not register_reminder(SimpleNamespace())
    assert "stop_reminder_unsupported" in caplog.text


def test_register_uses_only_supported_contract():
    hooks, middleware = {}, {}
    ctx = SimpleNamespace(
        supports_middleware=lambda k, v: k == "turn_stop" and v == CONTRACT,
        register_hook=lambda k, v: hooks.setdefault(k, v),
        register_middleware=lambda k, v: middleware.setdefault(k, v),
    )
    assert register_reminder(ctx)
    # on_session_end 는 매 턴의 끝이라 상기가 붙지 않는다.
    assert set(hooks) == {"on_session_start", "pre_tool_call", "post_tool_call", "subagent_stop"}
    assert callable(middleware["turn_stop"])


@pytest.mark.parametrize("facts", [{}, {"session_id": ""}, {"session_id": 7}])
def test_an_unidentified_call_is_ignored(tmp_path, monkeypatch, facts):
    reminder = _reminder(tmp_path, monkeypatch)
    assert reminder.pre(tool_name="write_file", **facts) is None
    assert not (tmp_path / "reminder_state.json").exists()


# ------------------------------------------------------------------ 맡긴 결과


def _child_done(reminder: HermesReminder, parent: str = "s", child: str = "child-1") -> None:
    """호스트 ``subagent_stop`` 의 꼴(tools/delegate_tool.py) — 자식 하나의 결과 도착."""
    reminder.child_stop(
        parent_session_id=parent, parent_turn_id="turn", child_session_id=child,
        child_role="leaf", child_summary="private-summary", child_status="completed",
        duration_ms=5, telemetry_schema_version=1,
    )


def test_a_delegate_dispatch_alone_does_not_remind(tmp_path, monkeypatch):
    """배경 위임의 ``post_tool_call`` 은 출발 확인뿐이다."""
    reminder = _reminder(tmp_path, monkeypatch)
    _call(reminder, "delegate_task", json.dumps({"handle": "h"}), args={"goal": "x"})
    assert reminder.stop(**_stop()) is None


def test_a_child_result_reminds_until_the_parent_records(tmp_path, monkeypatch):
    reminder = _reminder(tmp_path, monkeypatch)
    _call(reminder, "delegate_task", json.dumps({"handle": "h"}), args={"goal": "x"})
    assert reminder.stop(**_stop()) is None
    _child_done(reminder)
    answer = reminder.stop(**_stop())
    assert answer["action"] == "continue"
    assert answer["text"] == text("hook.delegation_reminder")
    assert reminder.stop(**_stop()) is None  # 재촉 한 번에 소비된다
    _child_done(reminder)
    _call(reminder, "get_nodes", json.dumps({"ok": True, "result": {}}))  # 조회는 못 내린다
    assert reminder.stop(**_stop())["text"] == text("hook.delegation_reminder")
    _child_done(reminder)
    _call(reminder, "commit_draft", json.dumps({"ok": True, "result": {"node_no": 4}}))
    assert reminder.stop(**_stop()) is None
    raw = (tmp_path / "reminder_state.json").read_text(encoding="utf-8")
    assert "private-summary" not in raw and "child-1" not in raw


def test_a_child_result_with_the_count_reminder_is_one_reminder(tmp_path, monkeypatch):
    reminder = _reminder(tmp_path, monkeypatch)
    for _ in range(5):
        _call(reminder, "read_file", {"content": "x"})
    _child_done(reminder)
    answer = reminder.stop(**_stop())
    assert answer["text"] == (
        text("hook.documentation_reminder") + "\n\n" + text("hook.delegation_reminder")
    )


def test_a_child_stop_without_its_session_is_loud(tmp_path, monkeypatch, caplog):
    reminder = _reminder(tmp_path, monkeypatch)
    with caplog.at_level(logging.ERROR):
        reminder.child_stop(parent_session_id="s", child_session_id=None)
    assert "without child_session_id" in caplog.text
    assert reminder.stop(**_stop()) is None
