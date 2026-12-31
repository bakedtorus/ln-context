"""The TLS context of a CA bundle, and the one open function applying it on the loopback and the remote path."""

from __future__ import annotations

import ssl
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest

from lnportableio.loopback_endpoint import build_tls_context, open_url_bypassing_proxy_if_loopback, url_without_userinfo
from search_auth_stage import TEST_CA, UNRELATED_CA, SearchServer, search_server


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


def test_a_remote_request_hands_the_context_to_urlopen_only_when_there_is_one(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: List[Dict[str, Any]] = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda target, **given: calls.append(given))
    context = build_tls_context(TEST_CA)
    open_url_bypassing_proxy_if_loopback("https://search.example.invalid/x", timeout=3)
    open_url_bypassing_proxy_if_loopback("https://search.example.invalid/x", timeout=3, ssl_context=context)
    assert calls == [{"timeout": 3}, {"timeout": 3, "context": context}]


def test_a_url_is_named_without_userinfo_and_query() -> None:
    assert url_without_userinfo("https://someone:word@h.example:1/p?token=t") == "https://h.example:1/p"
