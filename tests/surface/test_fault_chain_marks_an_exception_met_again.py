"""사슬이 이미 실은 예외를 다시 만나면 그 자리에 앞 고리를 가리키는 되짚기 고리를 남긴다.

끝나는 조건을 공개 표면(McpServer의 tools/call, FaultLog.beside)으로 잰다.
1) 원인을 함께 쥔 두 구성원, except 안에서 던진 그룹, 순환 사슬에서 되짚기 고리가 그 자리(relation과 구성원 순번)와
   same_as_link로 fault.log 줄과 서버 로그(«[cause] Kind (same as link N)») 두 자리에 서고, 프레임은 처음 고리에만 있다.
2) 처음 고리에 메시지가 실리고 되짚기 고리에는 메시지가 없다.
되짚기 고리도 고리 수의 상한에 센다.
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

GROUP_CANARY = "CANARY-9477-그룹의-메시지"
FIRST_CANARY = "CANARY-9477-첫-구성원"
SECOND_CANARY = "CANARY-9477-둘째-구성원"
SHARED_CANARY = "CANARY-9477-함께-쥔-원인"

SURFACE_TITLE = "되짚는 문"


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


def _caught(raiser: Callable[[], None]) -> BaseException:
    try:
        raiser()
    except BaseException as error:  # noqa: BLE001 — 무대가 고리를 짓는 자리다.
        return error
    raise AssertionError("the raiser did not raise")


# 고리마다 저를 던지는 함수가 따로 있어, 프레임이 «제 자리»의 것인지 이름으로 읽힌다.
def _shared_cause() -> None:
    raise OSError(SHARED_CANARY)


def _first_from(cause: BaseException) -> None:
    raise RuntimeError(FIRST_CANARY) from cause


def _second_from(cause: BaseException) -> None:
    raise KeyError(SECOND_CANARY) from cause


def _first_member() -> None:
    raise ValueError(FIRST_CANARY)


def _second_member() -> None:
    raise KeyError(SECOND_CANARY)


def _two_members_share_a_cause(payload: Mapping[str, Any]) -> Dict[str, Any]:
    shared = _caught(_shared_cause)
    raise ExceptionGroup(
        GROUP_CANARY, [_caught(lambda: _first_from(shared)), _caught(lambda: _second_from(shared))]
    )


def _a_group_raised_in_except(payload: Mapping[str, Any]) -> Dict[str, Any]:
    try:
        _first_member()
    except ValueError as caught:
        raise ExceptionGroup(GROUP_CANARY, [caught])


def _a_cyclic_chain(payload: Mapping[str, Any]) -> Dict[str, Any]:
    outer = ValueError(FIRST_CANARY)
    inner = _caught(_second_member)
    outer.__cause__ = inner
    inner.__cause__ = outer
    raise outer


# (relation, kind, member_index, same_as_link, 처음 고리면 프레임에 들 함수 이름 / 되짚기 고리면 None).
Expected = List[Tuple[str, str, Optional[int], Optional[int], Optional[str]]]

SHAPES: List[Tuple[Callable[[Mapping[str, Any]], Dict[str, Any]], Expected]] = [
    (
        _two_members_share_a_cause,
        [
            ("raised", "ExceptionGroup", None, None, "_two_members_share_a_cause"),
            ("member", "RuntimeError", 0, None, "_first_from"),
            ("cause", "OSError", None, None, "_shared_cause"),
            ("member", "KeyError", 1, None, "_second_from"),
            ("cause", "OSError", None, 2, None),
        ],
    ),
    (
        _a_group_raised_in_except,
        [
            ("raised", "ExceptionGroup", None, None, "_a_group_raised_in_except"),
            ("member", "ValueError", 0, None, "_first_member"),
            ("context", "ValueError", None, 1, None),
        ],
    ),
    (
        _a_cyclic_chain,
        [
            ("raised", "ValueError", None, None, "_a_cyclic_chain"),
            ("cause", "KeyError", None, None, "_second_member"),
            ("cause", "ValueError", None, 0, None),
        ],
    ),
]
SHAPE_IDS = [shape[0].__name__ for shape in SHAPES]


def _server(fault_log: FaultLog, explode: Callable[[Mapping[str, Any]], Dict[str, Any]]) -> McpServer:
    shape = shape_of(
        SURFACE_TITLE,
        Field("body_text", "string", "본문"),
        Field("parent_no", "integer", "부모"),
    )
    return McpServer([ToolSpec("again", "같은 예외를 다시 만난다", shape, explode, access_tag=SCOPE_READ)], fault_log=fault_log)


def _fault(server: McpServer) -> Dict[str, Any]:
    answered = server.handle(
        {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "again", "arguments": {"body_text": "본문", "parent_no": 9477}},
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


def _heading(relation: str, kind: str, member_index: Optional[int], same_as_link: Optional[int]) -> str:
    place = relation if member_index is None else f"{relation} {member_index}"
    heading = f"[{place}] {kind}"
    return heading if same_as_link is None else f"{heading} (same as link {same_as_link})"


@pytest.mark.parametrize(("explode", "expected"), SHAPES, ids=SHAPE_IDS)
def test_an_exception_met_again_stands_as_a_back_reference_in_both_places_with_frames_only_on_the_first_link(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
    explode: Callable[[Mapping[str, Any]], Dict[str, Any]], expected: Expected,
) -> None:
    database = _plain_store(tmp_path / "store" / "x.sqlite3")
    faults = FaultLog.beside(str(database))

    with caplog.at_level(logging.DEBUG):
        _fault(_server(faults, explode))

    written = _written(database.parent)
    said = _server_log(caplog)
    assert written and said, "줄과 로그가 실제로 쓰였다"
    assert FIRST_CANARY.encode("utf-8") in written and FIRST_CANARY in said

    chain = _line(faults)["chain"]
    assert [
        (link["relation"], link["kind"], link.get("member_index"), link.get("same_as_link")) for link in chain
    ] == [(relation, kind, index, same) for relation, kind, index, same, _ in expected]
    for link, (_, _, _, same, frame_owner) in zip(chain, expected):
        assert ("message" in link) == (same is None), link
        if same is None:
            assert any(f"in {frame_owner}" in frame for frame in link["frames"]), (link["kind"], frame_owner)
        else:
            assert "frames" not in link, link
            # 가리킨 자리는 같은 종류의 처음 고리이고, 그 고리가 프레임을 쥔다.
            first = chain[same]
            assert first["kind"] == link["kind"] and "same_as_link" not in first and first["frames"]

    record = _the_fault_record(caplog)
    position = 0
    for relation, kind, index, same, _ in expected:
        heading = _heading(relation, kind, index, same)
        found = record.find(heading, position)
        assert found >= 0, (heading, record)
        position = found + len(heading)
    # 프레임은 처음 고리에만 있다 — 다시 만난 예외가 던져진 자리의 이름은 서버 로그에 한 번만 든다.
    for _, _, _, same, _ in expected:
        if same is not None:
            first_owner = expected[same][4]
            assert record.count(f"in {first_owner}\n") == 1, (first_owner, record)
    # 되짚기 고리의 머리 뒤에는 프레임 줄이 오지 않는다 — 다음 고리의 머리나 글의 끝이다.
    for relation, kind, index, same, _ in expected:
        if same is not None:
            after = record.split(_heading(relation, kind, index, same), 1)[1]
            assert after == "" or after.startswith("\n["), after[:80]


@pytest.mark.parametrize(("explode", "expected"), SHAPES, ids=SHAPE_IDS)
def test_the_fault_log_carries_the_message_on_the_first_link_and_none_on_the_back_reference(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
    explode: Callable[[Mapping[str, Any]], Dict[str, Any]], expected: Expected,
) -> None:
    database = _plain_store(tmp_path / "store" / "x.sqlite3")
    faults = FaultLog.beside(str(database))

    with caplog.at_level(logging.INFO):
        _fault(_server(faults, explode))

    chain = _line(faults)["chain"]
    back_references = [link for link in chain if "same_as_link" in link]
    assert back_references
    for link in back_references:
        assert "message" not in link and "frames" not in link
        first = chain[link["same_as_link"]]
        assert first["message"], first
    record = _the_fault_record(caplog)
    assert any(f"{link['kind']}: {link['message']}" in record for link in chain if "same_as_link" not in link)
    for relation, kind, index, same, _ in expected:
        if same is not None:
            assert _heading(relation, kind, index, same) in record


def test_back_references_count_toward_the_link_cap(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    member_count = CHAIN_LINK_MAX + 6

    def _one_member_many_times(payload: Mapping[str, Any]) -> Dict[str, Any]:
        raise ExceptionGroup(GROUP_CANARY, [_caught(_first_member)] * member_count)

    database = _plain_store(tmp_path / "store" / "x.sqlite3")
    faults = FaultLog.beside(str(database))

    with caplog.at_level(logging.DEBUG):
        _fault(_server(faults, _one_member_many_times))

    line = _line(faults)
    chain = line["chain"]
    assert len(chain) == CHAIN_LINK_MAX
    assert line["omitted_link_count"] == member_count + 1 - CHAIN_LINK_MAX
    assert chain[1]["member_index"] == 0 and "same_as_link" not in chain[1] and chain[1]["frames"]
    assert [(link["member_index"], link["same_as_link"]) for link in chain[2:]] == [
        (index, 1) for index in range(1, CHAIN_LINK_MAX - 1)
    ]
    record = _the_fault_record(caplog)
    assert f"[member {CHAIN_LINK_MAX - 2}] ValueError (same as link 1)" in record
    assert f"({member_count + 1 - CHAIN_LINK_MAX} further chain links omitted" in record
    assert GROUP_CANARY.encode("utf-8") in _written(database.parent)
    assert GROUP_CANARY in _server_log(caplog)
