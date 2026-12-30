"""리뷰 시험(설계의 끝나는 조건 둘째) — 표류 계량은 두 본문을 문서 글로 싸서 임베딩한다.

설계의 끝나는 조건은 대본 transport가 받은 글로 색인·검색·표류·복구의 꼴을 보이는 시험이다. 구현이 더한
시험은 색인과 검색의 꼴을 보이므로, 이 시험이 표류의 꼴을 공개 연산 ``CorpusConfrontation.drift``로 본다.
"""

from __future__ import annotations

from typing import List

from lncontext.body.confrontation import CorpusConfrontation
from lncontext.search.embedding_prompts import document_embedding_text


class RecordingEmbedder:
    def __init__(self) -> None:
        self.texts: List[str] = []

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.texts.extend(texts)
        return [[1.0, 0.0] for _ in texts]


def test_drift_embeds_both_bodies_with_the_document_prompt_and_no_title() -> None:
    embedder = RecordingEmbedder()
    confrontation = CorpusConfrontation.__new__(CorpusConfrontation)
    confrontation._embedder = embedder  # type: ignore[attr-defined]  # noqa: SLF001 — 대본 임베더만 꽂는다
    assert confrontation.drift("옛 본문", "새 본문") == 0.0
    assert embedder.texts == [document_embedding_text("", "옛 본문"), document_embedding_text("", "새 본문")]
