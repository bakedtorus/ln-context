"""EmbeddingCache — the shape of the embedding cache :class:`~lncontext.search.memoizing_embedder.MemoizingEmbedder` knows.

:class:`~lncontext.search.embedding_memo.EmbeddingMemo` fills it; a test may give another. This module imports no
implementation.
"""

from __future__ import annotations

from typing import Dict, List, Protocol, Sequence, Tuple


class EmbeddingCache(Protocol):
    """내용 주소 임베딩 캐시 — 아는 것만 돌려주고, 새로 안 것만 적는다."""

    def known(self, texts: Sequence[str]) -> Dict[str, List[float]]:
        """*texts* 가운데 캐시가 아는 것만 텍스트→벡터로(모르면 빠진다)."""
        ...

    def learn(self, pairs: Sequence[Tuple[str, List[float]]]) -> None:
        """새로 계산된 (텍스트, 벡터)를 적는다 — 같은 key는 다시 적지 않는다."""
        ...


__all__ = ["EmbeddingCache"]
