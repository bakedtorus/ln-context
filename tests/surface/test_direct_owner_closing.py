"""리뷰 증거 — 닫히는 소유자의 문맥, 전송층의 draining.

* 소유자가 닫히는 동안 끝난 ``context_open`` 의 문맥은 등록되지 않고 그 자리에서 닫힌다. 닫기가 돌아오면 문맥도
  진행 중인 호출도 0이다.
* 클라이언트는 서비스의 ``owner_closing`` 답과 같이 전송층의 ``OwnerRefused('draining')`` 도 기다려 다시 묻고, 필요하면
  새 소유자를 띄운다. 업무 호출의 «닿았을 수 있음»은 다시 보내지 않는다(기존 시험이 지킨다).
"""

from __future__ import annotations

import threading
from typing import Any, Dict, List

from test_direct_owner_boundary import (
    OPENED,
    REQUEST,
    _ClientTransport,
    _Conversation,
    _Launcher,
    _owner,
    _session,
)

from lncontextservice.access.direct_owner_service import (
    DOOR_CONTEXT_OPEN,
    DOOR_RPC,
    DOOR_STATUS,
    REASON_OWNER_CLOSING,
    ContextRequest,
)
from lncontextservice.access.local_owner_ipc import OwnerRefused


# ----------------------------------------------------------------


def test_a_context_opened_while_the_owner_closes_is_closed_and_none_is_left() -> None:
    owner, transport, conversations, _ = _owner()
    release = threading.Event()
    entered = threading.Event()
    late = _Conversation()

    def slow_open(context_id: str, request: ContextRequest) -> _Conversation:
        entered.set()
        release.wait(10)
        conversations.opened[context_id] = late
        return late

    conversations.open = slow_open  # type: ignore[method-assign]
    answers: List[Dict[str, Any]] = []
    opener = threading.Thread(target=lambda: answers.append(transport.handlers[DOOR_CONTEXT_OPEN](REQUEST.payload())))
    opener.start()
    assert entered.wait(10)
    closer = threading.Thread(target=owner._close)
    closer.start()
    release.set()
    opener.join(10)
    closer.join(10)
    assert answers and answers[0].get("refused") == REASON_OWNER_CLOSING, answers
    assert late.closed is True, "the conversation opened while the owner closed was closed"
    status = transport.handlers[DOOR_STATUS]({})
    assert (status["contexts"], status["in_flight"], status["closing"]) == (0, 0, True)


# ----------------------------------------------------------------


def test_a_transport_draining_refusal_is_waited_out_like_a_closing_owner() -> None:
    draining = OwnerRefused("draining", "the service is draining; send again after it restarts")
    transport = _ClientTransport({DOOR_CONTEXT_OPEN: [draining, draining, OPENED]})
    launcher = _Launcher()
    session = _session(transport, launcher)
    assert session.open() == "ctx-1"
    assert [door for door, _ in transport.calls] == [DOOR_CONTEXT_OPEN] * 3
    assert launcher.launched == ["/store/store.sqlite3"], "a draining owner is replaced as a closing one is"


def test_a_draining_refusal_of_a_message_reopens_the_context_and_sends_it_there() -> None:
    draining = OwnerRefused("draining", "the service is draining; send again after it restarts")
    second = dict(OPENED, context_id="ctx-2")
    answer = {"answer": {"jsonrpc": "2.0", "id": 1, "result": {}}, "notifications": []}
    transport = _ClientTransport({DOOR_CONTEXT_OPEN: [OPENED, draining, second], DOOR_RPC: [draining, answer]})
    session = _session(transport, _Launcher())
    reply, _ = session.forward({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert reply == answer["answer"]
    rpc_contexts = [payload["context_id"] for door, payload in transport.calls if door == DOOR_RPC]
    assert rpc_contexts == ["ctx-1", "ctx-2"], "a draining refusal reached no handler, so it is sent once more"

