"""The API key and the CA bundle reach the search servers through every entry point, and a refused key has its notice.

The MCP server and the owner process are real ones here; the installer is asked for the connection it embeds with. The
Hermes entry has its own file (``tests/lnhermes/test_search_auth_entry.py``).
"""

from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

from direct_owner_stage import Server, owner_stage
from lncontext.search.endpoint_connection import EndpointConnection
from lncontext.search.region_embedder import EmbeddingAuthError
from lncontext.store.store_qualification import STORE_FILE_NAME
from lncontextservice.access.project_registry import ProjectRegistry
from lncontextservice.access.project_registry_file import MODE_DIRECT, RegistryEntry
from lncontextservice.installer import index_form_step
from lncontextservice.installer.index_form_step import HeldStore, index_form_outcomes, product_held_stores
from lncontextservice.surface.mcp_server import main
from lncontextservice.surface.server_environment import ENV_PROFILE_HOME, usage_text
from lninstallbase.install_outcome import STATE_FAILED
from search_auth_stage import TEST_CA, search_server

KEY = "test-key-7f3a"
VARIABLE = "SEARCH_TEST_API_KEY"


def _settings(profile: Path, **values: Any) -> str:
    profile.mkdir(parents=True, exist_ok=True)
    path = profile / "search_settings.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    return str(path)


def _notices(answer: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    assert answer["ok"], answer
    return {one["kind_tag"]: one for one in answer["result"].get("notices", [])}


@pytest.mark.environment("posix", reason="the owner processes are found and ended by ps and SIGTERM")
def test_the_mcp_server_and_its_owner_search_with_the_key_and_say_when_it_is_refused(tmp_path: Path) -> None:
    key_file = tmp_path / "rerank_key"
    key_file.write_text(KEY + "\n", encoding="utf-8")
    with search_server(("Authorization", f"Bearer {KEY}"), tls=True) as server, owner_stage() as stage:
        place = _settings(stage.base / "profile", embed_host=server.url, embed_api_key_env=VARIABLE,
                          embed_ca_bundle=TEST_CA, rerank_host=server.url, rerank_api_key_file=str(key_file),
                          rerank_ca_bundle=TEST_CA)
        stage.environment[VARIABLE] = KEY
        session = Server(stage, "session")
        try:
            session.initialize()
            for label in ("first", "second"):
                session.write_generation(label)
            found = session.tool("retrieve_nodes", {"query_text": "first generation"})
            assert found["result"]["reranked_flag"] is True, found
            assert not {"lexical_fallback", "reranker_unavailable"} & set(_notices(found))
            assert {path for path, _ in server.seen} == {"/api/embed", "/classify"}

            # The reranker's key file is emptied: search goes on, and the notice says which file.
            key_file.write_text("", encoding="utf-8")
            unranked = session.tool("retrieve_nodes", {"query_text": "second generation"})
            notice = _notices(unranked)["reranker_unavailable"]
            assert notice["reason_tag"] == "reranker_auth_failed"
            assert str(key_file) in notice["notice_text"] and place in notice["notice_text"]

            # The server stops taking the key: words answer, and the notice says where to look.
            server.expected = ("Authorization", "Bearer renewed")
            refused = session.tool("retrieve_nodes", {"query_text": "a query not embedded before"})
            assert "embedder_auth_failed" in json.dumps(refused)
            notice = _notices(refused)["lexical_fallback"]
            assert notice["reason_tag"] == "embedder_auth_failed" and notice["severity_tag"] == "warning"
            for named in (server.url, "401", place, "embed_api_key_env"):
                assert named in notice["notice_text"], notice
            assert KEY not in json.dumps([found, unranked, refused])
        finally:
            session.end()
        written = [path for path in stage.base.rglob("*") if path.is_file()]
        assert written and [str(path) for path in written if KEY.encode() in path.read_bytes()] == []


def _fallback(answer: Any) -> Optional[Dict[str, Any]]:
    """The lexical_fallback notice wherever the answer carries it (a draft's stands inside its similarity report)."""
    if isinstance(answer, dict):
        if answer.get("kind_tag") == "lexical_fallback":
            return answer
        answer = list(answer.values())
    if isinstance(answer, list):
        return next((found for found in map(_fallback, answer) if found is not None), None)
    return None


@pytest.mark.environment("posix", reason="the owner processes are found and ended by ps and SIGTERM")
def test_search_goes_on_by_words_while_the_embed_key_or_bundle_is_unusable_and_recovers(tmp_path: Path) -> None:
    key_file = tmp_path / "embed_key"
    key_file.write_text(KEY, encoding="utf-8")
    with search_server(("Authorization", f"Bearer {KEY}"), tls=True) as server, owner_stage() as stage:
        settings = {"embed_host": server.url, "embed_api_key_file": str(key_file), "embed_ca_bundle": TEST_CA}
        place = _settings(stage.base / "profile", **settings)
        session = Server(stage, "session")
        asked = 0

        def search_and_draft(reason: Optional[str]) -> str:
            """Both tools answer, by words with *reason* or, with ``None``, from the embedding server; the notices' text."""
            nonlocal asked
            asked += 1  # texts not embedded before, so the vector cache answers none of them
            before = len(server.seen)
            found = session.tool("retrieve_nodes", {"query_text": f"standing generation {asked}"})
            draft = session.tool("create_draft", {"summary_text": f"standing {asked}", "body_text": f"draft {asked}",
                                                  "stage_name": "generation", "parent_no": 0})
            assert found["ok"] and draft["ok"], (found, draft)
            assert found["result"]["node_nos"] == [standing], found
            notices = [_fallback(found), _fallback(draft)]
            assert [one and one["reason_tag"] for one in notices] == [reason, reason], (found, draft)
            assert (len(server.seen) == before) == (reason is not None)
            dropped = session.tool("discard_draft", {"draft_no": draft["result"]["draft_no"], "reason_text": "test"})
            assert dropped["ok"], dropped
            return json.dumps(notices)

        try:
            session.initialize()
            standing = session.write_generation("standing")
            search_and_draft(None)
            owners = stage.owners()

            key_file.unlink()
            said = search_and_draft("embedder_auth_failed")
            assert str(key_file) in said and "embed_api_key_file" in said and place in said
            key_file.write_text(KEY, encoding="utf-8")
            search_and_draft(None)

            _settings(stage.base / "profile", **{**settings, "embed_ca_bundle": str(tmp_path / "none.pem")})
            search_and_draft("embedder_down")
            _settings(stage.base / "profile", **settings)
            search_and_draft(None)
            assert len(owners) == 1 and stage.owners() == owners  # one owner process went through all of it
        finally:
            session.end()


def test_the_mcp_server_does_not_start_without_the_named_variable(tmp_path: Path,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    place = _settings(tmp_path / "profile", embed_host="http://127.0.0.1:1", embed_api_key_env=VARIABLE)
    monkeypatch.setenv(ENV_PROFILE_HOME, str(tmp_path / "profile"))
    monkeypatch.delenv(VARIABLE, raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError) as refused:
        main([])
    assert "embed_api_key_env" in str(refused.value) and place in str(refused.value)
    assert VARIABLE not in str(refused.value)
    # With the variable it starts and answers (there is no store here, so nothing is embedded).
    monkeypatch.setenv(VARIABLE, KEY)
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'))
    said = io.StringIO()
    monkeypatch.setattr(sys, "stdout", said)
    main([])
    assert "result" in json.loads(said.getvalue())


def test_the_help_names_every_key() -> None:
    printed = usage_text()
    for prefix in ("embed", "rerank"):
        for name in ("api_key_env", "api_key_file", "api_key_header", "ca_bundle"):
            assert f"{prefix}_{name}" in printed
    assert "embedder_auth_failed" in printed and "reranker_auth_failed" in printed


# ------------------------------------------------------------------ the installer


def test_the_installer_embeds_with_the_connection_and_prune_index_needs_no_key(tmp_path: Path) -> None:
    store = tmp_path / "project" / ".ln_context"
    store.mkdir(parents=True)
    registry = tmp_path / "registry"
    registry.mkdir()
    ProjectRegistry(registry).replace_entries([
        RegistryEntry("a" * 32, MODE_DIRECT, "one", time.time(), str(store.parent), store_directory=str(store))])
    place = _settings(tmp_path / "profile", embed_host="http://127.0.0.1:1", embed_api_key_env=VARIABLE)
    environ = {ENV_PROFILE_HOME: str(tmp_path / "profile")}
    # What prune-index reads: the stores, with no key at hand.
    (held,) = product_held_stores(environ, tmp_path, registry)
    assert held.directory == store.resolve()
    with pytest.raises(EmbeddingAuthError, match="embed_api_key_env"):
        held.embed_endpoint()

    class Run:
        pass

    run = Run()
    run.environ, run.home, run.registry_directory = environ, tmp_path, registry  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="embed_api_key_env"):
        index_form_step._product_stores(run)  # type: ignore[arg-type]
    environ[VARIABLE] = KEY
    (held,) = index_form_step._product_stores(run)  # type: ignore[arg-type]
    assert held.embed_endpoint() == EndpointConnection("http://127.0.0.1:1", KEY, config_source=place)
    assert KEY not in repr(held.embed_endpoint())


def test_a_refused_key_is_its_own_failed_line_of_the_index_form_step(tmp_path: Path) -> None:
    directory = tmp_path / ".ln_context"
    directory.mkdir()
    (directory / STORE_FILE_NAME).write_bytes(b"")

    def refused(store: HeldStore) -> Any:
        raise EmbeddingAuthError("the embedding server at http://h refused the API key (HTTP 401).")

    (outcome,) = index_form_outcomes([HeldStore(directory, "http://h", "registry one")], refused)
    assert outcome.state == STATE_FAILED and "refused the credentials" in outcome.why
    assert "HTTP 401" in outcome.cause and "embed_api_key_env" in outcome.action
