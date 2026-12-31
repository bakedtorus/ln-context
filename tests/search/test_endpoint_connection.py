"""The connection of a search server: its key header, its masking, and the two transports that use it.

The servers are real loopback ones (``search_auth_stage``): they refuse a wrong key with 401 or 403 and show a
certificate a test CA signed.
"""

from __future__ import annotations

import logging
import traceback
import urllib.error
from pathlib import Path
from typing import Callable, List

import pytest

from lncontext.body.confrontation import EmbedderFailure
from lncontext.body.corpus_assembly import EMBED_CONTEXT_WINDOW_TOKENS, MEASURED_DIMENSION, HostFollowingEmbedTransport
from lncontext.body.corpus_reading import EMBEDDER_DOWN
from lncontext.search.endpoint_connection import EndpointConnection, as_connection, auth_headers
from lncontext.search.managed_embedding_runtime import (
    PID_FILE_NAME,
    ManagedEmbeddingRuntime,
    OllamaLauncher,
    read_runtime_status,
    recovering_embed_transport,
)
from lncontext.search.region_embedder import (
    EmbeddingAuthError,
    EmbeddingError,
    EmbeddingUnreachableError,
    RegionEmbedder,
    ollama_embed_transport,
)
from lncontext.search.reranker_client import (
    HostFollowingReranker,
    RerankerAuthError,
    RerankerFault,
    RerankerUnreachable,
    vllm_classify_transport,
)
from search_auth_stage import TEST_CA, UNRELATED_CA, search_server

KEY = "test-key-7f3a"
OTHER_KEY = "test-key-91bc"
BEARER = ("Authorization", f"Bearer {KEY}")
SOURCE = "/home/x/search_settings.json"


def _embed(connection: "EndpointConnection | str") -> List[List[float]]:
    return ollama_embed_transport(connection, EMBED_CONTEXT_WINDOW_TOKENS, timeout=10)("m", ["a"])


def _rerank(connection: "EndpointConnection | str") -> List[float]:
    return vllm_classify_transport(connection, timeout=10)("q", ["d"])


def _whole_text(raised: BaseException) -> str:
    """What a log with the traceback would show, the chained exceptions included."""
    return "".join(traceback.format_exception(raised))


# ------------------------------------------------------------------ the value


def test_the_key_goes_as_bearer_or_as_it_is_in_the_named_header() -> None:
    assert auth_headers(EndpointConnection("http://h")) == {}
    assert auth_headers(EndpointConnection("http://h", KEY)) == {"Authorization": f"Bearer {KEY}"}
    assert auth_headers(EndpointConnection("http://h", KEY, "X-API-Key")) == {"X-API-Key": KEY}


def test_repr_and_str_mask_the_key_and_equality_sees_it() -> None:
    connection = EndpointConnection("https://someone:word@h", KEY, "X-API-Key", TEST_CA, SOURCE)
    for said in (repr(connection), str(connection), f"{[connection]}"):
        assert KEY not in said and "word" not in said and "***" in said and SOURCE in said
    assert "api_key=None" in repr(EndpointConnection("http://h"))
    assert connection != EndpointConnection("https://someone:word@h", OTHER_KEY, "X-API-Key", TEST_CA, SOURCE)


@pytest.mark.parametrize("bad", ["", f"{KEY}\n", f"{KEY}\r\nX-Other: 1", f"{KEY}é", " "])
def test_a_key_no_header_can_carry_is_refused_without_being_repeated(bad: str) -> None:
    with pytest.raises(ValueError) as refused:
        EndpointConnection("http://h", bad, config_source=SOURCE)
    assert SOURCE in str(refused.value) and KEY not in _whole_text(refused.value)


def test_an_address_alone_is_a_connection_without_a_key() -> None:
    assert as_connection("http://h") == EndpointConnection("http://h")


# ------------------------------------------------------------- the transports


@pytest.mark.parametrize("header", [None, "X-API-Key"])
def test_both_transports_send_the_key_over_https_checked_with_the_bundle(header: str | None) -> None:
    expected = BEARER if header is None else (header, KEY)
    with search_server(expected, tls=True) as server:
        connection = EndpointConnection(server.url, KEY, header, TEST_CA, SOURCE)
        assert len(_embed(connection)[0]) == MEASURED_DIMENSION
        assert _rerank(connection) == [1.0]
        assert [path for path, _ in server.seen] == ["/api/embed", "/classify"]
        assert all(headers["Content-Type"] == "application/json" for _, headers in server.seen)
        assert all((headers["Authorization"] is None) == (header is not None) for _, headers in server.seen)


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize(("call", "error", "prefix"), [
    (_embed, EmbeddingAuthError, "embed"), (_rerank, RerankerAuthError, "rerank")], ids=["embed", "rerank"])
def test_refused_credentials_are_their_own_error_naming_what_to_check(
        call: Callable[[EndpointConnection], object], error: type, prefix: str, status: int,
        caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG), search_server(BEARER, refusal=status) as server:
        with pytest.raises(error) as refused:
            call(EndpointConnection(server.url, OTHER_KEY, None, None, SOURCE))
        said = str(refused.value)
        for named in (server.url, str(status), SOURCE, f"{prefix}_api_key_env", f"{prefix}_api_key_file"):
            assert named in said, said
        with pytest.raises(error, match="none is set"):
            call(EndpointConnection(server.url))
    assert OTHER_KEY not in _whole_text(refused.value) and OTHER_KEY not in caplog.text


def test_the_other_answers_keep_their_errors() -> None:
    with search_server(BEARER, refusal=404) as server, pytest.raises(EmbeddingError, match="ollama pull") as absent:
        _embed(server.url)
    assert not isinstance(absent.value, EmbeddingAuthError)
    with search_server(BEARER, refusal=500) as server:
        with pytest.raises(urllib.error.HTTPError):
            _embed(server.url)
        with pytest.raises(RerankerFault) as fault:
            _rerank(server.url)
    assert not isinstance(fault.value, RerankerAuthError)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_is_the_servers_failure_and_the_other_address_gets_no_request(status: int) -> None:
    with search_server() as other, search_server(BEARER) as first:
        first.redirect_to, first.redirect_status = other.url, status
        connection = EndpointConnection(first.url, KEY)
        embedder = RegionEmbedder("m", 1, ollama_embed_transport(connection, EMBED_CONTEXT_WINDOW_TOKENS, timeout=10))
        with pytest.raises(urllib.error.HTTPError) as embed:
            embedder.embed(["a"])
        embed.value.close()
        assert embed.value.code == status
        assert EmbedderFailure.of(embed.value).label == EMBEDDER_DOWN  # an OSError, which retrieve answers by words
        with pytest.raises(RerankerFault, match=f"HTTP {status}") as rerank:
            _rerank(connection)
        assert not isinstance(rerank.value, (RerankerAuthError, RerankerUnreachable))
        assert [path for path, _ in first.seen] == ["/api/embed", "/classify"]
        assert other.seen == []


def test_a_redirected_status_read_is_a_live_server_without_the_model() -> None:
    with search_server() as other, search_server() as first:
        first.redirect_to = other.url
        status = read_runtime_status(first.url, "m")
        assert (status.server_available_flag, status.model_available_flag) == (True, False)
        assert "HTTP 302" in status.detail_text
        assert [path for path, _ in first.seen] == ["/api/tags"] and other.seen == []


def test_a_status_read_redirected_to_a_malformed_address_is_a_live_server_too() -> None:
    with search_server() as server:
        server.redirect_to = "http://[bad"
        status = read_runtime_status(server.url, "m")
        assert (status.server_available_flag, status.model_available_flag) == (True, False)
        assert "HTTP 302" in status.detail_text
        assert [path for path, _ in server.seen] == ["/api/tags"]


def test_an_untrusted_certificate_is_unreachable_and_names_the_bundle_setting() -> None:
    with search_server(tls=True) as server:
        with pytest.raises(EmbeddingUnreachableError) as embed:
            _embed(EndpointConnection(server.url, config_source=SOURCE))
        assert "embed_ca_bundle" in str(embed.value) and SOURCE in str(embed.value)
        with pytest.raises(RerankerUnreachable) as rerank:
            _rerank(EndpointConnection(server.url, ca_bundle=UNRELATED_CA, config_source=SOURCE))
        assert UNRELATED_CA in str(rerank.value) and "rerank_ca_bundle" in str(rerank.value)


def test_an_unusable_bundle_names_the_file_and_the_setting(tmp_path: Path) -> None:
    missing = str(tmp_path / "none.pem")
    connection = EndpointConnection("https://h", ca_bundle=missing, config_source=SOURCE)
    # While it runs each is its server's own failure, which retrieve answers without that server.
    with pytest.raises(EmbeddingError) as embed:
        _embed(connection)
    assert not isinstance(embed.value, (EmbeddingAuthError, EmbeddingUnreachableError))
    with pytest.raises(RerankerFault) as rerank:
        _rerank(connection)
    assert all(missing in str(one.value) and SOURCE in str(one.value) for one in (embed, rerank))
    assert "embed_ca_bundle" in str(embed.value) and "rerank_ca_bundle" in str(rerank.value)


# ------------------------------------------------------------- the reload


def test_a_change_of_any_field_builds_the_transport_again(caplog: pytest.LogCaptureFixture) -> None:
    first = EndpointConnection("http://h", KEY)
    changes = [first, first, EndpointConnection("http://h", OTHER_KEY), EndpointConnection("http://h", OTHER_KEY, "X-K"),
               EndpointConnection("http://h", OTHER_KEY, "X-K", TEST_CA), EndpointConnection("http://g", OTHER_KEY)]
    built_embed: List[EndpointConnection] = []
    built_rerank: List[EndpointConnection] = []
    embed_now, rerank_now = iter(changes), iter(changes)

    def embed_of(connection: EndpointConnection):  # type: ignore[no-untyped-def]
        built_embed.append(connection)
        return lambda model, texts: [[1.0]]

    def rerank_of(connection: EndpointConnection):  # type: ignore[no-untyped-def]
        built_rerank.append(connection)
        return lambda query, documents: [1.0]

    embed = HostFollowingEmbedTransport(lambda: next(embed_now), embed_of)
    rerank = HostFollowingReranker(lambda: next(rerank_now), "absent", rerank_of)
    with caplog.at_level(logging.DEBUG):
        for _ in changes:
            embed("m", ["a"])
            rerank.rerank("q", ["d"])
    assert built_embed == built_rerank == changes[1:]
    assert embed.host() == rerank.host() == "http://g"
    assert KEY not in caplog.text and OTHER_KEY not in caplog.text and "credentials or CA bundle changed" in caplog.text


def test_an_embedder_that_cannot_be_built_does_not_fall_back_and_recovers(tmp_path: Path) -> None:
    with search_server() as server:
        good = EndpointConnection(server.url)
        now = {"connection": good}
        embed = HostFollowingEmbedTransport(
            lambda: now["connection"], lambda given: ollama_embed_transport(given, EMBED_CONTEXT_WINDOW_TOKENS))
        embed("m", ["a"])
        now["connection"] = EndpointConnection(server.url, ca_bundle=str(tmp_path / "none.pem"))
        for _ in range(2):
            with pytest.raises(EmbeddingError, match="none.pem"):
                embed("m", ["a"])
            assert embed.host() is None
        assert len(server.seen) == 1
        now["connection"] = good
        embed("m", ["a"])
        assert len(server.seen) == 2


def test_a_reranker_that_cannot_be_built_does_not_fall_back_to_the_one_before(tmp_path: Path) -> None:
    with search_server() as server:
        now = [EndpointConnection(server.url), EndpointConnection(server.url, ca_bundle=str(tmp_path / "none.pem"))]
        rerank = HostFollowingReranker(lambda: now[0], "absent")
        assert rerank.rerank("q", ["d"]) == [1.0]
        now.pop(0)
        for _ in range(2):
            with pytest.raises(RerankerFault, match="none.pem"):
                rerank.rerank("q", ["d"])
        assert len(server.seen) == 1


# ------------------------------------------------------------- the managed runtime


def test_refused_credentials_do_not_start_the_managed_runtime(tmp_path: Path) -> None:
    class NeverStarted(OllamaLauncher):
        def start(self):  # type: ignore[no-untyped-def]
            raise AssertionError("the managed runtime was started")

    with search_server(BEARER) as server:
        runtime = ManagedEmbeddingRuntime(server.url, "m", NeverStarted(str(tmp_path), server.url))
        transport = recovering_embed_transport(
            ollama_embed_transport(server.url, EMBED_CONTEXT_WINDOW_TOKENS, timeout=10), runtime)
        with pytest.raises(EmbeddingAuthError):
            transport("m", ["a"])
        assert [path for path, _ in server.seen] == ["/api/embed"]
    assert not (tmp_path / PID_FILE_NAME).exists()
