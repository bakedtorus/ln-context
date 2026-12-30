"""TextEmbedder — 임베더가 만족해야 하는 최소 계약 (Protocol).

★**이름이 아니라 모양이 계약이다**(2026-07-29): 파일 축의
:class:`~lncontext.search.region_embedder.RegionEmbedder`도, 진술 축을 감싸는
:class:`~lncontext.search.memoizing_embedder.MemoizingEmbedder`도 상속 없이
그대로 들어온다 — 두 리콜 채널이 **같은 벡터 공간**을 쓰는 것이 그 배선의
요점이다.

★**왜 이 자리로 나왔나**: 이 모양이 두 곳에서 필요해졌다 — 색인
(:class:`~lncontext.body.corpus_indexer.CorpusIndexer`)이 받는 쪽이고,
캐싱 래퍼가 *되는* 쪽이다. 같은 Protocol을 두 번 적으면 그 순간 계약이 둘로
갈린다 — 그래서 정의는 **여기 하나**이고, 구현들이 사는
:mod:`lncontext.search`에 둔다(색인이 임베더 계약을 소유하는 것이 아니라
임베더 쪽이 소유한다).
"""

from __future__ import annotations

from typing import List, Protocol


class TextEmbedder(Protocol):
    """텍스트 열 → 벡터 열 (같은 순서·같은 길이). 시험은 fake를 넣는다."""

    def embed(self, texts: List[str]) -> List[List[float]]: ...
