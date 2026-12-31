"""corpus_assembly — 검색 층 조립의 **한 자리** (마지막).

계승 A1의 규율이 그대로 걸린다: **임베더·캐시의 조립 자리는 하나여야 한다** —
두 자리에서 조립하면 벡터 공간과 캐시 세대가 갈라지고, 갈라진 사실을 아무 표면도
말하지 않는다(색인과 대면이 서로 다른 공간에서 코사인을 재게 된다).

조립의 규약 둘(다음 조각이 지킬 것):

1. **같은 임베더 객체**를 :class:`~lncontext.body.corpus_indexer.ItemCorpusIndexer`
   와 :class:`~lncontext.body.confrontation.CorpusConfrontation` 에 넣는다 — 표류
   계량과 색인이 같은 캐시를 히트해야 예약→등록의 비용이 사실상 0이 된다
   (마지막).
2. **색인은 한 벌·프로세스 공유**(계승 스토어가 자기 락으로 thread-safe)이고,
   :class:`~lncontext.body.searchable_corpus.SearchableCorpus` 와
   ``CorpusConfrontation`` 은 **연결마다 한 벌**이다(sqlite thread-affine). 즉 쓰기
   스레드의 대면용 한 벌 ⊥ 읽기 연결의 recall용 한 벌이 같은 색인을 공유한다.

★**여기서 HTTP를 부르지 않는다.** :func:`build_ollama_embedder` 는 조립만 하고,
실제 임베딩은 첫 :meth:`embed` 에서 일어난다(캐시도 첫 사용에서 연다).

★**벡터는 프로세스보다 오래 산다**: 색인은 저장소 옆 디렉터리의
float16 행렬 파일과 sqlite 장부에 살고, 모든 프로세스가 그 파일을 메모리 매핑으로
읽는다. 그래서 기동에 남는 일은 «전량 다시 임베드»가 아니라 **화해**다
(:func:`fill_corpus_index`) — 장부에 없거나 지문이 달라진 항목만 임베드해 덧붙이고,
검색 가능 현행에 없는 장부 행을 끈다. 화해가 도는 동안의 정직은 ``indexing`` 라벨이
진다.

★**세대 문자열의 자리는 하나다**(:func:`embedder_generation`): 임베딩 캐시의 세대와
색인 디렉터리의 이름이 **같은 문자열**에서 나와야, 모델·색인텍스트 형식이 갈리는 날
캐시와 색인이 함께 접힌다. 두 자리에서 각자 지으면 그중 하나가 반드시 낡는다.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, List, Optional

from lncontext.body.corpus_indexer import (
    FILL_BATCH_CHUNKS,
    ItemCorpusIndexer,
)
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.search.embedding_cache import EmbeddingCache
from lncontext.search.embedding_memo import EmbeddingMemo
from lncontext.search.endpoint_connection import Endpoint, as_connection
from lncontext.search.managed_embedding_runtime import (
    managed_runtime,
    recovering_embed_transport,
)
from lncontext.search.memoizing_embedder import MemoizingEmbedder
from lncontext.search.region_embedder import (
    EmbedTransport,
    RegionEmbedder,
    ollama_embed_transport,
)
from lnportableio.loopback_endpoint import url_without_userinfo

logger = logging.getLogger(__name__)

# 검색 임베더(꼴). 72번 서버 ollama의 Q8_0 판이다 — bf16-text 태그는 MLX 전용이라 NVIDIA
# 서버에서 받지 못한다. 표류 문턱(write_thresholds)은 이 모델의 함수라 모델을 갈면 다시 잰다.
MEASURED_MODEL = "embeddinggemma-2:270m-q8_0-text"
MEASURED_DIMENSION = 768
# 캐시 세대 = (모델 id, 임베드텍스트 형식 버전) — 형식이 바뀌면 통째로 접힌다. 형식의 정본은 embedding_prompts다.
EMBED_TEXT_FORMAT = "gemma-title-text-v1"
# 모델의 컨텍스트 창(token). 모델 설정에서 가져오지 않는다: 196 ollama
# 0.40.19의 /api/show는 이 모델의 context_length를 262144(아키텍처 최대)로 답하고, 실제로 받는 창은 요청의
# num_batch가 정한다. 그래서 모델과 함께 이 자리에 두고, transport가 요청마다 싣는다. 프로젝트 본문 상한의 최대도
# 이 수를 같은 수의 한글 글자로 읽는다.
EMBED_CONTEXT_WINDOW_TOKENS = 8192


def embedder_generation(
    model: str = MEASURED_MODEL,
    embed_text_format: str = EMBED_TEXT_FORMAT,
) -> str:
    """캐시 세대 = (모델 id, 임베드텍스트 형식) — **이 한 자리**가 정본이다.

    임베딩 캐시가 «통째로 접을까»를 이 문자열로 판정하고, 색인 디렉터리가 그
    지문으로 이름을 받는다. 둘이 같은 문자열을 읽어야 세대가 갈리는 날 캐시와
    색인이 함께 갈린다(하나만 갈리면 옛 벡터가 새 답에 섞인다).
    """
    return f"{model}|{embed_text_format}"


class HostFollowingEmbedTransport:
    """부를 때마다 임베딩 서버 주소를 다시 묻는 transport — 주소가 바뀌면 그 주소의 transport를
    (관리형 런타임의 회복까지) 다시 짓는다. 그래서 설정 파일을 고친 다음 임베딩이 새 주소로 간다.

    *host_of* 는 주소 하나나 연결 명세(:class:`~lncontext.search.endpoint_connection.EndpointConnection`)를 답하고, 명세의
    어느 칸이든 바뀌면(API 키·헤더·CA 번들 포함) 다시 짓는다. *transport_of* 는 그 답을 그대로 받는다.

    *host_of* 의 거절(주소가 없음·깨진 설정)은 그대로 올라간다 — 앞의 주소로 조용히 잇지 않는다.
    """

    def __init__(self, host_of: Callable[[], Endpoint], transport_of: Callable[[Any], EmbedTransport]) -> None:
        self._host_of = host_of
        self._transport_of = transport_of
        self._lock = threading.Lock()
        self._endpoint: Optional[Endpoint] = None
        self._built: Optional[EmbedTransport] = None

    def host(self) -> Optional[str]:
        """The address the last call used, ``None`` before the first and after one whose transport could not be built."""
        with self._lock:
            return None if self._endpoint is None else as_connection(self._endpoint).host

    def __call__(self, model: str, texts: List[str]) -> List[List[float]]:
        endpoint = self._host_of()
        with self._lock:
            if self._built is None or endpoint != self._endpoint:
                if self._endpoint is not None:
                    self._say_change(as_connection(self._endpoint).host, as_connection(endpoint).host)
                # 새 명세로 짓지 못하면 앞의 transport로 잇지 않는다 — 다음 호출이 다시 짓는다.
                self._built, self._endpoint = None, None
                self._built = self._transport_of(endpoint)
                self._endpoint = endpoint
            built = self._built
        return built(model, texts)

    @staticmethod
    def _say_change(before: str, now: str) -> None:
        if before != now:
            logger.info("embedding server address changed — %s → %s", url_without_userinfo(before),
                        url_without_userinfo(now))
        else:
            logger.info("embedding server credentials or CA bundle changed — %s", url_without_userinfo(now))


def ollama_transport_of_host(host: Endpoint, model: str, managed_ollama_directory: Optional[str]) -> EmbedTransport:
    """주소나 연결 명세 *host* 의 ollama transport 한 벌 — 관리형 런타임 디렉터리가 있으면 닿지 못할 때 그것을 띄우는 회복을 감싼다."""
    transport = ollama_embed_transport(host, EMBED_CONTEXT_WINDOW_TOKENS)
    # 선택 기능의 seam 하나 — 디렉터리가 없으면 종전 그대로다.
    address = as_connection(host).host
    runtime = managed_runtime(address, model, managed_ollama_directory)
    if runtime is not None:
        logger.info(
            "managed embedding runtime enabled — %s (started only when %s "
            "cannot be reached)", managed_ollama_directory, address,
        )
        transport = recovering_embed_transport(transport, runtime)
    return transport


def build_ollama_embedder(
    cache_path: str,
    host_of: Callable[[], Endpoint],
    model: str = MEASURED_MODEL,
    dimension: int = MEASURED_DIMENSION,
    embed_text_format: str = EMBED_TEXT_FORMAT,
    managed_ollama_directory: Optional[str] = None,
) -> MemoizingEmbedder:
    """실 임베더 한 벌 — 내용-주소 캐시로 감싼 ollama 어댑터(**부르지 않는다**).

    조립만 한다: transport는 첫 임베딩에서, 캐시 파일은 첫 조회에서 열린다.
    *cache_path* 는 **프로젝트 층**에 둔다(계승 결정 — 그 프로젝트의 데이터는 그
    프로젝트 경로에).

    ★*host_of* 는 **자리 둘 중 하나**다(캐시와 나란히) — 부를 때마다 지금의 주소나 연결 명세를 답하고, 기본값이 없다. 접속처를
    기본 인자로 박아 두면 그 자리는 배선 어디에도 안 적히고, «어디의 ollama를
    쓰는가»가 코드 안에서만 사는 암묵 전제가 된다. 배선이 적을 **기본 문면**은
    설치기의 자리표 표가 나른다(문면과 기본값은 다르다).

    """
    generation = embedder_generation(model, embed_text_format)
    logger.debug(
        "embedder assembled — model %r · dimensions %d · cache %r "
        "· generation %r · endpoint read at each call",
        model,
        dimension,
        cache_path,
        generation,
    )
    transport = HostFollowingEmbedTransport(
        host_of, lambda host: ollama_transport_of_host(host, model, managed_ollama_directory))
    memo: EmbeddingCache = EmbeddingMemo(cache_path, generation, dimension)
    return MemoizingEmbedder(RegionEmbedder(model, dimension, transport), memo)


def fill_corpus_index(
    indexer: ItemCorpusIndexer,
    corpus: SearchableCorpus,
    batch: int = FILL_BATCH_CHUNKS,
    keep_going: Optional[Callable[[], bool]] = None,
) -> int:
    """검색 가능 현행과 색인 장부를 **대조**하고 모자란 것만 채운다.

    색인이 디스크에 살아 남으므로 기동의 일은 «전량 다시 채우기»가 아니라 화해다:
    장부에 없는 항목만 임베드해 덧붙이고, 내용 지문이 현행 본문의 조각과 다른
    항목도 없는 것으로 치며, 검색 가능 현행에 없는 장부 행은 끈다. 웜 기동에서는
    임베더를 **한 번도 안 부른다**.

    번호순인 것이 계약이다: ``covered_through`` 가 «N까지 봤다»를 말하려면
    채우기가 번호 축을 따라야 한다(의 ``indexing`` 라벨이 그 수를 쓴다).

    ★**모자란 것은 묶어서 태운다**(*batch* = 한 왕복에 묶는 조각 수): 항목마다 한
    왕복이면 비용이 «항목 수 × 왕복 고정비»가 된다(실측 5,335항목 =
    989.7초).

    임베더가 죽으면 **그대로 올린다** — 반쯤 찬 색인을 «다 찼다»로 접으면 그 뒤의
    recall이 조용히 적게 답한다.

    *keep_going* 은 **거둠 신호**다(배경 화해가 정지를 요청하는 문 — 묶음 사이에서만
    본다). 거둠으로 멈추면 돌려주는 수가 «앉은 것»이고 그 사실이
    :meth:`ItemCorpusIndexer.fill_halt` 에 남는다 — 멈춘 것을 «다 찼다»로 세지 않는다.
    """
    rows = corpus.rows()
    admitted = indexer.reconcile(
        {
            item_no: (current.gist, current.body)
            for item_no, current in rows.items()
        },
        batch=batch,
        keep_going=keep_going,
    )
    logger.info(
        "index reconcile — %d current nodes (through number %d · "
        "batch of %d chunks · %d newly admitted)",
        len(rows),
        indexer.covered_through(),
        batch,
        admitted,
    )
    return admitted
