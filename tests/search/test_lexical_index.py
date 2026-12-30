"""BM25 낱말 색인과 섞음의 글자 규칙."""

from __future__ import annotations

import math

import pytest

from lncontext.search.lexical_index import LexicalIndex, applies_to, tokens


def test_tokens_split_hangul_into_bigrams_and_keep_lowercased_identifiers() -> None:
    assert tokens("모델을 바꾸면 GPU 가 already_shown_nos") == ["모델", "델을", "바꾸", "꾸면", "gpu", "already_shown_nos"]


@pytest.mark.parametrize("query, expected", [
    ("임베딩 문턱", True),
    ("ln-context 세션 승인", True),
    ("already_shown_nos", True),
    ("already_shown_nos?", True),
    ("similar_nos close_basis", True),
    ("VerbatimQuery bge3", True),
    ("Where is SEARCH_CAP applied?", False),
    ("lnportableio", False),
    ("MCP server", False),
    ("123 456", False),
])
def test_applies_to_hangul_or_a_query_made_only_of_identifier_shaped_words(query: str, expected: bool) -> None:
    assert applies_to(query) is expected


def _index() -> LexicalIndex:
    index = LexicalIndex()
    index.admit(1, "", "alpha beta")
    index.admit(2, "", "alpha alpha gamma")
    index.admit(3, "", "delta")
    return index


def test_scores_follow_okapi_bm25_by_hand() -> None:
    top = dict(_index().top("alpha", None, 5))
    idf = math.log(1 + (3 - 2 + 0.5) / (2 + 0.5))
    assert top[1] == pytest.approx(idf)  # 길이 2 = 평균 2, tf 1
    assert top[2] == pytest.approx(idf * 4.4 / 3.65)  # 길이 3, tf 2
    assert 3 not in top
    assert [no for no, _ in _index().top("alpha", None, 5)] == [2, 1]


def test_the_allowed_numbers_recount_the_population() -> None:
    narrowed = dict(_index().top("alpha", {1, 2}, 5))
    assert narrowed[1] == pytest.approx(math.log(1 + 0.5 / 2.5) * 2.2 / (1 + 1.2 * (0.25 + 0.75 * 2 / 2.5)))


def test_admit_again_and_retract_change_the_answer() -> None:
    index = _index()
    index.admit(3, "", "alpha")
    assert 3 in dict(index.top("alpha", None, 5))
    index.retract(3)
    assert 3 not in dict(index.top("alpha", None, 5)) and len(index) == 2
    assert index.top("", None, 5) == [] and index.top("zzz", None, 5) == []
