"""The TLS context of a CA bundle, and the one open function: it applies the context on the loopback and the remote path
and follows a redirect on neither."""

from __future__ import annotations

import logging
import socket
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator, List, Tuple

import pytest

from lnportableio.loopback_endpoint import build_tls_context, open_url_bypassing_proxy_if_loopback, url_without_userinfo
from search_auth_stage import TEST_CA, UNRELATED_CA, SearchServer, search_server

REDIRECTS = [301, 302, 303, 307, 308]
PROXY_VARIABLES = ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY")


@pytest.fixture
def https_server() -> Iterator[SearchServer]:
    with search_server(tls=True) as server:
        yield server


def test_no_bundle_leaves_the_default_context() -> None:
    assert build_tls_context(None) is None


def test_a_bundle_gives_a_context_that_still_checks_the_certificate_and_the_name() -> None:
    context = build_tls_context(TEST_CA)
    assert context is not None
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname is True
    assert len(context.get_ca_certs()) == 1  # the bundle takes the place of the system's CAs


@pytest.mark.parametrize("content", [None, b"", b"not a certificate",
                                     b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"],
                         ids=["missing", "empty", "not-pem", "broken-pem"])
def test_a_bundle_that_cannot_be_used_names_the_file_and_the_remedy(tmp_path: Path, content: bytes | None) -> None:
    bundle = tmp_path / "ca.pem"
    if content is not None:
        bundle.write_bytes(content)
    with pytest.raises(ValueError) as refused:
        build_tls_context(str(bundle))
    assert not isinstance(refused.value, OSError)
    assert str(bundle) in str(refused.value) and "PEM" in str(refused.value)


def test_a_loopback_https_request_is_checked_with_the_bundle_and_skips_the_proxy(
        https_server: SearchServer, monkeypatch: pytest.MonkeyPatch) -> None:
    # A proxy that does not answer: a request that went to it would fail.
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    with open_url_bypassing_proxy_if_loopback(https_server.url + "/x", timeout=10,
                                              ssl_context=build_tls_context(TEST_CA)) as answer:
        assert answer.status == 200
    assert [path for path, _ in https_server.seen] == ["/x"]


@pytest.mark.parametrize("bundle", [None, UNRELATED_CA], ids=["system-cas", "unrelated-ca"])
def test_a_certificate_no_trusted_ca_signed_is_refused(https_server: SearchServer, bundle: str | None) -> None:
    with pytest.raises(urllib.error.URLError) as refused:
        open_url_bypassing_proxy_if_loopback(https_server.url + "/x", timeout=10, ssl_context=build_tls_context(bundle))
    assert isinstance(refused.value.reason, ssl.SSLCertVerificationError)
    assert https_server.seen == []


@pytest.mark.parametrize("with_bundle", [False, True], ids=["system-cas", "bundle"])
def test_a_remote_request_is_opened_with_the_context_and_the_environments_proxy(
        monkeypatch: pytest.MonkeyPatch, with_bundle: bool) -> None:
    """The opener a remote request goes through, looked at in place of the network."""
    opened: List[Tuple[urllib.request.OpenerDirector, float]] = []

    def record(opener: urllib.request.OpenerDirector, target: Any, timeout: float) -> str:
        opened.append((opener, timeout))
        return "answer"

    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("https_proxy", "http://proxy.example.invalid:3128")
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", record)
    context = build_tls_context(TEST_CA) if with_bundle else None
    assert open_url_bypassing_proxy_if_loopback("https://search.example.invalid/x", timeout=3,
                                                ssl_context=context) == "answer"
    [(opener, timeout)] = opened
    handlers: List[Any] = opener.handlers  # type: ignore[attr-defined]
    assert timeout == 3
    [proxy] = [one for one in handlers if isinstance(one, urllib.request.ProxyHandler)]
    assert proxy.proxies == {"https": "http://proxy.example.invalid:3128"}  # type: ignore[attr-defined]
    [https] = [one for one in handlers if isinstance(one, urllib.request.HTTPSHandler)]
    used = https._context  # type: ignore[attr-defined]
    if with_bundle:
        assert used is context
    else:
        # Python 3.11 leaves HTTPSHandler._context as None until HTTPSConnection creates the default verified context.
        assert used is None or (used.verify_mode == ssl.CERT_REQUIRED and used.check_hostname)


# ------------------------------------------------------------- redirects


@pytest.mark.parametrize("posted", [None, b"{}"], ids=["get", "post"])
@pytest.mark.parametrize("status", REDIRECTS)
def test_a_loopback_redirect_is_an_http_error_and_the_other_server_is_never_asked(
        status: int, posted: bytes | None, caplog: pytest.LogCaptureFixture) -> None:
    with search_server() as other, search_server() as first:
        first.redirect_to, first.redirect_status = other.url, status
        with pytest.raises(urllib.error.HTTPError) as refused:
            open_url_bypassing_proxy_if_loopback(urllib.request.Request(first.url + "/x", data=posted), timeout=10)
        refused.value.close()
        assert refused.value.code == status
        assert [path for path, _ in first.seen] == ["/x"] and other.seen == []
    [said] = [record.getMessage() for record in caplog.records if record.name == "lnportableio.loopback_endpoint"]
    assert f"{first.url}/x answered HTTP {status}" in said and f"{other.url}/x" in said


@pytest.mark.parametrize("status", REDIRECTS)
def test_a_remote_redirect_through_the_proxy_is_an_http_error_too(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """The proxy answers for a host that does not exist, so the request is shown to have taken the remote path."""
    with search_server() as other, search_server() as proxy:
        for name in PROXY_VARIABLES:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("http_proxy", proxy.url)
        proxy.redirect_to, proxy.redirect_status = other.url, status
        with pytest.raises(urllib.error.HTTPError) as refused:
            open_url_bypassing_proxy_if_loopback("http://search.example.invalid/x", timeout=10)
        refused.value.close()
        assert refused.value.code == status
        assert [path for path, _ in proxy.seen] == ["http://search.example.invalid/x"] and other.seen == []


@pytest.mark.parametrize("status", REDIRECTS)
def test_a_redirect_to_a_malformed_address_is_the_same_http_error(
        status: int, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    connected: List[Any] = []
    connect = socket.create_connection

    def record(address: Any, *given: Any, **named: Any) -> socket.socket:
        connected.append(address)
        return connect(address, *given, **named)

    monkeypatch.setattr(socket, "create_connection", record)
    with search_server() as first:
        first.redirect_to, first.redirect_status = "http://[bad", status  # the Location is http://[bad/x
        with pytest.raises(urllib.error.HTTPError) as refused:
            open_url_bypassing_proxy_if_loopback(first.url + "/x", timeout=10)
        refused.value.close()
        assert refused.value.code == status and refused.value.headers["Location"] == "http://[bad/x"
        assert connected == [first.server_address] and len(first.seen) == 1
    [said] = [record.getMessage() for record in caplog.records if record.name == "lnportableio.loopback_endpoint"]
    assert f"{first.url}/x answered HTTP {status}" in said and "<unparsable url>" in said


def test_a_redirect_over_https_with_a_bundle_is_not_followed(https_server: SearchServer) -> None:
    with search_server(tls=True) as other:
        https_server.redirect_to = other.url
        with pytest.raises(urllib.error.HTTPError) as refused:
            open_url_bypassing_proxy_if_loopback(https_server.url + "/x", timeout=10,
                                                 ssl_context=build_tls_context(TEST_CA))
        refused.value.close()
        assert refused.value.code == 302 and len(https_server.seen) == 1 and other.seen == []


def test_a_url_is_named_without_userinfo_and_query() -> None:
    assert url_without_userinfo("https://someone:word@h.example:1/p?token=t") == "https://h.example:1/p"


@pytest.mark.parametrize("url", [
    "http:/user:SECRET@h.invalid/p", "http://user:SEC/RET@h.invalid/p", "http://user:SEC?RET@h.invalid/p",
    "http://user:123/RET@h.invalid/p", "user:SECRET@h.invalid/p", "/user:SECRET@h.invalid/p", "http:SECRET",
    "http://h.invalid/SEC\r\nRET", "http://h.invalid/SEC\nRET", "http://h.invalid:SECRET/p", "http://[SECRET", "", " "])
def test_a_url_whose_userinfo_may_stand_elsewhere_is_not_repeated(url: str) -> None:
    assert url_without_userinfo(url) == "<unparsable url>"


@pytest.mark.parametrize(("url", "named"), [
    ("http://h.example", "http://h.example"), (" https://h.example:8443/a/b#part ", "https://h.example:8443/a/b"),
    ("http://someone:word@[::1]:1/p", "http://[::1]:1/p"), ("/moved/here?token=t", ":///moved/here")])
def test_a_regular_url_and_a_relative_path_are_named_as_before(url: str, named: str) -> None:
    assert url_without_userinfo(url) == named


@pytest.mark.parametrize("given", ["http:/user:SECRET@h.invalid", "http://user:SEC/RET@h.invalid"])
def test_the_log_of_a_refused_redirect_repeats_nothing_of_an_irregular_location(
        given: str, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG), search_server() as first:
        first.redirect_to = given
        with pytest.raises(urllib.error.HTTPError) as refused:
            open_url_bypassing_proxy_if_loopback(first.url + "/p", timeout=10)
        refused.value.close()
        assert refused.value.code == 302 and refused.value.headers["Location"] == given + "/p"
    [warned] = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert "a redirect to <unparsable url>" in warned
    assert not any(secret in caplog.text for secret in ("SECRET", "SEC", "RET"))
