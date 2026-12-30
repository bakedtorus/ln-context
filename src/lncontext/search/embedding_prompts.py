"""embedding_prompts — 임베더에 넣는 글의 꼴 한 자리.

embeddinggemma-2는 문서와 질의에 서로 다른 검색 프롬프트를 씌운다(모델 카드). 색인·표류 계량·복구 계획은 문서 글을,
검색과 대면의 질의는 질의 글을 임베딩한다. 꼴이 이 모듈 하나에만 있어야 색인과 질의가 같은 약속을 따른다. 꼴을 바꾸면
:data:`~lncontext.body.corpus_assembly.EMBED_TEXT_FORMAT` 도 함께 바꾸어 캐시와 색인을 접는다.
"""

from __future__ import annotations

# 요지가 없을 때 title 자리에 쓰는 낱말 — 모델 카드의 예(«title: none»)와 같다.
NO_TITLE = "none"


def document_embedding_text(gist: str, body: str) -> str:
    """문서 하나의 임베딩 글 — «title: {요지 또는 none} | text: {본문}»."""
    return f"title: {gist or NO_TITLE} | text: {body}"


def query_embedding_text(query: str) -> str:
    """질의 하나의 임베딩 글 — «task: search result | query: {질의}»."""
    return f"task: search result | query: {query}"


__all__ = ["NO_TITLE", "document_embedding_text", "query_embedding_text"]
