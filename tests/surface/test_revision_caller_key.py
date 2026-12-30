"""판의 호출자 칸 — 판을 쓰는 문이 귀속된 호출자 key 를 ``author_text`` 와 따로 남긴다.

과녁:

- Claude 부모·서브에이전트 — 훅이 적고 서버가 찾은 호출자 key 가 확정 판과 재분류 판에
  각자 남는다. ``author_text`` 를 아무렇게나 적어도 ``caller_key`` 는 귀속된 key 다.
- Codex 부모·자식 — 귀속 seam(:func:`~lncontextservice.surface.call_attribution.attributed_as`)
  을 직접 세워 민다(Codex ``_meta`` 해소는 설계 몫). op 은 라이터 스레드에서
  돌므로, 칸이 차 있다는 것이 곧 요청 스레드에서 읽어 넘겼다는 증거다.
- 귀속 미상 — ``caller_unattributed`` 가 실린 Claude 호출과 조용히 연결의 세션으로 떨어지는
  호출의 판은 비어 있다(연결의 세션으로 채우지 않는다). 루트 판도 비어 있다.
- ``get_node_revision`` 이 두 칸을 따로 답한다.
"""

from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path
from typing import Any, ContextManager, Dict, Iterator, Optional

import pytest
from surface_stage import CONCEPT, STRUCTURE, SurfaceStage


from lncontextservice.hooks import post_tool_dispatch, reminder_hook
from lncontext.interface_text import NOTICE_CALLER_UNATTRIBUTED, ROOT_NODE_NO
from lncontextservice.surface.call_attribution import (
    TOOL_USE_META_KEY,
    CallerResolution,
    attributed_as,
)
from lncontextservice.surface.mcp_server import McpServer, build_conversation_server, direct_attribution


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


@pytest.fixture()
def stage(project: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(project / ".ln_context" / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


class Caller:
    """호출 하나를 부르는 쪽 — Claude 는 훅 기록, Codex 는 귀속 seam 을 직접 세운다."""

    def __init__(
        self, project: Path, server: McpServer, *, session: str = "", agent: str = "",
        attributed: str = "",
    ) -> None:
        self._project = project
        self._server = server
        self._session = session
        self._agent = agent
        self._attributed = attributed
        self._uses = 0

    def call(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        params: Dict[str, Any] = {"name": name, "arguments": arguments}
        if self._session:
            self._uses += 1
            tool_use = f"{self._session}-{self._agent}-{self._uses}"
            payload: Dict[str, Any] = {
                "hook_event_name": "PreToolUse", "cwd": str(self._project),
                "session_id": self._session, "tool_name": f"mcp__ln-context__{name}",
                "tool_input": {}, "tool_use_id": tool_use,
            }
            if self._agent:
                payload["agent_id"] = self._agent
            assert reminder_hook.main("claude", json.dumps(payload)) == 0
            params["_meta"] = {TOOL_USE_META_KEY: tool_use}
        scope: ContextManager[None] = (
            attributed_as(CallerResolution(caller_key=self._attributed))
            if self._attributed else nullcontext()
        )
        with scope:
            answered = self._server.handle(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
            )
        assert answered is not None
        response = json.loads(answered["result"]["content"][0]["text"])
        assert isinstance(response, dict)
        return response

    def commit(self, stage: SurfaceStage, summary: str, author: Optional[str]) -> int:
        # 판의 호출자 칸만 재는 node 는 뿌리 아래 idea 다 — concept 의 초안은 그 전용 문으로만 열린다.
        parent = ROOT_NODE_NO
        draft: Dict[str, Any] = {
            "summary_text": summary, "body_text": f"{summary}의 본문",
            "stage_name": "idea", "parent_no": parent,
        }
        if author is not None:
            draft["author_text"] = author
        declared = self.call("declare_roles", {"role_names": ["designer"]})
        assert declared["ok"], declared
        drafted = self.call("create_draft", draft)
        assert drafted["ok"], drafted
        commit: Dict[str, Any] = {
            "draft_no": drafted["result"]["draft_no"], "parent_no": parent,
        }
        if author is not None:
            commit["author_text"] = author
        committed = self.call("commit_draft", commit)
        assert committed["ok"], committed
        number = committed["result"]["node_no"]
        assert isinstance(number, int)
        return number

    def retag(self, node_no: int, summary: str, new_parent: int, author: Optional[str]) -> int:
        arguments: Dict[str, Any] = {
            "node_no": node_no, "new_parent_no": new_parent,
            "expected_body_text": f"{summary}의 본문", "new_stage_name": STRUCTURE,
            "reason_text": "구조설계였다",
        }
        if author is not None:
            arguments["author_text"] = author
        moved = self.call("move_leaf_to_other_stage", arguments)
        assert moved["ok"], moved
        assert moved["result"]["stage_changed_flag"] is True
        ordinal = moved["result"]["retag_ordinal"]
        assert isinstance(ordinal, int)
        return ordinal

    def revision(self, node_no: int, ordinal: int) -> Dict[str, Any]:
        answered = self.call(
            "get_node_revision", {"node_no": node_no, "revision_ordinal": ordinal},
        )
        assert answered["ok"], answered
        result = answered["result"]
        assert isinstance(result, dict)
        return result


def _bind(project: Path, session: str, server: McpServer, host: str = "claude") -> None:
    answered = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "get_subtree", "arguments": {}}})
    assert answered is not None
    assert post_tool_dispatch.dispatch(host, json.dumps({
        "hook_event_name": "PostToolUse", "cwd": str(project), "session_id": session,
        "tool_name": "mcp__ln-context__get_subtree", "tool_input": {},
        "tool_response": answered["result"], "tool_use_id": f"bind-{session}",
    })) == 0


def _direct(stage: SurfaceStage, context: str) -> McpServer:
    return build_conversation_server(
        stage.assembly, context, attribution=direct_attribution(stage.assembly, context),
    )


def _written_by(caller: Caller, stage: SurfaceStage, summary: str, author: Optional[str],
                anchor: int) -> Dict[str, Dict[str, Any]]:
    """확정 판과 재분류 판 — 같은 호출자가 둘 다 쓴다."""
    node = caller.commit(stage, summary, author)
    ordinal = caller.retag(node, summary, anchor, author)
    return {"add": caller.revision(node, 1), "retag": caller.revision(node, ordinal)}


# ------------------------------------------------------------ Claude


def test_claude_parent_and_subagent_revisions_carry_their_own_caller(
    project: Path, stage: SurfaceStage,
) -> None:
    server = _direct(stage, "ctx-claude")
    _bind(project, "sess-a", server)
    anchor = stage.number_of("구조의 자리", CONCEPT)
    parent = Caller(project, server, session="sess-a")
    child = Caller(project, server, session="sess-a", agent="ag-1")

    mine = _written_by(parent, stage, "부모의 컨셉", "Writer", anchor)
    # 서브에이전트가 부모의 이름을 author_text 로 적어도 칸은 귀속된 key 다.
    theirs = _written_by(child, stage, "자식의 컨셉", "Writer", anchor)

    for verb in ("add", "retag"):
        assert mine[verb]["verb_tag"] == verb
        assert mine[verb]["caller_key"] == "claude:sess-a"
        assert theirs[verb]["caller_key"] == "claude:sess-a/agent:ag-1"
        assert mine[verb]["author_text"] == theirs[verb]["author_text"] == "Writer"


def test_author_text_is_free_while_caller_key_is_the_attributed_key(
    project: Path, stage: SurfaceStage,
) -> None:
    server = _direct(stage, "ctx-claude")
    _bind(project, "sess-a", server)
    anchor = stage.number_of("구조의 자리", CONCEPT)
    caller = Caller(project, server, session="sess-a")

    claimed = _written_by(caller, stage, "다른 이름", "codex:someone-else/agent:x", anchor)
    silent = _written_by(caller, stage, "이름 없음", None, anchor)

    for verb in ("add", "retag"):
        assert claimed[verb]["author_text"] == "codex:someone-else/agent:x"
        assert claimed[verb]["caller_key"] == "claude:sess-a"
        assert silent[verb]["author_text"] is None
        assert silent[verb]["caller_key"] == "claude:sess-a"


# ------------------------------------------------------------ Codex(seam 직접)


def test_codex_parent_and_child_revisions_carry_their_own_caller(stage: SurfaceStage) -> None:
    # 귀속 seam 이 없는 서버 — 호출자는 시험이 세운 ContextVar 하나뿐이다.
    server = build_conversation_server(stage.assembly, "ctx-codex")
    anchor = stage.number_of("구조의 자리", CONCEPT)
    parent = Caller(Path("."), server, attributed="codex:thread-1")
    child = Caller(Path("."), server, attributed="codex:thread-1/agent:thread-2")

    mine = _written_by(parent, stage, "Codex 부모의 컨셉", "Codex", anchor)
    theirs = _written_by(child, stage, "Codex 자식의 컨셉", "Codex", anchor)

    for verb in ("add", "retag"):
        assert mine[verb]["caller_key"] == "codex:thread-1"
        assert theirs[verb]["caller_key"] == "codex:thread-1/agent:thread-2"


# ------------------------------------------------------------ 귀속 미상


def test_an_unattributed_claude_call_leaves_the_caller_empty(
    project: Path, stage: SurfaceStage,
) -> None:
    server = _direct(stage, "ctx-claude")
    _bind(project, "sess-a", server)
    anchor = stage.number_of("구조의 자리", CONCEPT)
    # 훅 기록 없이 부른다 — 연결은 claude:sess-a 에 결속돼 있지만 그 세션으로 채우지 않는다.
    caller = Caller(project, server)
    assert caller.call("declare_roles", {"role_names": ["designer"]})["ok"]
    drafted = caller.call("create_draft", {
        "summary_text": "귀속 미상", "body_text": "귀속 미상의 본문",
        "stage_name": "idea", "parent_no": ROOT_NODE_NO,
    })
    assert [one["kind_tag"] for one in drafted.get("notices", ())
            if one["kind_tag"] == NOTICE_CALLER_UNATTRIBUTED] == [NOTICE_CALLER_UNATTRIBUTED]
    committed = caller.call("commit_draft", {
        "draft_no": drafted["result"]["draft_no"], "parent_no": ROOT_NODE_NO,
    })
    assert committed["ok"], committed
    assert any(one["kind_tag"] == NOTICE_CALLER_UNATTRIBUTED
               for one in committed.get("notices", ()))
    node = committed["result"]["node_no"]
    ordinal = caller.retag(node, "귀속 미상", anchor, "Writer")

    assert caller.revision(node, 1)["caller_key"] is None
    assert caller.revision(node, ordinal)["caller_key"] is None


def test_a_silent_connection_fallback_leaves_the_caller_empty(
    project: Path, stage: SurfaceStage,
) -> None:
    """오늘의 Codex 연결 — 조용히 결속된 세션이 답하지만 판에는 그 세션을 적지 않는다."""
    server = _direct(stage, "ctx-codex")
    _bind(project, "codex-sess", server, host="codex")
    caller = Caller(project, server)
    node = caller.commit(stage, "결속만 있는 호출", "Codex")
    assert caller.revision(node, 1)["caller_key"] is None


def test_the_root_revision_has_no_caller(stage: SurfaceStage) -> None:
    server = build_conversation_server(stage.assembly, "ctx-root")
    caller = Caller(Path("."), server, attributed="claude:sess-a")
    root = caller.revision(0, 1)
    assert root["caller_key"] is None
    assert "author_text" in root
