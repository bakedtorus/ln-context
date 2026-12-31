"""The search settings area: ``search_settings.json`` in the profile home names the search addresses.

What it holds:

1. the file's values are read; an unset key is ``None`` (the server starting on the file is ``tests/surface/test_mcp_server``);
2. an edited file stands at the next embedding and the next rerank, without a restart;
3. a missing ``embed_host`` fails loudly with the file's path and the key.

Beside them, the defence of the layered reader: a broken edit is refused naming the file at every call,
gives no previous value, and the repaired file stands at the next call.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List

import pytest

from lncontext.body.corpus_assembly import HostFollowingEmbedTransport
from lncontext.search.reranker_client import HostFollowingReranker, RerankerNotConfigured
from lncontextservice.access.profile_home import ProfileHome
from lncontextservice.search_settings import (
    EMBED_HOST_KEY,
    MISSING_EMBED_HOST_ACTION,
    embed_host_if_set,
    embed_host_reader,
    managed_ollama_directory_if_set,
    rerank_host_if_set,
    reranker_following,
    required_embed_host,
    search_settings_path,
)
from lnsettings.layered_policy import LayeredPolicyError


def _edit(home: ProfileHome, value: object, tick: int) -> None:
    """Write the file and move its mtime on, as a later edit would on a filesystem with a coarse clock."""
    path = search_settings_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + tick * 1_000_000_000))


@pytest.fixture
def home(tmp_path: Path) -> ProfileHome:
    return ProfileHome(tmp_path / "profile")


def test_the_file_values_are_read_and_an_unset_key_is_none(home: ProfileHome, tmp_path: Path) -> None:
    assert embed_host_if_set(home) is None and rerank_host_if_set(home) is None
    directory = str(tmp_path / "ollama")
    _edit(home, {"embed_host": " http://embed:11434 ", "rerank_host": None, "managed_ollama_directory": directory}, 1)
    assert required_embed_host(home) == "http://embed:11434"
    assert rerank_host_if_set(home) is None
    assert managed_ollama_directory_if_set(home) == directory


def test_an_edited_file_stands_at_the_next_embedding_and_rerank(home: ProfileHome) -> None:
    _edit(home, {"embed_host": "http://first:1", "rerank_host": "http://rerank-first:2"}, 1)
    built_embed: List[str] = []
    built_rerank: List[str] = []

    def embed_transport_of(host: str):  # type: ignore[no-untyped-def]
        built_embed.append(host)
        return lambda model, texts: [[float(len(host))] for _ in texts]

    def rerank_transport_of(host: str):  # type: ignore[no-untyped-def]
        built_rerank.append(host)
        return lambda query, documents: [1.0 for _ in documents]

    embed = HostFollowingEmbedTransport(embed_host_reader(home), embed_transport_of)
    rerank = HostFollowingReranker(lambda: rerank_host_if_set(home), "absent", rerank_transport_of)
    embed("m", ["a"])
    embed("m", ["b"])
    rerank.rerank("q", ["d"])
    assert (built_embed, built_rerank) == (["http://first:1"], ["http://rerank-first:2"])

    _edit(home, {"embed_host": "http://second:3", "rerank_host": "http://rerank-second:4"}, 2)
    embed("m", ["c"])
    rerank.rerank("q", ["d"])
    assert embed.host() == "http://second:3" and rerank.host() == "http://rerank-second:4"
    assert (built_embed, built_rerank) == (["http://first:1", "http://second:3"],
                                           ["http://rerank-first:2", "http://rerank-second:4"])


def test_a_reranker_without_an_address_names_the_file(home: ProfileHome) -> None:
    _edit(home, {"embed_host": "http://embed:1"}, 1)
    with pytest.raises(RerankerNotConfigured) as absent:
        reranker_following(home, {}).rerank("q", ["d"])
    assert str(absent.value) == f"rerank_host is not set in {search_settings_path(home)}"


def test_a_missing_embed_host_fails_with_the_path_and_the_key(home: ProfileHome) -> None:
    for tick, document in enumerate((None, {"rerank_host": "http://rerank:1"}), start=1):
        if document is not None:
            _edit(home, document, tick)
        with pytest.raises(ValueError) as missing:
            required_embed_host(home)
        said = str(missing.value)
        assert said.startswith(f"{EMBED_HOST_KEY} is not set in {search_settings_path(home)}"), said
        assert MISSING_EMBED_HOST_ACTION in said
        # The embedder asks at every call and fails the same way; no address is invented.
        with pytest.raises(ValueError):
            HostFollowingEmbedTransport(embed_host_reader(home), lambda host: pytest.fail(host))("m", ["a"])


@pytest.mark.parametrize(("broken", "reason"), [
    ({"embed_host": "embed:11434"}, "embed_host must be an http or https URL with a host"),
    ({"embed_host": 11434}, "embed_host must be a string URL"),
    ({"managed_ollama_directory": "relative/ollama"}, "managed_ollama_directory must be an absolute path"),
    ({"embed_hots": "http://e:1"}, "embed_hots"),
    ("{not json", str()),
], ids=["no-scheme", "number", "relative-path", "unknown-key", "not-json"])
def test_a_broken_edit_is_refused_naming_the_file_until_repaired(home: ProfileHome, broken: object,
                                                                 reason: str) -> None:
    _edit(home, {"embed_host": "http://before:1"}, 1)
    assert required_embed_host(home) == "http://before:1"
    _edit(home, broken, 2)
    for _ in range(2):
        with pytest.raises(LayeredPolicyError) as refused:
            embed_host_if_set(home)
        said = str(refused.value)
        assert str(search_settings_path(home)) in said and reason in said and "http://before:1" not in said
    _edit(home, {"embed_host": "http://after:1"}, 3)
    assert required_embed_host(home) == "http://after:1"
