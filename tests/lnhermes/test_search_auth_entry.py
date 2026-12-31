"""Hermes opens a store with the API key and the CA bundle its plugin entry names, read again at every call."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List

import pytest
from host_stage import PLUGIN_KEY, agent_stub

from lncontext.search.endpoint_connection import EndpointConnection
from lncontext.search.region_embedder import EmbeddingAuthError
from lncontext.search.reranker_client import RerankerAuthError
from lnhermes import surface_registry
from lnsettings.layered_policy import LayeredPolicyError
from search_auth_stage import TEST_CA, search_server

KEY = "test-key-7f3a"
VARIABLE = "SEARCH_TEST_API_KEY"


def _entry(**values: Any) -> str:
    agent_stub().config = {"plugins": {"entries": {PLUGIN_KEY: values}}}
    return f"plugins.entries.{PLUGIN_KEY} in {agent_stub().config_path}"


class _Store:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def paths(self) -> tuple[str, str]:
        return str(self._directory / "store.sqlite3"), str(self._directory / "cache.sqlite3")


def test_hermes_opens_a_store_with_the_connection_of_its_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: List[Dict[str, Any]] = []
    monkeypatch.setattr(surface_registry.ServiceAssembly, "open", lambda **given: opened.append(given))
    monkeypatch.setenv(VARIABLE, KEY)
    with search_server(("X-API-Key", KEY), tls=True) as server:
        place = _entry(embed_host="https://embed.example", embed_api_key_env=VARIABLE, rerank_host=server.url,
                       rerank_api_key_env=VARIABLE, rerank_api_key_header="X-API-Key", rerank_ca_bundle=TEST_CA)
        surface_registry.open_surface(_Store(tmp_path))  # type: ignore[arg-type]
        (given,) = opened
        assert given["embed_host_of"]() == EndpointConnection("https://embed.example", KEY, config_source=place)
        assert given["reranker"].rerank("q", ["d"]) == [1.0]
        # An edited entry stands at the next call.
        _entry(embed_host="https://embed.example", rerank_host=server.url, rerank_api_key_env="ABSENT_" + VARIABLE)
        assert given["embed_host_of"]().api_key is None
        with pytest.raises(RerankerAuthError, match="rerank_api_key_env") as absent:
            given["reranker"].rerank("q", ["d"])
        assert VARIABLE not in str(absent.value)
        # A key that goes missing while the store is open is the embedder's own failure; a missing address is not.
        _entry(embed_host="https://embed.example", embed_api_key_env="ABSENT_" + VARIABLE)
        with pytest.raises(EmbeddingAuthError, match="embed_api_key_env") as gone:
            given["embed_host_of"]()
        assert place in str(gone.value) and VARIABLE not in str(gone.value)
        _entry()
        with pytest.raises(ValueError, match="embed_host is not set") as missing:
            given["embed_host_of"]()
        assert not isinstance(missing.value, EmbeddingAuthError)


def test_hermes_refuses_a_key_in_plain_text_and_a_missing_variable_naming_the_entry(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.delenv(VARIABLE, raising=False)
    place = _entry(embed_host="http://127.0.0.1:1", embed_api_key=KEY)
    with pytest.raises(LayeredPolicyError, match="embed_api_key is refused") as plain:
        surface_registry.open_surface(_Store(tmp_path))  # type: ignore[arg-type]
    assert "embed_api_key_env" in str(plain.value) and agent_stub().config_path in str(plain.value)
    assert _entry(embed_host="http://127.0.0.1:1", embed_api_key_env=VARIABLE) == place
    with pytest.raises(ValueError, match="embed_api_key_env") as absent:
        surface_registry.open_surface(_Store(tmp_path))  # type: ignore[arg-type]
    assert place in str(absent.value) and VARIABLE not in str(absent.value)
    _entry(embed_host="https://127.0.0.1:1", embed_ca_bundle="/nowhere/ca.pem")
    with pytest.raises(ValueError, match="/nowhere/ca.pem.*embed_ca_bundle"):
        surface_registry.open_surface(_Store(tmp_path))  # type: ignore[arg-type]
    assert KEY not in str(plain.value) + str(absent.value) + caplog.text
    assert list(tmp_path.iterdir()) == []
