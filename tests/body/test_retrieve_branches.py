"""retrieve의 후보·순위·고지 갈래와 낱말 받침."""

from __future__ import annotations

from typing import List, Sequence

from read_stage import ReadStage
from write_stage import CONCEPT

from lncontext.body.confrontation import LEXICAL_GROUND, RetrieveCounts
from lncontext.body.corpus_reading import EMBEDDER_AUTH_FAILED, EMBEDDER_DOWN, INDEXING
from lncontext.interface_text import (
    NOTICE_LEXICAL_FALLBACK,
    NOTICE_RERANKER_UNAVAILABLE,
    text,
)
from lncontext.search.region_embedder import EmbeddingAuthError
from lncontext.search.reranker_client import Reranker, RerankerAuthError, RerankerUnreachable
from lncontextservice.search_settings import SEARCH_DEFAULTS, reranker_of_values


class _Scripted:
    """질의와 글을 받아 글의 길이를 점수로 답하는 대본 transport — 부른 횟수와 받은 글을 적는다."""

    def __init__(self) -> None:
        self.calls: List[Sequence[str]] = []

    def __call__(self, query: str, documents: Sequence[str]) -> List[float]:
        self.calls.append(tuple(documents))
        return [float(len(one)) for one in documents]


def _stage(reranker: Reranker | None = None) -> ReadStage:
    stage = ReadStage(floor=-1.0, reranker=reranker)
    for index in range(6):
        stage.plant(f"검색 컨셉 {index}", CONCEPT, body="검색 본문" + " 길이" * index)
    return stage


def _kinds(report) -> List[str]:  # noqa: ANN001
    return [one.kind for one in report.reading.notices]


def test_more_candidates_than_output_are_reranked_by_score() -> None:
    script = _Scripted()
    stage = _stage(Reranker(script, "scripted"))
    report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=2, candidates=5, cosine_floor=-1.0))
    assert len(script.calls) == 1 and len(script.calls[0]) == 5
    # 가장 긴 글 둘이 앞에 선다 — 대본 점수가 글 길이다.
    lengths = [len(hit.gist) + len(stage.write.ctx.projection().current_of(hit.item_no).body) for hit in report.reading.hits]
    assert lengths == sorted(lengths, reverse=True) and len(report.reading.hits) == 2
    boundary = report.boundary()
    assert boundary["reranked_flag"] is True and boundary["candidate_count"] == 5 and "rerank_ms" in boundary
    assert NOTICE_RERANKER_UNAVAILABLE not in _kinds(report)


def _unavailable(reranker: Reranker | None, reason: str) -> None:
    stage = _stage(reranker)
    report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=2, candidates=5, cosine_floor=-1.0))
    first = report.reading.notices[0]
    assert first.kind == NOTICE_RERANKER_UNAVAILABLE
    assert first.values == {"reason_tag": reason, "notice_text": text("notice.reranker_unavailable", reason_tag=reason),
                            "severity_tag": "warning"}
    assert len(report.reading.hits) == 2 and report.boundary()["reranked_flag"] is False


def test_a_missing_reranker_answers_in_candidate_order_with_a_leading_warning() -> None:
    _unavailable(None, "reranker_not_configured")


def test_an_unreachable_reranker_answers_in_candidate_order_with_a_leading_warning() -> None:
    def refuse(query: str, documents: Sequence[str]) -> List[float]:
        raise RerankerUnreachable("connection refused")
    _unavailable(Reranker(refuse, "http://127.0.0.1:9"), "reranker_unreachable")


def test_a_wrong_answer_from_the_reranker_answers_in_candidate_order_with_a_leading_warning() -> None:
    _unavailable(Reranker(lambda query, documents: [1.0], "scripted"), "reranker_fault")


def test_a_reranker_that_refuses_the_key_has_its_own_reason_and_says_where_to_look() -> None:
    cause = "the reranker at http://h refused the API key (HTTP 401). Check rerank_api_key_env in /x/search_settings.json."

    def refuse(query: str, documents: Sequence[str]) -> List[float]:
        raise RerankerAuthError(cause)
    stage = _stage(Reranker(refuse, "http://h"))
    report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=2, candidates=5, cosine_floor=-1.0))
    first = report.reading.notices[0]
    assert first.kind == NOTICE_RERANKER_UNAVAILABLE and first.values["reason_tag"] == "reranker_auth_failed"
    assert first.values["notice_text"].endswith(cause)
    assert len(report.reading.hits) == 2 and report.boundary()["reranked_flag"] is False


def test_the_reranker_notice_does_not_repeat_a_key_put_where_a_variable_name_goes() -> None:
    mistaken = "sk_live_abc123DEF"
    values = {**SEARCH_DEFAULTS, "rerank_host": "http://h", "rerank_api_key_env": mistaken}
    stage = _stage(reranker_of_values(lambda: values, "/x/search_settings.json", {}))
    report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=2, candidates=5, cosine_floor=-1.0))
    first = report.reading.notices[0]
    assert first.values["reason_tag"] == "reranker_auth_failed"
    assert "rerank_api_key_env in /x/search_settings.json" in first.values["notice_text"]
    assert mistaken not in str([one.values for one in report.reading.notices]) and len(report.reading.hits) == 2


def test_fewer_candidates_than_output_return_what_there_is() -> None:
    # 후보가 출력 이하여도 둘 이상이면 리랭크한다 — 리랭커가 없으면 그 사실을 경고로 싣는다.
    stage = _stage(None)
    report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=10, candidates=20, cosine_floor=-1.0))
    assert len(report.reading.hits) == report.boundary()["candidate_count"] <= 10
    assert report.reading.notices[0].kind == NOTICE_RERANKER_UNAVAILABLE


def test_a_single_candidate_needs_no_reranker_and_no_notice() -> None:
    script = _Scripted()
    stage = ReadStage(floor=-1.0, reranker=Reranker(script, "scripted"))
    stage.plant("하나뿐인 컨셉", CONCEPT, body="하나뿐인 본문")
    report = stage.recall.build("하나뿐인 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=10, candidates=20, cosine_floor=0.99))
    assert report.boundary()["candidate_count"] <= 1 and script.calls == []
    assert NOTICE_RERANKER_UNAVAILABLE not in _kinds(report)


def test_the_floor_drops_candidates_below_it() -> None:
    stage = _stage(None)
    report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=10, candidates=20, cosine_floor=0.999))
    assert report.boundary()["candidate_count"] == 0 and report.reading.hits == ()


def test_a_query_without_hangul_or_identifiers_does_not_fuse_words() -> None:
    stage = _stage(None)
    report = stage.recall.build("plain english words", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=2, candidates=2, cosine_floor=-1.0))
    assert report.boundary()["lexical_fused_flag"] is False


def test_a_dead_embedder_answers_bm25_in_scope_without_reranking() -> None:
    script = _Scripted()
    stage = _stage(Reranker(script, "scripted"))
    stage.embedder.fails = True
    report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=2, candidates=5, cosine_floor=-1.0))
    assert report.degradation() == EMBEDDER_DOWN and script.calls == []
    assert len(report.reading.hits) == 2 and all(hit.similarity_ground == LEXICAL_GROUND for hit in report.reading.hits)
    first = report.reading.notices[0]
    assert first.kind == NOTICE_LEXICAL_FALLBACK and first.values["reason_tag"] == EMBEDDER_DOWN


def test_nodes_the_index_has_not_covered_are_fused_from_bm25() -> None:
    stage = _stage(None)
    planted = sorted(stage.corpus.rows(None))
    kept = planted[:2]
    stage.strip_index(keep=kept)
    report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=10, candidates=20, cosine_floor=0.5))
    numbers = set(report.numbers())
    # 색인이 덮지 못한 번호도 결과에 선다 — 코사인을 모르므로 문턱은 그 번호를 빼지 않는다.
    assert numbers - set(kept)
    assert report.degradation() == INDEXING
    assert report.reading.notices[0].kind == NOTICE_LEXICAL_FALLBACK
    assert report.reading.notices[0].values["reason_tag"] == "indexing"
    # 사유마다 제 문면 — indexing은 임베더가 살아 있으므로 «임베더를 쓸 수 없다»고 말하지 않는다.
    assert report.reading.notices[0].values["notice_text"] == text("notice.lexical_fallback.indexing")


def test_the_draft_confrontation_answers_bm25_when_the_embedder_is_down() -> None:
    stage = _stage(None)
    stage.embedder.fails = True
    seen = stage.confrontation.search("검색 컨셉", "검색 본문", CONCEPT, None)
    assert seen.hits and all(hit.similarity_ground == LEXICAL_GROUND for hit in seen.hits)
    assert seen.notices[0].kind == NOTICE_LEXICAL_FALLBACK


def test_an_embedder_that_refuses_the_key_answers_words_with_its_own_reason_in_both_searches(monkeypatch) -> None:  # noqa: ANN001
    cause = "the embedding server at http://h refused the API key (HTTP 403). Check embed_api_key_env in /x/s.json."
    stage = _stage(None)

    def refuse(texts: List[str]) -> List[List[float]]:
        raise EmbeddingAuthError(cause)
    monkeypatch.setattr(stage.embedder, "embed", refuse)
    report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                counts=RetrieveCounts(output=2, candidates=5, cosine_floor=-1.0))
    drafted = stage.confrontation.search("검색 컨셉", "검색 본문", CONCEPT, None)
    assert report.degradation() == drafted.boundary["degradation"] == EMBEDDER_AUTH_FAILED
    for hits, notice in ((report.reading.hits, report.reading.notices[0]), (drafted.hits, drafted.notices[0])):
        assert hits and all(hit.similarity_ground == LEXICAL_GROUND for hit in hits)
        assert notice.kind == NOTICE_LEXICAL_FALLBACK
        assert notice.values == {
            "reason_tag": EMBEDDER_AUTH_FAILED, "severity_tag": "warning",
            "notice_text": text("notice.lexical_fallback.embedder_auth_failed", detail=cause)}
