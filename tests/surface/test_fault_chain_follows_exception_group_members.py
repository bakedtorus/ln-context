"""사고 사슬은 ExceptionGroup의 구성원까지 따라가고, 고리 수의 상한을 넘친 수를 사고 줄과 서버 로그에 싣는다.

끝나는 조건 셋을 공개 표면(McpServer의 tools/call, FaultLog.beside)으로 잰다.
1) 구성원 둘의 그룹, 안쪽 그룹, 원인이 달린 구성원에서 각 구성원의 종류와 프레임이 fault.log 줄과 서버 로그 두 자리에
   있고, 고리마다 메시지가 실린다. 고리의 차례는 그룹 고리, 구성원마다 그 자신의
   사슬(깊이 우선), 그다음 그룹 자신의 원인이다.
2) 구성원의 메시지가 실린다.
3) 상한을 넘는 그룹에서는 남긴 고리 수가 사고 줄의 omitted_link_count와 서버 로그의 한 줄로 실린다.
응답의 detail은 어느 쪽에서도 그대로다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

import pytest

from lncontext.body.body_assembly import build_body_context
from lncontext.body.item_store import ItemStore
from lncontext.interface_text import SCOPE_READ
from lncontext.store.birth import Birth
from lncontextservice.surface.fault_log import FaultLog
from lncontextservice.surface.mcp_server import McpServer
from lncontextservice.surface.request_shape import Field, shape_of
from lncontextservice.surface.surface_fault import CHAIN_LINK_MAX
from lncontextservice.surface.tool_catalog import ToolSpec

GROUP_CANARY = "CANARY-9457-그룹의-메시지"
FIRST_CANARY = "CANARY-9457-첫-구성원"
SECOND_CANARY = "CANARY-9457-둘째-구성원"
INNER_CANARY = "CANARY-9457-안쪽-그룹"
CAUSE_CANARY = "CANARY-9457-구성원의-원인"
GROUP_CAUSE_CANARY = "CANARY-9457-그룹의-원인"

SURFACE_TITLE = "평문을 쥔 문"


def _plain_store(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    context = build_body_context(str(path))
    context.items().append_revision(
        birth=Birth(30_001), item_no=4, verb="add", gist="g", body="a body", captured_at=1.0,
        body_digest=ItemStore.digest_of("a body"), stage_tag="concept",
    )
    context.commit()
    context.close()
    return path


# 구성원마다 저를 던지는 함수가 따로 있어, 그 고리의 프레임이 «제 자리»의 것인지 이름으로 읽힌다.
def _first_member() -> None:
    raise ValueError(FIRST_CANARY)


def _second_member() -> None:
    raise KeyError(SECOND_CANARY)


def _inner_member() -> None:
    raise TypeError(INNER_CANARY)


def _member_cause() -> None:
    raise OSError(CAUSE_CANARY)


def _member_with_cause() -> None:
    try:
        _member_cause()
    except OSError as cause:
        raise RuntimeError(FIRST_CANARY) from cause


def _group_cause() -> None:
    raise ZeroDivisionError(GROUP_CAUSE_CANARY)


def _caught(raiser: Callable[[], None]) -> BaseException:
    try:
        raiser()
    except BaseException as error:  # noqa: BLE001 — 무대가 구성원을 짓는 자리다.
        return error
    raise AssertionError(f"{raiser.__name__} did not raise")


def _inner_group() -> None:
    raise ExceptionGroup(INNER_CANARY, [_caught(_inner_member)])


def _two_members(payload: Mapping[str, Any]) -> Dict[str, Any]:
    raise ExceptionGroup(GROUP_CANARY, [_caught(_first_member), _caught(_second_member)])


def _an_inner_group(payload: Mapping[str, Any]) -> Dict[str, Any]:
    raise ExceptionGroup(GROUP_CANARY, [_caught(_first_member), _caught(_inner_group)])


def _a_member_with_a_cause(payload: Mapping[str, Any]) -> Dict[str, Any]:
    members = [_caught(_member_with_cause), _caught(_second_member)]
    try:
        _group_cause()
    except ZeroDivisionError as cause:
        raise ExceptionGroup(GROUP_CANARY, members) from cause


# (relation, kind, member_index, 프레임에 들 함수 이름) — 고리의 기대 차례.
Expected = List[Tuple[str, str, Optional[int], str]]

SHAPES: List[Tuple[Callable[[Mapping[str, Any]], Dict[str, Any]], Expected]] = [
    (
        _two_members,
        [
            ("raised", "ExceptionGroup", None, "_two_members"),
            ("member", "ValueError", 0, "_first_member"),
            ("member", "KeyError", 1, "_second_member"),
        ],
    ),
    (
        _an_inner_group,
        [
            ("raised", "ExceptionGroup", None, "_an_inner_group"),
            ("member", "ValueError", 0, "_first_member"),
            ("member", "ExceptionGroup", 1, "_inner_group"),
            ("member", "TypeError", 0, "_inner_member"),
        ],
    ),
    (
        _a_member_with_a_cause,
        [
            ("raised", "ExceptionGroup", None, "_a_member_with_a_cause"),
            ("member", "RuntimeError", 0, "_member_with_cause"),
            ("cause", "OSError", None, "_member_cause"),
            ("member", "KeyError", 1, "_second_member"),
            ("cause", "ZeroDivisionError", None, "_group_cause"),
        ],
    ),
]


def _server(fault_log: FaultLog, explode: Callable[[Mapping[str, Any]], Dict[str, Any]]) -> McpServer:
    shape = shape_of(
        SURFACE_TITLE,
        Field("body_text", "string", "본문"),
        Field("parent_no", "integer", "부모"),
    )
    return McpServer([ToolSpec("group", "그룹이 터진다", shape, explode, access_tag=SCOPE_READ)], fault_log=fault_log)


def _fault(server: McpServer) -> Dict[str, Any]:
    answered = server.handle(
        {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "group", "arguments": {"body_text": "본문", "parent_no": 9457}},
        }
    )
    assert answered is not None
    body = json.loads(answered["result"]["content"][0]["text"])
    assert body["ok"] is False
    return body["fault"]["faults"][0]


def _written(directory: Path) -> bytes:
    return b"".join(path.read_bytes() for path in sorted(directory.glob("fault.log.*")) if path.is_file())


def _server_log(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


def _the_fault_record(caplog: pytest.LogCaptureFixture) -> str:
    """서버 로그 가운데 사고 경계가 쓴 사고 글 — 표면 이름으로 시작하는 error 줄 하나."""
    mine = [
        record.getMessage() for record in caplog.records
        if record.name == "lncontextservice.surface.mcp_server" and record.levelno == logging.ERROR
        and record.getMessage().startswith(SURFACE_TITLE)
    ]
    assert len(mine) == 1, mine
    return mine[0]


def _line(fault_log: FaultLog) -> Dict[str, Any]:
    lines = fault_log.log().lines()
    assert len(lines) == 1
    return json.loads(lines[0])


def _heading(relation: str, kind: str, member_index: Optional[int]) -> str:
    return f"[{relation}] {kind}" if member_index is None else f"[{relation} {member_index}] {kind}"


@pytest.mark.parametrize(("explode", "expected"), SHAPES, ids=[shape[0].__name__ for shape in SHAPES])
def test_both_places_carry_every_members_kind_frames_and_message_in_both_places(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
    explode: Callable[[Mapping[str, Any]], Dict[str, Any]], expected: Expected,
) -> None:
    database = _plain_store(tmp_path / "store" / "x.sqlite3")
    faults = FaultLog.beside(str(database))

    with caplog.at_level(logging.DEBUG):
        fault = _fault(_server(faults, explode))

    # 응답의 detail은 바뀌지 않는다 — 그룹의 종류와 str(group).
    assert fault["detail"].startswith("ExceptionGroup: ") and GROUP_CANARY in fault["detail"]
    written = _written(database.parent)
    said = _server_log(caplog)
    assert written and said, "줄과 로그가 실제로 쓰였다"
    for canary in (GROUP_CANARY, FIRST_CANARY):
        assert canary.encode("utf-8") in written, canary
        assert canary in said, canary

    line = _line(faults)
    chain = line["chain"]
    assert [(link["relation"], link["kind"], link.get("member_index")) for link in chain] == [
        (relation, kind, index) for relation, kind, index, _ in expected
    ]
    assert all(link["message"] for link in chain) and GROUP_CANARY in line["message"]
    for link, (_, _, _, frame_owner) in zip(chain, expected):
        assert any(f"in {frame_owner}" in frame for frame in link["frames"]), (link["kind"], frame_owner)
    assert "omitted_link_count" not in line, "상한 안의 사슬에는 넘친 수가 없다"

    record = _the_fault_record(caplog)
    position = 0
    for relation, kind, index, frame_owner in expected:
        heading = _heading(relation, kind, index)
        found = record.find(heading, position)
        assert found >= 0, (heading, record)
        assert f"in {frame_owner}" in record[found:], frame_owner
        position = found + len(heading)
    assert "omitted" not in record


@pytest.mark.parametrize(("explode", "expected"), SHAPES, ids=[shape[0].__name__ for shape in SHAPES])
def test_the_fault_log_carries_every_members_message(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
    explode: Callable[[Mapping[str, Any]], Dict[str, Any]], expected: Expected,
) -> None:
    database = _plain_store(tmp_path / "store" / "x.sqlite3")
    faults = FaultLog.beside(str(database))

    with caplog.at_level(logging.INFO):
        _fault(_server(faults, explode))

    chain = _line(faults)["chain"]
    assert [link["kind"] for link in chain] == [kind for _, kind, _, _ in expected]
    members = [link for link in chain if link["relation"] in ("member", "cause")]
    assert members and all(link["message"] for link in members)
    record = _the_fault_record(caplog)
    for link in members:
        assert f"{link['kind']}: {link['message']}" in record, link["kind"]
    assert any(FIRST_CANARY in link["message"] for link in members)


def test_a_group_over_the_cap_carries_the_count_of_the_links_it_left_out(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    member_count = CHAIN_LINK_MAX + 6

    def _many_members(payload: Mapping[str, Any]) -> Dict[str, Any]:
        raise ExceptionGroup(GROUP_CANARY, [_caught(_first_member) for _ in range(member_count)])

    database = _plain_store(tmp_path / "store" / "x.sqlite3")
    faults = FaultLog.beside(str(database))

    with caplog.at_level(logging.DEBUG):
        fault = _fault(_server(faults, _many_members))

    assert fault["detail"].startswith("ExceptionGroup: ")
    omitted = member_count + 1 - CHAIN_LINK_MAX  # 그룹 고리 하나와 구성원들 가운데 상한을 넘친 것.
    line = _line(faults)
    assert len(line["chain"]) == CHAIN_LINK_MAX
    assert line["omitted_link_count"] == omitted
    assert line["chain"][0]["relation"] == "raised"
    assert [link["member_index"] for link in line["chain"][1:]] == list(range(CHAIN_LINK_MAX - 1))
    record = _the_fault_record(caplog)
    assert f"({omitted} further chain links omitted: a fault carries at most {CHAIN_LINK_MAX} chain links)" in record
    assert GROUP_CANARY.encode("utf-8") in _written(database.parent)
    assert GROUP_CANARY in _server_log(caplog)
