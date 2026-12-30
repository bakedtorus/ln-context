"""The shared evidence vocabulary and the project policy file."""

import json
import logging

import pytest

from lncontextservice.hooks.reminder_policy import ReminderPolicy
from lncontextservice.hooks.reminder_tools import record_outcome, write_intent


@pytest.mark.parametrize(
    "command,expected",
    [
        ("cat README.md", False),
        ("rg word src", False),
        ("git diff", False),
        ("touch file", True),
        ("git add -- file", True),
        ("python script.py", False),
        ("cat '>'", False),
    ],
)
def test_literal_shell_write_boundary(command, expected):
    assert write_intent("Bash", {"command": command}) is expected


@pytest.mark.parametrize(
    "name,value,expected",
    [
        (
            "mcp__ln_context__commit_draft",
            {"ok": True, "result": {"node_no": 1}},
            "record",
        ),
        (
            "mcp__ln_context__create_draft",
            {"ok": True, "result": {"draft_no": 1}},
            None,
        ),
        ("mcp__ln_context__commit_draft", {"ok": False}, "candidate"),
        ("mcp__other__commit_draft", {"ok": True, "result": {"node_no": 1}}, None),
        (
            "mcp__ln_context__commit_draft",
            {"ok": True, "result": {"node_no": True}},
            "candidate",
        ),
    ],
)
def test_only_successful_bound_commits_count(name, value, expected):
    assert record_outcome(name, json.dumps(value)) == expected


@pytest.mark.parametrize(
    "values",
    [
        {"conversation_turns": -1},
        {"conversation_turns": True},
        {"tool_calls_min": 0},
        {"tool_calls_min": -1},
        {"tool_calls_min": 1001},
        {"tool_calls_min": True},
        {"tool_calls_min": 5.0},
        {"tool_calls_min": "5"},
        {"preparation": "required"},
        {"preparation": []},
        {"typo": 4},
    ],
)
def test_policy_rejects_invalid_configuration(tmp_path, values):
    (tmp_path / "reminder_policy.json").write_text(json.dumps(values), encoding="utf-8")
    with pytest.raises(ValueError):
        ReminderPolicy.beside(str(tmp_path / "store.sqlite3"))


def test_error_envelope_never_confirms_record():
    assert (
        record_outcome(
            "mcp__ln_context__commit_draft",
            {"isError": True, "ok": True, "result": {"node_no": 1}},
        )
        == "candidate"
    )


@pytest.mark.parametrize("minimum", [1, 5, 1000])
def test_configured_threshold_boundary(tmp_path, minimum):
    from lncontextservice.hooks.documentation_reminder import SessionCounts, after_stop

    (tmp_path / "reminder_policy.json").write_text(json.dumps({"tool_calls_min": minimum}), encoding="utf-8")
    policy = ReminderPolicy.beside(str(tmp_path / "store.sqlite3"))
    before = SessionCounts(tool_calls=minimum - 1, tooled_since_stop=True)
    decision, retained = after_stop(before, policy, active=False)
    assert decision == "quiet"
    assert retained.tool_calls == minimum - 1
    reached = SessionCounts(tool_calls=minimum, tooled_since_stop=True)
    assert after_stop(reached, policy, active=False)[0] == "remind"


def test_missing_policy_and_old_policy_use_five(tmp_path):
    path = str(tmp_path / "store.sqlite3")
    assert ReminderPolicy.beside(path).tool_calls_min == 5
    (tmp_path / "reminder_policy.json").write_text('{"preparation":"lookup"}', encoding="utf-8")
    assert ReminderPolicy.beside(path).tool_calls_min == 5


# ------------------------------------------------------------------ 내용 블록 열

# Claude Code 의 MCP PostToolUse ``tool_response`` 꼴 — the design raw hooks.jsonl 의
# mcp__stub__echo 응답 꼴(text 블록 하나짜리 열)에 ln-context 응답 JSON 을 실었다.
COMMIT_BODY = {"ok": True, "result": {"node_no": 12}}
READ_BODY = {"ok": True, "result": {"nodes": []}}


def _blocks(*texts):
    return [{"type": "text", "text": one} for one in texts]


def test_a_single_text_block_list_is_a_record_for_a_commit_tool():
    response = _blocks(json.dumps(COMMIT_BODY))
    assert record_outcome("mcp__ln-context__commit_draft", response) == "record"


def test_a_single_text_block_list_is_a_read_for_a_read_tool():
    response = _blocks(json.dumps(READ_BODY))
    assert record_outcome("mcp__ln-context__get_nodes", response) == "read"


def test_a_block_list_commit_without_a_positive_node_is_a_candidate():
    response = _blocks(json.dumps({"ok": True, "result": {"node_no": 0}}))
    assert record_outcome("mcp__ln-context__commit_draft", response) == "candidate"


def test_the_existing_string_and_envelope_shapes_are_unchanged():
    name = "mcp__ln-context__commit_draft"
    assert record_outcome(name, json.dumps(COMMIT_BODY)) == "record"
    envelope = {"content": [{"type": "text", "text": json.dumps(COMMIT_BODY)}]}
    assert record_outcome(name, envelope) == "record"
    assert record_outcome(name, COMMIT_BODY) == "record"
    assert record_outcome(name, {"content": [{"type": "image"}]}) == "candidate"


@pytest.mark.parametrize(
    "response",
    [
        _blocks(json.dumps(COMMIT_BODY), json.dumps(COMMIT_BODY)),
        [{"type": "image", "data": "x"}],
        [{"type": "text", "text": 5}],
        [],
    ],
)
def test_other_block_lists_are_candidates(response, caplog):
    with caplog.at_level(logging.DEBUG, logger="lncontextservice.surface.response_envelope"):
        assert record_outcome("mcp__ln-context__commit_draft", response) == "candidate"
    assert any(one.levelno == logging.DEBUG for one in caplog.records)


@pytest.mark.parametrize("response", [None, 7, 1.5, True])
def test_an_unknown_shape_is_a_candidate_with_one_warning(response, caplog):
    with caplog.at_level(logging.WARNING, logger="lncontextservice.surface.response_envelope"):
        assert record_outcome("mcp__ln-context__commit_draft", response) == "candidate"
    warned = [one for one in caplog.records if one.levelno == logging.WARNING]
    assert len(warned) == 1 and "unknown shape" in warned[0].getMessage()


# ------------------------------------------------------------------ 한 벗기기 위의 판정


def test_an_error_envelope_is_a_candidate_before_its_text_is_read():
    """맨 겉 봉투의 ``isError`` 는 안의 글보다 앞선다 — 벗기기가 옮겨 가도 그대로다."""
    envelope = {"content": _blocks(json.dumps(COMMIT_BODY)), "isError": True}
    assert record_outcome("mcp__ln-context__commit_draft", envelope) == "candidate"
