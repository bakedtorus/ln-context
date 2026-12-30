"""리뷰 시험 — 복구 계획기는 색인과 같은 글을 임베딩하는가.

설계는 복구 계획기가 받은 글마다 문서 프롬프트로 싸서 임베딩한다고 적고, 설계는 복구 계획기의
조각 규칙이 색인의 규칙(``pieces_of``, 기본값은 ``ItemCorpusIndexer.embed_text``)이라고 적는다. 색인의 조각은 이미
``document_embedding_text(gist, body)``로 싸인 글이므로, 계획기가 그 조각을 한 번 더 싸면 임베더가 받는 글이
«title: none | text: title: <요지> | text: <본문>»이 되어 색인이 그 node에 임베딩한 글과 달라진다.

이 시험은 계획기가 대상 node의 조각을 임베딩할 때 임베더가 받는 글이 색인이 같은 node에 임베딩하는 글과 같다는 것을
단언한다. 설계가 계획기의 두 번째 싸기를 걷었다.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.recovery.bundle_planner import BundlePlanner


class RecordingEmbedder:
    def __init__(self) -> None:
        self.texts: List[str] = []

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.texts.extend(texts)
        return [[1.0, 0.0] for _ in texts]


class OneNodeTarget:
    def searchable_texts(self) -> Dict[int, Tuple[str, str]]:
        return {7: ("요지", "본문")}


def test_the_planner_embeds_the_same_text_the_index_embeds_for_a_node() -> None:
    embedder = RecordingEmbedder()
    planner = BundlePlanner(None, None, OneNodeTarget(), None, embedder)  # type: ignore[arg-type]
    planner._target_matrix()  # noqa: SLF001 — 대상 행렬은 계획의 의미 대조가 쓰는 첫 임베딩 자리다
    assert embedder.texts == [ItemCorpusIndexer.embed_text("요지", "본문")]
