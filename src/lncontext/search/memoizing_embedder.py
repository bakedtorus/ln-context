"""MemoizingEmbedder — 임베더 하나를 내용-주소 캐시로 감싼 임베더.

★**왜 여기가 자리인가**(설계): 비싼 파생은 임베딩 호출 하나뿐이고, 색인의
나머지 상태(진술·좌표·발췌)는 **durable이 이미 SSOT**다. 그걸 직렬화하면 진실이
한 벌 더 생긴다 — 그래서 스냅샷하는 것은 «색인»이 아니라 «임베딩»이고, 그 접점이
:class:`~lncontext.search.text_embedder.TextEmbedder` 모양이다. 이 래퍼 하나로
:class:`~lncontext.body.corpus_indexer.CorpusIndexer`·드레인·커서 로직은
**한 줄도 안 바뀐다**.

★**캐시는 권한이 아니다**: 히트든 미스든 답은 *같은 함수의 같은 값*이다(내용
해시 = 순수 메모이제이션). 그래서 캐시 파일은 **언제 지워도 안전**하고, 캐시가
깨져도(:class:`~lncontext.search.embedding_memo.EmbeddingMemo`가 loud하게 접고
빈손으로 답한다) 임베딩은 그냥 느려질 뿐 멈추지 않는다.

실측: 배치 64 임베딩 **545 ms** ↔ 같은 배치 캐시 조회 **0.8 ms**.
전량으로는 콜드 필 ~242초 ↔ 웜 필 ~0.75초.

캐시는 :class:`~lncontext.search.embedding_cache.EmbeddingCache` 꼴로만 안다 — 봉인 포트가 있는 배치에서는
그 자리에 봉인 레코드 캐시가 선다.

상태는 private, 개념적 행동(embed)으로만 접근.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Sequence

from lncontext.search.embedding_cache import EmbeddingCache
from lncontext.search.region_embedder import EmbeddingError
from lncontext.search.text_embedder import TextEmbedder

logger = logging.getLogger(__name__)


class MemoizingEmbedder:
    """감싼 임베더와 **같은 모양**(embed) — 아는 것은 안 묻는다."""

    def __init__(self, inner: TextEmbedder, memo: EmbeddingCache) -> None:
        """*memo* 는 :class:`~lncontext.search.embedding_cache.EmbeddingCache` 꼴이면 된다 — 평문 꼴이든 봉인 꼴이든."""
        self._inner = inner
        self._memo = memo

    def embed(self, texts: List[str]) -> List[List[float]]:
        """*texts*를 벡터로 — 캐시에 있는 것은 조회, 없는 것만 실제 임베딩.

        ★**중복은 한 번만 계산한다**: 같은 텍스트가 배치 안에 두 번 있으면
        미스 목록에서 접힌다(순서는 보존). 반환은 언제나 *들어온 순서·같은
        길이*라 감싼 쪽이 캐시의 존재를 모른다.

        ★히트/미스는 **배치 단위로 한 줄**만 남긴다: 항목마다
        찍으면 전량 필 한 번에 3만 줄이 되어 로그가 로그를 덮는다. 웜/콜드
        판정에 필요한 것은 «이 배치에서 몇이 히트했나»이고 그 눈금이 배치다.
        """
        if not texts:
            return []
        known = self._memo.known(texts)
        unique = list(dict.fromkeys(texts))
        missing = [text for text in unique if text not in known]
        logger.debug(
            "embed cache batch: asked %d · unique %d · hits %d · "
            "misses %d",
            len(texts), len(unique), len(known), len(missing),
        )
        if missing:
            known.update(self._compute(missing))
        return [known[text] for text in texts]

    def _compute(self, missing: List[str]) -> Dict[str, List[float]]:
        """미스만 실제 임베더로 계산하고 캐시에 적는다 — 개수는 loud하게 검사.

        감싼 임베더가 개수를 어긴 채로 흐르면 아래에서 *조용한 KeyError*가
        나므로 여기서 세어 말한다. 실제 임베더의 예외는 **그대로
        올린다** — 캐시가 임베딩 실패를 삼키면 색인이 빈 채로 정상인 척한다.
        """
        vectors = self._inner.embed(missing)
        if len(vectors) != len(missing):
            raise EmbeddingError(
                f"expected {len(missing)} vectors, got {len(vectors)}"
            )
        pairs = _paired(missing, vectors)
        self._memo.learn(pairs)
        return dict(pairs)


def _paired(
    texts: Sequence[str], vectors: Sequence[List[float]]
) -> List[tuple[str, List[float]]]:
    return [(text, list(vector)) for text, vector in zip(texts, vectors)]
