"""Direct 자식 종료의 실 프로세스 왕복 — MCP 서버 프로세스 ⊥ 훅 프로세스.

direct MCP 서버 한 프로세스(``python -m lncontextservice.surface.mcp_server``)에서 부모·자식·
형제가 각자 본문을 보고(열람 장부), 역할을 세우고(쓰기 집합), 노드를 쓴다(written_nos).
그다음 **별도 훅 프로세스**가 정확한 자식의 SubagentStop 을 처리한다. 과녁:

- 다음 MCP 조회에서 그 자식은 본 본문을 전문으로 다시 받고, 같은 종료로 두 번 비우지
  않는다(다음 조회는 다시 생략된다).
- 부모와 형제의 열람·역할·written_nos 는 그대로다.
- 자식의 쓰기 집합과 written_nos 는 지워진다(파일 상태 삭제는 훅의 몫).

호스트 둘을 같은 무대로 돈다 — Claude(PreToolUse 훅이 귀속을 적는다)와 Codex(서버가
요청 ``_meta`` 로 정한다 · 설계 실 ``_meta``). 임베딩은 이 시험이 띄운 127.0.0.1
의 결정적 가짜 ollama 가 답하고, 두 프로세스의 HOME·프로필·캐시·실행 영역은 임시
디렉터리다 — 사용자의 실 저장소·자격·프로필에 닿지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import pytest
from codex_meta_material import recorded_codex_meta
from concept_sentence import concept_verb_parts

from lncontext.body.corpus_assembly import MEASURED_DIMENSION
from lncontextservice.surface.session_state import SessionKey, SessionStateFile
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontext.store.store_qualification import (
    LOCAL_STORE_MARKER_NAME,
    STORE_FILE_NAME,
    marker_document_text,
)
from direct_owner_stage import short_runtime_home
from search_settings_stage import stand_search_settings

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
QUERY = "lighthouse keeper ledger of tides"
# 이 시험의 과녁은 본문 장부라 후보 문턱(제품 기본 0.7)을 연다 — 낱말 가방 코사인은 측정된 모델의 것이 아니다.
RETRIEVE = {"query_text": QUERY, "candidate_cosine_floor": -1}
CHILD_TYPE = "general-purpose"


def _vector(text: str) -> List[float]:
    vector = [0.0] * MEASURED_DIMENSION
    for word in text[:900].split():
        vector[int(hashlib.sha256(word.encode("utf-8")).hexdigest()[:8], 16) % MEASURED_DIMENSION] += 1.0
    if not any(vector):
        vector[0] = 1.0
    return vector


class _FakeOllama(BaseHTTPRequestHandler):
    """``/api/embed`` 하나 — 낱말 가방 벡터를 결정적으로 답한다."""

    def do_POST(self) -> None:  # noqa: N802 — http.server 의 이름
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
        self._answer({"model": body["model"], "embeddings": [_vector(one) for one in texts]})

    def do_GET(self) -> None:  # noqa: N802
        self._answer({"models": []})

    def _answer(self, document: Dict[str, Any]) -> None:
        raw = json.dumps(document).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *arguments: Any) -> None:
        del arguments


@pytest.fixture()
def embed_host() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeOllama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


class _Host:
    """한 호스트의 무대 — 실 MCP 서버 프로세스 하나와 훅 프로세스들."""

    def __init__(self, host: str, root: Path, environment: Dict[str, str]) -> None:
        self.host = host
        self.root = root
        self.environment = environment
        self.codex = recorded_codex_meta()
        self.session = self.codex.session if host == "codex" else "claude-session-5170"
        self._ids = 0
        self._uses = 0
        self.process = subprocess.Popen(
            [sys.executable, "-m", "lncontextservice.surface.mcp_server"],
            cwd=root, env=environment, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=(root / "server.log").open("w", encoding="utf-8"), encoding="utf-8")
        answered = self._rpc("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "subagent-stop-roundtrip", "version": "0"},
        })
        assert answered["result"]["serverInfo"]["name"] == "ln_context", answered
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    # -------------------------------------------------------------- 호출자

    def key(self, agent: Optional[str]) -> str:
        if self.host == "codex":
            return f"codex:{self.session}" + (f"/agent:{agent}" if agent else "")
        return f"claude:{self.session}" + (f"/agent:{agent}" if agent else "")

    def agent(self, name: str) -> str:
        """그 이름의 하위 에이전트 id — Codex 의 자식은 probe 의 실 threadId 다."""
        if self.host == "codex" and name == "child":
            return self.codex.child_thread
        return f"{name}-5170"

    # -------------------------------------------------------------- 왕복

    def call(self, tool: str, arguments: Dict[str, Any], agent: Optional[str] = None) -> Dict[str, Any]:
        """호스트가 하는 그대로 — (Claude) PreToolUse 훅 → tools/call → PostToolUse 훅."""
        self._uses += 1
        use = f"toolu_5170_{self._uses}"
        meta: Dict[str, Any]
        if self.host == "claude":
            pre = {"hook_event_name": "PreToolUse", "session_id": self.session,
                   "tool_name": f"mcp__ln-context__{tool}", "tool_input": arguments,
                   "tool_use_id": use}
            if agent:
                pre["agent_id"] = agent
            self.hook("lncontextservice.hooks.claude_reminder", pre)
            meta = {"claudecode/toolUseId": use}
        else:
            meta = self.codex.child_meta() if agent else self.codex.parent_meta()
            meta["threadId"] = agent or self.session
            meta["callId"] = use
        answered = self._rpc("tools/call", {"name": tool, "arguments": arguments, "_meta": meta})
        result = answered["result"]
        post: Dict[str, Any] = {
            "hook_event_name": "PostToolUse", "session_id": self.session,
            "tool_name": f"mcp__ln-context__{tool}", "tool_input": arguments,
            "tool_use_id": use,
            "tool_response": result["content"] if self.host == "claude"
            else result["content"][0]["text"],
        }
        if agent:
            post["agent_id"] = agent
        self.hook(f"lncontextservice.hooks.{self.host}_post_tool_use", post)
        surface = json.loads(result["content"][0]["text"])
        assert surface["ok"], surface
        return surface

    def stop_subagent(self, agent: str) -> None:
        self.hook(f"lncontextservice.hooks.{self.host}_reminder", {
            "hook_event_name": "SubagentStop", "session_id": self.session,
            "agent_id": agent, "agent_type": CHILD_TYPE,
        })

    def hook(self, module: str, payload: Dict[str, Any]) -> None:
        document = {"cwd": str(self.root), **payload}
        finished = subprocess.run(
            [sys.executable, "-m", module], input=json.dumps(document), cwd=self.root,
            env=self.environment, text=True, capture_output=True, timeout=60, encoding="utf-8")
        assert finished.returncode == 0, finished.stderr

    def close(self) -> None:
        if self.process.stdin is not None:
            self.process.stdin.close()
        self.process.wait(timeout=60)

    def _rpc(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        self._ids += 1
        self._send({"jsonrpc": "2.0", "id": self._ids, "method": method, "params": params})
        assert self.process.stdout is not None
        for _ in range(1000):
            line = self.process.stdout.readline()
            assert line, (self.root / "server.log").read_text(encoding="utf-8")
            message = json.loads(line)
            if message.get("id") == self._ids:
                return message
        raise AssertionError(f"no answer to {method} in 1000 messages")

    def _send(self, message: Dict[str, Any]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()


@pytest.fixture(params=["claude", "codex"])
def host(request: pytest.FixtureRequest, tmp_path: Path, embed_host: str) -> Iterator[_Host]:
    root = tmp_path / "project"
    store = root / STORE_DIRECTORY_NAME
    store.mkdir(parents=True)
    (store / LOCAL_STORE_MARKER_NAME).write_text(marker_document_text(), encoding="utf-8")
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("LN_CONTEXT")}
    for name in ("home", "profile", "cache"):
        (tmp_path / name).mkdir()
    # The server reads its embedding address from search_settings.json in its profile home.
    stand_search_settings(tmp_path / "profile", embed_host)
    # The store owner's socket stands under the runtime home, which has to stay short.
    with short_runtime_home() as runtime:
        environment.update({
            "PYTHONPATH": str(SOURCE_ROOT),
            "HOME": str(tmp_path / "home"),
            "LN_CONTEXT_PROFILE_HOME": str(tmp_path / "profile"),
            "LN_CONTEXT_CACHE_HOME": str(tmp_path / "cache"),
            "LN_CONTEXT_RUNTIME_HOME": str(runtime),
        })
        built = _Host(request.param, root, environment)
        try:
            yield built
        finally:
            built.close()


def _write(host: _Host, summary: str, stage: str, parent: int, agent: Optional[str]) -> int:
    drafted = host.call("create_draft", {
        "summary_text": summary, "body_text": f"{summary} — {QUERY}",
        "stage_name": stage, "parent_no": parent,
    }, agent)
    committed = host.call("commit_draft", {
        **drafted["result"]["commit_calls"]["commit_draft"]["arguments"],
    }, agent)
    return int(committed["result"]["node_no"])


def _write_noun(host: _Host, term: str, agent: Optional[str]) -> int:
    """명사 하나 — 그 전용 문으로 세운다."""
    drafted = host.call("create_noun_draft", {
        "parent_no": 0, "term_text": term, "number_tag": "singular", "definition_text": f"{term} — {QUERY}",
    }, agent)
    committed = host.call("commit_draft", {**drafted["result"]["commit_calls"]["commit_draft"]["arguments"]}, agent)
    return int(committed["result"]["node_no"])


def _write_concept(host: _Host, summary: str, subject: int, parent: int, agent: Optional[str]) -> int:
    """concept 하나 — concept 의 초안은 그 전용 문으로 연다."""
    drafted = host.call("create_concept_draft", {
        "subject_noun_nos": [subject], **concept_verb_parts(summary),
        "source_text": "시험 결정", "reason_text": f"{summary} — {QUERY}",
        "parent_no": parent,
    }, agent)
    committed = host.call("commit_draft", {**drafted["result"]["commit_calls"]["commit_draft"]["arguments"]}, agent)
    return int(committed["result"]["node_no"])


def _bodies(answer: Dict[str, Any]) -> List[int]:
    """전문으로 실린 본문의 번호 — 이미 건넨 것은 이 칸에 다시 서지 않는다."""
    return [hit["node_no"] for hit in answer["result"].get("similar_nodes", ())
            if hit.get("body_text")]


def test_the_hook_process_stop_clears_only_the_childs_shown_ledger_in_the_server_process(
    host: _Host,
) -> None:
    child, sibling = host.agent("child"), host.agent("sibling")
    callers = {"parent": None, "child": child, "sibling": sibling}
    host.call("get_subtree", {})  # 첫 응답으로 연결이 세션에 결속된다(PostToolUse 훅)
    # 실 서버 프로세스라 시험의 역할 잔손이 닿지 않는다 — 세대를 세우는 설계자로 선언한다.
    host.call("declare_roles", {"role_names": ["designer"]}, None)
    generation = _write(host, "generation of the stop roundtrip", "generation", 0, None)
    subject = _write_noun(host, "stop roundtrip", None)
    written: Dict[str, int] = {}
    for name, agent in callers.items():
        host.call("declare_roles", {"role_names": ["designer"]}, agent)
        written[name] = _write_concept(host, f"{name} concept", subject, generation, agent)

    for agent in callers.values():
        assert _bodies(host.call("retrieve_nodes", RETRIEVE, agent))
        assert _bodies(host.call("retrieve_nodes", RETRIEVE, agent)) == []

    state = SessionStateFile(host.root / STORE_DIRECTORY_NAME / "session_state.json")
    assert (host.root / STORE_DIRECTORY_NAME / STORE_FILE_NAME).is_file()
    for name, agent in callers.items():
        assert written[name] in state.written_nos_for(host.key(agent))

    host.stop_subagent(child)

    # 파일 상태 — 자식만 지워지고 부모·형제는 그대로다.
    assert state.written_nos_for(host.key(child)) == ()
    assert written["parent"] in state.written_nos(SessionKey(host.host, host.session))
    assert written["sibling"] in state.written_nos_for(host.key(sibling))
    assert state.termination_of(host.key(child)) is not None

    # 서버 메모리의 열람 장부 — 자식만 전문을 다시 받고, 같은 종료로 두 번 비우지 않는다.
    again = host.call("retrieve_nodes", RETRIEVE, child)
    assert set(_bodies(again)) >= set(written.values()), again
    assert _bodies(host.call("retrieve_nodes", RETRIEVE, child)) == []
    for agent in (None, sibling):
        assert _bodies(host.call("retrieve_nodes", RETRIEVE, agent)) == []

    # 역할 — 자식은 미정에서 다시 서고, 부모·형제의 역할은 그대로다.
    assert host.call("declare_roles", {"role_names": ["designer"]}, child)["result"]["changed_flag"] is True
    for agent in (None, sibling):
        assert host.call("declare_roles", {"role_names": ["designer"]}, agent)["result"]["changed_flag"] is False
