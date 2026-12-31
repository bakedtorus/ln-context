"""The API key and CA bundle keys of the search settings: what stands, what is refused, and that no text repeats a key."""

from __future__ import annotations

import json
import logging
import traceback
from pathlib import Path
from typing import Any, Dict

import pytest

from lncontext.search.endpoint_connection import EndpointConnection
from lncontext.search.region_embedder import EmbeddingAuthError
from lncontext.search.reranker_client import RerankerAuthError, RerankerNotConfigured
from lncontextservice.access.profile_home import ProfileHome
from lncontextservice.search_settings import (
    SEARCH_DEFAULTS,
    embed_connection_reader,
    embed_host_if_set,
    required_embed_connection,
    reranker_following,
    search_settings_path,
    search_value_refusal,
)
from lnsettings.layered_policy import LayeredPolicyError
from search_auth_stage import TEST_CA, search_server

KEY = "test-key-7f3a"
# A made-up key that the check of a variable name lets through.
NAME_LIKE_KEY = "sk_live_abc123DEF"
PREFIXES = ("embed", "rerank")


@pytest.fixture
def home(tmp_path: Path) -> ProfileHome:
    return ProfileHome(tmp_path / "profile")


def _write(home: ProfileHome, **values: Any) -> str:
    path = search_settings_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(values), encoding="utf-8")
    return str(path)


def _whole_text(raised: BaseException) -> str:
    return "".join(traceback.format_exception(raised))


# ------------------------------------------------------------- one key at a time


def test_the_eight_keys_are_unset_by_default() -> None:
    keys = {f"{prefix}_{name}" for prefix in PREFIXES
            for name in ("api_key_env", "api_key_file", "api_key_header", "ca_bundle")}
    assert keys < set(SEARCH_DEFAULTS) and all(SEARCH_DEFAULTS[key] is None for key in keys)
    assert all(search_value_refusal(key, None) is None for key in keys)


@pytest.mark.parametrize("prefix", PREFIXES)
def test_the_value_of_each_key_is_checked(prefix: str, tmp_path: Path) -> None:
    stands: Dict[str, Any] = {"api_key_env": "_My_KEY1", "api_key_file": str(tmp_path / "key"),
                              "api_key_header": "X-API-Key", "ca_bundle": str(tmp_path / "ca.pem")}
    refused: Dict[str, Any] = {"api_key_env": ["", "1KEY", "MY-KEY", "KEY\n", 7],
                               "api_key_file": ["", " ", "relative/key", 7],
                               "api_key_header": ["", "X API", "X:Y", "X-Key\n", 7],
                               "ca_bundle": ["", " ", "relative/ca.pem", 7]}
    for name, value in stands.items():
        assert search_value_refusal(f"{prefix}_{name}", value) is None
        for bad in refused[name]:
            reason = search_value_refusal(f"{prefix}_{name}", bad)
            assert reason is not None and f"{prefix}_{name}" in reason, (name, bad)


@pytest.mark.parametrize("prefix", PREFIXES)
def test_a_key_put_in_the_wrong_place_is_refused_without_being_repeated(home: ProfileHome, prefix: str,
                                                                        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    for name in ("api_key", "api_key_env", "api_key_file"):
        path = _write(home, embed_host="http://h", **{f"{prefix}_{name}": KEY})
        with pytest.raises(LayeredPolicyError) as refused:
            embed_host_if_set(home)
        said = str(refused.value)
        assert path in said and f"{prefix}_{name}" in said
        assert KEY not in _whole_text(refused.value)
    assert KEY not in caplog.text


@pytest.mark.parametrize("prefix", PREFIXES)
def test_a_key_in_plain_text_is_answered_with_the_two_ways_to_give_it(home: ProfileHome, prefix: str) -> None:
    reason = search_value_refusal(f"{prefix}_api_key", KEY)
    assert reason is not None and KEY not in reason
    assert f"{prefix}_api_key_env" in reason and f"{prefix}_api_key_file" in reason
    path = _write(home, **{f"{prefix}_api_key": KEY})
    with pytest.raises(LayeredPolicyError) as refused:
        embed_host_if_set(home)
    assert reason in str(refused.value) and path in str(refused.value)


# ------------------------------------------------------------- the connection


def test_a_variable_and_a_file_each_give_the_connection(home: ProfileHome, tmp_path: Path) -> None:
    path = _write(home, embed_host=" https://h ", embed_api_key_env="MY_KEY", embed_ca_bundle=TEST_CA)
    assert required_embed_connection(home, {"MY_KEY": f" {KEY}\n"}) == EndpointConnection(
        "https://h", KEY, None, TEST_CA, path)
    key_file = tmp_path / "key"
    key_file.write_text(f"{KEY}\n", encoding="utf-8")
    _write(home, embed_host="https://h", embed_api_key_file=str(key_file), embed_api_key_header="X-API-Key")
    assert required_embed_connection(home, {}) == EndpointConnection("https://h", KEY, "X-API-Key", None, path)


def test_an_address_alone_needs_no_key(home: ProfileHome) -> None:
    path = _write(home, embed_host="http://h")
    assert required_embed_connection(home, {}) == EndpointConnection("http://h", config_source=path)


def test_a_missing_address_names_the_file(home: ProfileHome) -> None:
    path = _write(home, embed_api_key_env="MY_KEY")
    with pytest.raises(ValueError, match="embed_host is not set") as missing:
        required_embed_connection(home, {"MY_KEY": KEY})
    assert path in str(missing.value)


def test_a_renewed_key_file_stands_at_the_next_call(home: ProfileHome, tmp_path: Path) -> None:
    key_file = tmp_path / "key"
    key_file.write_text("before", encoding="utf-8")
    _write(home, embed_host="http://h", embed_api_key_file=str(key_file))
    read = embed_connection_reader(home, {})
    assert read().api_key == "before"
    key_file.write_text("after", encoding="utf-8")
    assert read().api_key == "after"


@pytest.mark.parametrize("prefix", PREFIXES)
@pytest.mark.parametrize("case", ["both", "header-alone", "unset", "empty", "two-lines-in-variable", "no-file",
                                  "directory", "empty-file", "two-lines", "not-utf8"])
def test_a_key_that_cannot_be_resolved_is_refused_with_the_place_and_the_setting(
        home: ProfileHome, tmp_path: Path, prefix: str, case: str) -> None:
    key_file = tmp_path / "key"
    env_key, file_key, header_key = (f"{prefix}_api_key_{name}" for name in ("env", "file", "header"))
    environ: Dict[str, str] = {}
    contents = {"empty-file": b" \n", "two-lines": f"{KEY}\n{KEY}\n".encode(), "not-utf8": KEY.encode() + b"\xff",
                "both": KEY.encode()}
    if case in contents:
        key_file.write_bytes(contents[case])
    elif case == "directory":
        key_file.mkdir()
    if case == "both":
        settings, named, environ = {env_key: "MY_KEY", file_key: str(key_file)}, [env_key, file_key], {"MY_KEY": KEY}
    elif case == "header-alone":
        settings, named = {header_key: "X-API-Key"}, [header_key, env_key, file_key]
    elif case in ("unset", "empty", "two-lines-in-variable"):
        settings, named = {env_key: "MY_KEY"}, [env_key]
        environ = {"unset": {}, "empty": {"MY_KEY": " "}, "two-lines-in-variable": {"MY_KEY": f"{KEY}\n{KEY}"}}[case]
    else:
        settings, named = {file_key: str(key_file)}, [file_key, str(key_file)]
    path = _write(home, embed_host="http://h", rerank_host="http://r", **settings)

    error = ValueError if prefix == "embed" else RerankerAuthError
    with pytest.raises(error) as refused:
        if prefix == "embed":
            # The start refuses with a plain ValueError; the running embedder with its own failure and the same text.
            with pytest.raises(EmbeddingAuthError) as running:
                embed_connection_reader(home, environ)()
            assert KEY not in _whole_text(running.value)
            required_embed_connection(home, environ)
        else:
            reranker_following(home, environ).rerank("q", ["d"])
    said = str(refused.value)
    assert path in said and all(one in said for one in named), said
    assert not isinstance(refused.value, EmbeddingAuthError)
    assert prefix == "rerank" or str(running.value) == said
    assert KEY not in _whole_text(refused.value)


@pytest.mark.parametrize("held", [None, "", "two\nlines"], ids=["unset", "empty", "not-sendable"])
def test_an_api_key_that_passes_for_a_variable_name_is_never_repeated(home: ProfileHome, held: str | None,
                                                                      caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    environ = {} if held is None else {NAME_LIKE_KEY: held}
    path = _write(home, embed_host="http://h", embed_api_key_env=NAME_LIKE_KEY, rerank_host="http://r",
                  rerank_api_key_env=NAME_LIKE_KEY)
    with pytest.raises(ValueError) as start:
        required_embed_connection(home, environ)
    with pytest.raises(EmbeddingAuthError) as running:
        embed_connection_reader(home, environ)()
    with pytest.raises(RerankerAuthError) as rerank:
        reranker_following(home, environ).rerank("q", ["d"])
    for refused, prefix in ((start, "embed"), (running, "embed"), (rerank, "rerank")):
        assert path in str(refused.value) and f"{prefix}_api_key_env" in str(refused.value)
        assert NAME_LIKE_KEY not in _whole_text(refused.value)
    assert NAME_LIKE_KEY not in caplog.text


def test_a_ca_bundle_that_cannot_be_used_stops_the_start_and_not_the_reader(home: ProfileHome, tmp_path: Path) -> None:
    bundle = str(tmp_path / "none.pem")
    path = _write(home, embed_host="https://h", embed_ca_bundle=bundle)
    with pytest.raises(ValueError) as refused:
        required_embed_connection(home, {})
    assert all(named in str(refused.value) for named in (bundle, "embed_ca_bundle", path))
    assert embed_connection_reader(home, {})().ca_bundle == bundle


def test_the_running_embedder_still_stops_loudly_without_an_address_or_readable_settings(home: ProfileHome) -> None:
    read = embed_connection_reader(home, {})
    _write(home, rerank_host="http://r")
    with pytest.raises(ValueError, match="embed_host is not set") as missing:
        read()
    assert not isinstance(missing.value, EmbeddingAuthError)
    _write(home, embed_host="http://h", embed_hots="http://h")
    with pytest.raises(LayeredPolicyError):
        read()


def test_the_reranker_uses_its_own_key_and_stays_optional(home: ProfileHome) -> None:
    with search_server(("X-Rerank", KEY)) as server:
        _write(home, embed_host="http://h", embed_api_key_env="ABSENT", rerank_host=server.url,
               rerank_api_key_env="MY_KEY", rerank_api_key_header="X-Rerank")
        assert reranker_following(home, {"MY_KEY": KEY}).rerank("q", ["d"]) == [1.0]
    # Without an address its other keys ask for nothing.
    _write(home, embed_host="http://h", rerank_api_key_env="ABSENT")
    with pytest.raises(RerankerNotConfigured):
        reranker_following(home, {}).rerank("q", ["d"])


def test_settings_that_cannot_be_read_stop_the_reranker_loudly_too(home: ProfileHome) -> None:
    _write(home, rerank_hots="http://r")
    with pytest.raises(LayeredPolicyError):
        reranker_following(home, {}).rerank("q", ["d"])
