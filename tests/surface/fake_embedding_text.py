"""시험 임베더가 프롬프트 틀을 걷는 한 자리.

제품은 문서를 «title: {요지 또는 none} | text: {본문}», 질의를 «task: search result | query: {질의}»로 임베딩한다. 시험의
낱말 가방 임베더가 틀의 낱말까지 세면 모든 글이 같은 낱말 다섯을 나눠 가져 코사인이 부풀고 표류가 줄어든다. 그래서
두 시험 무대(tests/body/read_stage, tests/surface/surface_stage)의 가짜 임베더는 이 함수로 틀을 걷은 글만 센다.
표면 무대 곁에 두는 것은, 그 무대를 import하는 자식 프로세스들이 이 폴더만 경로에 넣기 때문이다.
틀의 꼴은 제품 모듈의 두 함수에서 읽으므로, 꼴이 바뀌면 이 자리도 함께 따라간다.
"""

from __future__ import annotations

from lncontext.search.embedding_prompts import NO_TITLE, document_embedding_text, query_embedding_text

_QUERY_HEAD = query_embedding_text("")
_TITLE_HEAD, _TEXT_HEAD = document_embedding_text(NO_TITLE, "").split(NO_TITLE)


def content_of_embedding_text(text: str) -> str:
    """프롬프트 틀을 걷은 글 — 질의면 질의, 문서면 «요지\\n본문»(요지가 none이면 본문), 틀이 없으면 그대로."""
    if text.startswith(_QUERY_HEAD):
        return text[len(_QUERY_HEAD):]
    if text.startswith(_TITLE_HEAD) and _TEXT_HEAD in text:
        title, body = text[len(_TITLE_HEAD):].split(_TEXT_HEAD, 1)
        return body if title == NO_TITLE else f"{title}\n{body}"
    return text


__all__ = ["content_of_embedding_text"]
