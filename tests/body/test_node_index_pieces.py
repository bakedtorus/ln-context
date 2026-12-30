"""The piece rule of each index form (the store's body limit)."""

from __future__ import annotations

import pytest

from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.node_index_pieces import WHOLE_TEXT_REGION, node_index_pieces
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT as BODY_MAX_CHARS
from lncontext.search.document_chunking import DocumentChunking
from lncontext.search.index_form import LEGACY_FORM, ONE_PIECE_FORM

LEGACY = DocumentChunking()
GIST = "요" * 120


def _pieces(form: int, gist: str, body: str, body_max_chars: int = BODY_MAX_CHARS) -> list:
    return node_index_pieces(form, ItemCorpusIndexer.embed_text(gist, body), len(body), LEGACY, body_max_chars)


def test_a_body_at_the_cap_is_one_piece_in_form_2_though_the_text_is_past_900() -> None:
    body = "가" * BODY_MAX_CHARS
    text = ItemCorpusIndexer.embed_text(GIST, body)
    assert len(text) > 900 and len(LEGACY.pieces(text)) == 2  # the legacy rule cuts it in two
    pieces = _pieces(ONE_PIECE_FORM, GIST, body)
    assert [(piece.region(), piece.text()) for piece in pieces] == [(WHOLE_TEXT_REGION, text)]


def test_a_body_with_headings_under_the_cap_is_one_piece_in_form_2() -> None:
    body = "# 절 하나\n가나다\n## 절 둘\n라마바"
    assert len(LEGACY.pieces(body)) == 2
    assert [piece.text() for piece in _pieces(ONE_PIECE_FORM, "", body)] == [ItemCorpusIndexer.embed_text("", body)]


def test_a_body_past_the_cap_keeps_the_legacy_pieces_in_form_2() -> None:
    body = "가" * (BODY_MAX_CHARS + 1)
    text = ItemCorpusIndexer.embed_text(GIST, body)
    assert [p.content_hash() for p in _pieces(ONE_PIECE_FORM, GIST, body)] == \
        [p.content_hash() for p in LEGACY.pieces(text)]


def test_form_1_is_the_legacy_rule_for_every_body() -> None:
    body = "가" * BODY_MAX_CHARS
    text = ItemCorpusIndexer.embed_text(GIST, body)
    assert [p.content_hash() for p in _pieces(LEGACY_FORM, GIST, body)] == \
        [p.content_hash() for p in LEGACY.pieces(text)]


@pytest.mark.parametrize("form", [LEGACY_FORM, ONE_PIECE_FORM])
def test_a_blank_text_has_no_piece(form: int) -> None:
    assert _pieces(form, "", "   \n ") == []


def test_a_short_text_is_the_same_piece_in_both_forms() -> None:
    """Its fingerprint does not change, so the migration does not embed it again."""
    one = _pieces(ONE_PIECE_FORM, "요지", "짧은 본문")
    legacy = _pieces(LEGACY_FORM, "요지", "짧은 본문")
    assert [p.content_hash() for p in one] == [p.content_hash() for p in legacy]


def test_an_unknown_form_is_refused() -> None:
    with pytest.raises(ValueError):
        node_index_pieces(3, "글", 1, LEGACY, BODY_MAX_CHARS)


def test_a_raised_limit_makes_a_longer_body_one_piece_and_a_body_past_it_legacy() -> None:
    """A project limit of 3000: 2500 characters is one piece, 3500 keeps the legacy pieces."""
    within = "가" * 2500
    text = ItemCorpusIndexer.embed_text(GIST, within)
    assert [piece.text() for piece in _pieces(ONE_PIECE_FORM, GIST, within, 3000)] == [text]
    past = "가" * 3500
    past_text = ItemCorpusIndexer.embed_text(GIST, past)
    assert [p.content_hash() for p in _pieces(ONE_PIECE_FORM, GIST, past, 3000)] == \
        [p.content_hash() for p in LEGACY.pieces(past_text)]
    # The same 2500 characters under the unset limit are legacy pieces: the limit, not the length alone, decides.
    assert len(_pieces(ONE_PIECE_FORM, GIST, within)) > 1


def test_the_indexer_carries_its_body_limit_into_the_piece_rule(tmp_path) -> None:
    from lncontext.search.text_embedder import TextEmbedder  # noqa: F401 — the port the stub stands for
    from lnsealedrecord.routing_policy import RoutingPolicy

    class _Embedder:
        def embed(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def dimension(self) -> int:
            return 2

    policy = RoutingPolicy(bucket_target=720, routing_threshold=20_000, retrain_ratio=0.3, rebuild_ratio=0.3,
                           budget_share=0.2, budget_floor=4_000, budget_ceiling=20_000)
    indexer = ItemCorpusIndexer.beside(_Embedder(), str(tmp_path / "embed_cache.sqlite3"), "g", policy,
                                       form_source=lambda: ONE_PIECE_FORM, body_max_chars=3000)
    assert indexer.body_max_chars() == 3000
    assert len(indexer.pieces_of(GIST, "가" * 2500)) == 1
    assert indexer.with_form(ONE_PIECE_FORM).body_max_chars() == 3000


def test_raising_the_limit_makes_reconciliation_pick_only_the_nodes_between_the_limits(tmp_path) -> None:
    """after the limit moves from 900 to 3000, the reconciliation's differing picks the node whose body
    lies between the two limits — its pieces changed — and leaves the short and the long nodes alone."""
    from lnsealedrecord.routing_policy import RoutingPolicy

    class _Embedder:
        def embed(self, texts):
            return [[1.0, float(len(text) % 7)] for text in texts]

        def dimension(self) -> int:
            return 2

    policy = RoutingPolicy(bucket_target=720, routing_threshold=20_000, retrain_ratio=0.3, rebuild_ratio=0.3,
                           budget_share=0.2, budget_floor=4_000, budget_ceiling=20_000)
    cache = str(tmp_path / "embed_cache.sqlite3")
    rows = {1: (GIST, "짧은 본문"), 2: (GIST, "가" * 2500), 3: (GIST, "나" * 3500)}
    before = ItemCorpusIndexer.beside(_Embedder(), cache, "g", policy, form_source=lambda: ONE_PIECE_FORM,
                                      body_max_chars=900)
    before.admit_many(rows)
    assert before.differing(rows) == {}
    after = ItemCorpusIndexer.beside(_Embedder(), cache, "g", policy, form_source=lambda: ONE_PIECE_FORM,
                                     body_max_chars=3000)
    assert set(after.differing(rows)) == {2}
