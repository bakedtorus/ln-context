"""RegionEmbedder — text→vector via a local embedding model.

Thin adapter over the embedding model (corpus_assembly.MEASURED_MODEL, 768d).
It is **loud** on every degenerate result — a wrong
count, a wrong dimension, or a zero-norm (collapsed) vector raises rather than
silently feeding garbage into the store (the embedder owns "loud on
degenerate/absent embedding", not the store).

The model I/O is an **injected transport** (the resolver-injection idiom, cf.
:mod:`~ln_context.topics.file_operation_ledger`'s birth resolver): production
wires the ollama HTTP call (:func:`ollama_embed_transport`); tests inject a
fake, so the adapter's policy (validation, loudness) runs without a live model.

Not here (owned elsewhere, noted so nothing falls silent):
- **Token-limit hard-split** (encoder ~512, review F) — the indexer decides how
  a region is chunked; this adapter embeds what it is given.
- **L2 normalization** — 색인의 행렬 파일이 들어올 때 정규화한다(:mod:`~lncontext.
  search.vector_matrix`); 이 어댑터는 모델의 원 벡터를 그대로 준다.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Callable, List, cast

from lncontext.search.endpoint_connection import (
    REFUSED_CREDENTIALS_STATUSES,
    Endpoint,
    EndpointConnection,
    as_connection,
    open_authenticated,
    refused_credentials_text,
    tls_context_of,
    untrusted_certificate_hint,
)

# (model, texts) -> one raw vector per text. The model I/O seam (injected).
EmbedTransport = Callable[[str, List[str]], List[List[float]]]


class EmbeddingError(RuntimeError):
    """A degenerate/absent embedding — raised loud, never silently swallowed."""


class EmbeddingUnreachableError(EmbeddingError):
    """닿지 못함 — 연결 거부·이름 해소·시간 초과. 모델 부재와 **다른 병**이다.

    갈라 두는 이유는 관리형 런타임이 이 갈래에서만 기동을 시도하기
    때문이다 — 서버가 답했는데 모델이 없는 자리에 서버를 또 띄우면 안 된다.
    """


class EmbeddingAuthError(EmbeddingError):
    """임베더의 인증이 서지 않았다 — 서버가 HTTP 401·403으로 거절했거나, 실행 중에 설정이 API 키를 내지 못했다.

    :class:`EmbeddingUnreachableError` 가 아니므로 관리형 런타임은 이 갈래에서 서버를 띄우지 않는다. 글은 접속처·상태
    코드·설정 자리와 점검할 키를 말하고, API 키의 값은 싣지 않는다.
    """


class RegionEmbedder:
    """Turns texts into validated vectors via an injected model transport."""

    def __init__(
        self, model: str, dimension: int, transport: EmbedTransport
    ) -> None:
        self._model = model
        self._dimension = dimension
        self._transport = transport

    def dimension(self) -> int:
        """The vector dimension produced (store key / reindex fact)."""
        return self._dimension

    def embed(self, texts: List[str]) -> List[List[float]]:
        """Embed each text → one vector; loud on any degenerate result.

        Empty input → empty output (not an error). Raises
        :class:`EmbeddingError` when the transport returns the wrong count, a
        wrong-dimension vector, or a zero-norm (collapsed) vector.
        """
        if not texts:
            return []
        vectors = self._transport(self._model, texts)
        self._validate(texts, vectors)
        return vectors

    def _validate(
        self, texts: List[str], vectors: List[List[float]]
    ) -> None:
        if len(vectors) != len(texts):
            raise EmbeddingError(
                f"expected {len(texts)} vectors, got {len(vectors)}"
            )
        for index, vector in enumerate(vectors):
            self._validate_one(index, vector)

    def _validate_one(self, index: int, vector: List[float]) -> None:
        if len(vector) != self._dimension:
            raise EmbeddingError(
                f"vector {index}: dim {len(vector)} != {self._dimension}"
            )
        if not any(vector):
            raise EmbeddingError(f"vector {index}: zero-norm (collapsed)")


# ollama는 **닿은 뒤** 모르는 모델을 404 + error JSON으로 답한다 — 못 닿은 것과
# 다른 병이라 처방도 갈린다(하나는 서빙, 하나는 받아 두기).
_MODEL_ABSENT_STATUS = 404


def model_pull_command(model: str) -> str:
    """그 모델을 ollama에 채우는 명령 한 줄 — **처방 문면의 한 자리**.

    모델 부재의 번역과 서버 도움말이 같은 이 함수를 읽는다. 문면을 두 자리에서
    각자 지으면 그중 하나가 반드시 낡고, 낡은 처방은 그대로 따라 친 사람을
    엉뚱한 자리로 보낸다.
    """
    return f"ollama pull {model}"


def ollama_embed_transport(
    host: Endpoint, context_window_tokens: int, timeout: float = 120.0
) -> EmbedTransport:
    """Production transport: ollama ``/api/embed`` over HTTP.

    ★*context_window_tokens* 는 **모델의 창**이고 요청마다 ``options`` 의 ``num_ctx``·``num_batch`` 로 실린다.
    ollama는 임베딩 입력을 한 batch에 다 넣어야 하므로 ``num_batch`` 기본값이 곧 창이 되고,
    싣지 않으면 그 뒤를 잘라 버린다. 값의 정본은 :data:`~lncontext.body.corpus_assembly.EMBED_CONTEXT_WINDOW_TOKENS`
    이고 기본값을 두지 않는다 — 두면 그 수가 정본 밖의 사본이 된다.

    ★*host* 는 **배선이 주는 자리표**라 기본값이 없다: 접속처를 여기 적어 두면
    그 값이 배선 어디에도 안 적힌 암묵 전제가 되고, 다른 자리의 ollama를 쓰는
    무대에서 «왜 안 붙나»가 코드를 열어야 답해진다. 기본 문면의 자리는 배선을
    적는 설치기다(«기본 문면»과 «기본값»은 다르다).

    ★**전제 검증은 선제 검사가 아니라 실패의 번역이다**: 이 어댑터는 기동을
    임베딩 서버에 결박하지 않고, 실제로 부른 자리에서 못 닿음·모델 부재를
    :class:`EmbeddingError` 로 바꿔 «무엇이·어디서·무엇을 치면 되나»를 싣는다.
    그 밖의 오류는 **그대로 올라간다** — 모르는 병에 아는 척하는 처방을 붙이면
    부르는 쪽이 엉뚱한 자리를 고치게 된다.

    ★**loopback 접속처는 프록시를 쓰지 않는다**: 요청은
    :func:`~lnportableio.loopback_endpoint.open_url_bypassing_proxy_if_loopback`
    으로 연다 — 접속처의 호스트가 loopback 이름이면 빈 ``ProxyHandler`` 의
    opener로 보내, 환경의 ``http_proxy`` 가 «이 기계»로 갈 요청을 기계 밖으로
    싣지 못하게 한다. 그 밖의 접속처는 환경의 프록시를 따른다.
    어느 쪽도 HTTP 3xx 리디렉션을 따라가지 않고 ``HTTPError`` 로 올린다.
    고른 길은 그 잎의 debug 로그로 남는다.

    ★*host* 는 주소 하나이거나 연결 명세(:class:`~lncontext.search.endpoint_connection.EndpointConnection`)다. 명세의
    API 키는 요청마다 인증 헤더로 실리고, CA 번들은 여기서 한 번 TLS 컨텍스트가 된다 — 쓸 수 없는 번들은 그 파일과
    설정 키를 말하는 :class:`EmbeddingError` 라 검색이 낱말로 답한다. HTTP 401·403은 :class:`EmbeddingAuthError` 로 갈린다.
    """
    if isinstance(context_window_tokens, bool) or not isinstance(context_window_tokens, int) \
            or context_window_tokens < 1:
        raise ValueError(f"context_window_tokens must be a positive integer, got {context_window_tokens!r}")
    connection = as_connection(host)
    base = connection.host.rstrip("/")
    try:
        ssl_context = tls_context_of(connection, "embed")
    except ValueError as refused:
        raise EmbeddingError(str(refused)) from refused
    options = {"num_ctx": context_window_tokens, "num_batch": context_window_tokens}

    def transport(model: str, texts: List[str]) -> List[List[float]]:
        # truncate true is stated, not left to the server's default: past its window the encoder sees the head only,
        # and that cut is decided. The window rides as num_ctx and num_batch.
        payload = json.dumps({"model": model, "input": texts, "truncate": True, "options": options})
        request = urllib.request.Request(
            base + "/api/embed",
            data=payload.encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with open_authenticated(request, connection, timeout, ssl_context) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as answered:
            if answered.code in REFUSED_CREDENTIALS_STATUSES:
                raise EmbeddingAuthError(refused_credentials_text(
                    "the embedding server", base, answered.code, connection, "embed")) from answered
            if answered.code != _MODEL_ABSENT_STATUS:
                raise
            raise EmbeddingError(
                _absent_model_text(base, model)
            ) from answered
        except urllib.error.URLError as unreachable:
            raise EmbeddingUnreachableError(
                _unreachable_text(connection, base, unreachable.reason)
            ) from unreachable
        except TimeoutError as expired:
            # 읽는 중의 시간 초과는 URLError를 안 거쳐 그대로 온다(연결 중의
            # 초과만 그쪽으로 감싸인다) — 같은 병이라 같은 문면으로 답한다.
            raise EmbeddingUnreachableError(
                _unreachable_text(connection, base, expired)
            ) from expired
        return _embeddings_of(body)

    return transport


def _unreachable_text(connection: EndpointConnection, base: str, reason: object) -> str:
    """못 닿음의 문면 — 실제 접속처를 싣는다(어디를 두드렸나가 곧 처방이다)."""
    return (
        f"could not reach the embedding server — {base} (reason: "
        f"{reason}). Check that ollama is serving there (\"ollama serve\"). "
        "The address comes from the wiring settings, so fix the wiring if "
        "it should be somewhere else."
        + untrusted_certificate_hint(reason, connection, "embed")
    )


def _absent_model_text(base: str, model: str) -> str:
    """모델 부재의 문면 — 서버는 살아 있다. 빠진 것은 모델 하나뿐이다."""
    return (
        f"the embedding model is absent — {model!r} (the server {base} "
        f"answered but does not know that model: HTTP "
        f"{_MODEL_ABSENT_STATUS}). Pull it and call again: "
        f"\"{model_pull_command(model)}\""
    )


def _embeddings_of(body: object) -> List[List[float]]:
    """Extract ollama's ``embeddings`` list — loud when absent/malformed."""
    if not isinstance(body, dict) or "embeddings" not in body:
        raise EmbeddingError("ollama response missing 'embeddings'")
    embeddings = body["embeddings"]
    if not isinstance(embeddings, list):
        raise EmbeddingError("ollama 'embeddings' is not a list")
    return cast(List[List[float]], embeddings)
