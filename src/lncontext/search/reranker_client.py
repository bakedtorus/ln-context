"""reranker_client — retrieve의 후보를 다시 매기는 리랭커 연결(서빙).

:class:`Reranker` 는 transport seam 뒤에서 (질의, 글들)의 점수를 받아 검사만 한다. 점수 수가 글 수와 다르거나 유한하지
않은 점수가 있으면 :class:`RerankerFault`, 닿지 못하면 :class:`RerankerUnreachable` 이다 — 부르는 쪽(retrieve)은 둘 다
«리랭커 없이 후보 차례로 답하고 경고를 싣는» 갈래로 받는다. 부분 점수로 순위를 내지 않는다.

서빙은 72번 서버 vLLM의 Nemotron(compose lnctx-rerank)이고 :func:`vllm_classify_transport` 가 그 /classify를 문서마다
한 요청씩 동시에 부른다(설계의 payload). HTTP 401·403은 :class:`RerankerAuthError` 로 갈린다. 접속처는 여는 쪽이 search 구역에서 읽어 준다. :class:`HostFollowingReranker` 는 부를 때마다 그 주소를 다시
물어, 파일을 고친 다음 리랭크가 새 주소를 쓴다.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import math
import time
import urllib.error
import urllib.request
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence

from lncontext.search.endpoint_connection import (
    REFUSED_CREDENTIALS_STATUSES,
    Endpoint,
    as_connection,
    open_authenticated,
    refused_credentials_text,
    tls_context_of,
    untrusted_certificate_hint,
)
from lnportableio.loopback_endpoint import url_without_userinfo

logger = logging.getLogger(__name__)

RERANK_MODEL = "nvidia/Nemotron-3.5-Rerank-8B-BF16"
RERANK_TIMEOUT_SECONDS = 30.0
RERANK_CONCURRENCY = 50

# (질의, 글들) -> 글마다 점수 하나.
RerankTransport = Callable[[str, Sequence[str]], List[float]]


class RerankerFault(RuntimeError):
    """리랭커가 답했으나 그 답을 순위로 쓸 수 없다 — 수 어긋남, 유한하지 않은 점수, 꼴이 틀린 답."""


class RerankerUnreachable(RerankerFault):
    """리랭커에 닿지 못했다 — 연결 거부, 이름 해소, 시간 초과."""


class RerankerNotConfigured(RerankerFault):
    """리랭커 주소가 서 있지 않다 — 글이 그 주소가 설 자리를 말한다."""


class RerankerAuthError(RerankerFault):
    """리랭커의 인증이 서지 않았다 — 서버가 HTTP 401·403으로 거절했거나, 설정이 API 키를 내지 못했다.

    글은 설정 자리와 점검할 키를 말하고, API 키의 값은 싣지 않는다.
    """


class Reranker:
    """검사하는 리랭커 한 벌 — 모델 I/O는 주입된 transport가 진다."""

    def __init__(self, transport: RerankTransport, host: str = "") -> None:
        self._transport = transport
        self._host = host

    def host(self) -> str:
        return self._host

    def rerank(self, query: str, documents: Sequence[str]) -> List[float]:
        if not documents:
            return []
        started = time.monotonic()
        scores = self._transport(query, documents)
        if len(scores) != len(documents):
            raise RerankerFault(f"the reranker answered {len(scores)} scores for {len(documents)} documents")
        if not all(isinstance(score, (int, float)) and math.isfinite(score) for score in scores):
            raise RerankerFault("the reranker answered a score that is not a finite number")
        logger.debug("rerank — %d documents in %.0f ms", len(documents), (time.monotonic() - started) * 1000)
        return [float(score) for score in scores]


class HostFollowingReranker(Reranker):
    """부를 때마다 주소를 다시 묻는 리랭커 — 주소가 바뀌면 transport를 새 주소로 다시 짓는다.

    *host_of* 는 지금의 주소나 연결 명세(:class:`~lncontext.search.endpoint_connection.EndpointConnection`)를, 서 있지
    않으면 ``None`` 을 답한다. 명세의 어느 칸이든 바뀌면(API 키·헤더·CA 번들 포함) transport를 다시 짓는다. 주소가 없을 때의 리랭크는
    :class:`RerankerNotConfigured` 이고 그 글은 *absent_text* 다(주소가 설 자리를 말한다). *transport_of* 는 *host_of* 가 답한 것 하나의
    transport를 짓는다(시험의 주입점).
    """

    def __init__(self, host_of: Callable[[], Optional[Endpoint]], absent_text: str,
                 transport_of: Callable[[Any], RerankTransport] = lambda host: vllm_classify_transport(host)) -> None:
        super().__init__(self._call, "")
        self._host_of = host_of
        self._absent_text = absent_text
        self._transport_of = transport_of
        self._lock = threading.Lock()
        self._endpoint: Optional[Endpoint] = None
        self._built: Optional[RerankTransport] = None

    def host(self) -> str:
        with self._lock:
            return self._host

    def _current(self) -> RerankTransport:
        endpoint = self._host_of()
        with self._lock:
            if endpoint is None:
                self._host, self._endpoint, self._built = "", None, None
                raise RerankerNotConfigured(self._absent_text)
            if self._built is None or endpoint != self._endpoint:
                host = as_connection(endpoint).host
                if not self._host:
                    logger.info("reranker wired — %s", url_without_userinfo(host))
                elif host != self._host:
                    logger.info("reranker address changed — %s → %s", url_without_userinfo(self._host),
                                url_without_userinfo(host))
                else:
                    logger.info("reranker credentials or CA bundle changed — %s", url_without_userinfo(host))
                # 새 명세로 짓지 못하면 앞의 transport로 잇지 않는다 — 다음 호출이 다시 짓는다.
                self._built, self._host, self._endpoint = None, host, endpoint
                self._built = self._transport_of(endpoint)
            return self._built

    def _call(self, query: str, documents: Sequence[str]) -> List[float]:
        return self._current()(query, documents)


def classify_payload(query: str, document: str) -> Dict[str, Any]:
    """모델 카드의 /classify 꼴 — query·document 역할, 특수 토큰을 더하지 않고, 활성화 없는 logit."""
    return {"model": RERANK_MODEL,
            "messages": [{"role": "query", "content": [{"type": "text", "text": query}]},
                         {"role": "document", "content": [{"type": "text", "text": document}]}],
            "add_special_tokens": False, "use_activation": False}


def vllm_classify_transport(host: Endpoint, timeout: float = RERANK_TIMEOUT_SECONDS,
                            concurrency: int = RERANK_CONCURRENCY) -> RerankTransport:
    """vLLM pooling runner의 /classify — 문서마다 한 요청, 한 리랭크 안에서 *concurrency* 개까지 동시에.

    *timeout* 은 리랭크 한 번 전체의 시한이다. 요청마다의 시한은 남은 시간이고, 시한 안에 다
    답하지 않으면 남은 요청을 거두고 :class:`RerankerUnreachable` 로 끝난다.

    *host* 는 주소 하나이거나 연결 명세다. 명세의 API 키는 요청마다 인증 헤더로 실린다. CA 번들을 쓸 수 없으면 그
    파일과 설정 키를 말하는 :class:`RerankerFault` 다 — 검색은 후보 차례로 답한다.
    """
    connection = as_connection(host)
    base = connection.host.rstrip("/")
    try:
        ssl_context = tls_context_of(connection, "rerank")
    except ValueError as refused:
        raise RerankerFault(str(refused)) from refused

    def one(query: str, document: str, deadline: float) -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RerankerUnreachable(f"the reranker at {base} did not answer within {timeout:.0f} s")
        request = urllib.request.Request(base + "/classify", data=json.dumps(classify_payload(query, document)).encode(),
                                         headers={"Content-Type": "application/json"})
        try:
            with open_authenticated(request, connection, remaining, ssl_context) as answer:
                body = json.loads(answer.read().decode("utf-8"))
        except urllib.error.HTTPError as refused:
            if refused.code in REFUSED_CREDENTIALS_STATUSES:
                raise RerankerAuthError(refused_credentials_text("the reranker", base, refused.code, connection,
                                                                 "rerank")) from refused
            raise RerankerFault(f"the reranker at {base} answered HTTP {refused.code}") from refused
        except (urllib.error.URLError, TimeoutError, OSError) as unreachable:
            hint = untrusted_certificate_hint(getattr(unreachable, "reason", unreachable), connection, "rerank")
            raise RerankerUnreachable(f"could not reach the reranker at {base}: {unreachable}.{hint}") from unreachable
        try:
            return float(body["data"][0]["probs"][0])
        except (KeyError, IndexError, TypeError, ValueError) as malformed:
            raise RerankerFault(f"the reranker at {base} answered an unreadable body") from malformed

    def transport(query: str, documents: Sequence[str]) -> List[float]:
        deadline = time.monotonic() + timeout
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(concurrency, len(documents))))
        try:
            futures = [pool.submit(one, query, document, deadline) for document in documents]
            done, pending = concurrent.futures.wait(futures, timeout=max(0.0, deadline - time.monotonic()))
            if pending:
                raise RerankerUnreachable(
                    f"the reranker at {base} answered {len(done)} of {len(documents)} documents within {timeout:.0f} s"
                )
            return [future.result() for future in futures]
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    return transport


__all__ = ["HostFollowingReranker", "RERANK_MODEL", "Reranker", "RerankerAuthError", "RerankerFault",
           "RerankerNotConfigured", "RerankerUnreachable", "classify_payload", "vllm_classify_transport"]
