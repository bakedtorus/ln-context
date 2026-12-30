"""Moving a node index from form 1 to form 2 in batches.

The stage is a real disk index under a throwaway directory and a counting fake embedder. The defence cases make the
failure the migration must survive — the embedder dying in the middle, a server writing in form 1 while the migration
runs — and assert that the form stays as it was or that the late node is caught.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

import pytest

from read_stage import FAKE_GENERATION, WindowedFakeEmbedder, fake_routing_policy

from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.index_form_migration import MIGRATION_BATCH_CAP, MIGRATION_BATCH_NODES, migrate_index_form
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT
from lncontext.search.index_form import LEGACY_FORM, ONE_PIECE_FORM, read_index_form
from lncontext.search.region_embedder import EmbeddingError

GIST = "요" * 120
SHORT = 1    # one piece in both forms
SPLIT = 2    # body under the cap, text past 900: two legacy pieces, one in form 2
LONG = 3     # body past the cap: legacy pieces in both forms


class CountingEmbedder:
    def __init__(self) -> None:
        self._inner = WindowedFakeEmbedder()
        self.texts: List[str] = []
        self.fail_on: str = ""

    def embed(self, texts: List[str]) -> List[List[float]]:
        if self.fail_on and any(self.fail_on in text for text in texts):
            raise EmbeddingError("could not reach the embedding server — the stage made it die")
        self.texts.extend(texts)
        return self._inner.embed(texts)


def _rows() -> Dict[int, Tuple[str, str]]:
    return {
        SHORT: ("짧은 요지", "짧은 본문 낱말"),
        SPLIT: (GIST, "나" * BODY_MAX_CHARS_DEFAULT),
        LONG: (GIST, "다" * (BODY_MAX_CHARS_DEFAULT + 600)),
    }


def _cache(root: Path) -> str:
    return str(root / "store" / "embed_cache.sqlite3")


def _indexer(root: Path, embedder: CountingEmbedder, form: int = 0) -> ItemCorpusIndexer:
    """form 0 = the server's indexer, which reads the form file; else a migration indexer of that form."""
    return ItemCorpusIndexer.beside(embedder, _cache(root), FAKE_GENERATION, fake_routing_policy(),
                                    form_source=None if form == 0 else (lambda: form))


def _legacy_index(root: Path, embedder: CountingEmbedder) -> ItemCorpusIndexer:
    server = _indexer(root, embedder)
    assert server.index_form() == LEGACY_FORM
    assert server.reconcile(_rows()) == 3
    return server


def test_only_the_node_whose_pieces_change_is_embedded_and_the_form_goes_up(tmp_path: Path) -> None:
    embedder = CountingEmbedder()
    server = _legacy_index(tmp_path, embedder)
    directory = Path(server.index_directory())
    embedder.texts.clear()

    result = migrate_index_form(directory, lambda form: _indexer(tmp_path, embedder, form), _rows, MIGRATION_BATCH_NODES)

    assert (result.form_before, result.form_after) == (LEGACY_FORM, ONE_PIECE_FORM)
    assert (result.reindexed, result.caught_up, result.legacy_kept, result.searchable) == (1, 0, 1, 3)
    assert embedder.texts == [ItemCorpusIndexer.embed_text(*_rows()[SPLIT])]  # the one-piece text, nothing else
    assert read_index_form(directory) == ONE_PIECE_FORM
    # The running server follows the form file: its reconcile now finds nothing to do.
    assert server.index_form() == ONE_PIECE_FORM
    embedder.texts.clear()
    assert server.reconcile(_rows()) == 0
    assert embedder.texts == []


def test_an_index_already_in_form_2_is_left_alone(tmp_path: Path) -> None:
    embedder = CountingEmbedder()
    server = _legacy_index(tmp_path, embedder)
    directory = Path(server.index_directory())
    migrate_index_form(directory, lambda form: _indexer(tmp_path, embedder, form), _rows, MIGRATION_BATCH_NODES)
    embedder.texts.clear()

    again = migrate_index_form(directory, lambda form: _indexer(tmp_path, embedder, form), _rows, MIGRATION_BATCH_NODES)

    assert not again.moved() and again.form_after == ONE_PIECE_FORM
    assert embedder.texts == []


def test_an_embedder_that_dies_leaves_the_form_at_1(tmp_path: Path) -> None:
    """The defence: a half-moved index never says form 2 — the next run starts that store again."""
    embedder = CountingEmbedder()
    server = _legacy_index(tmp_path, embedder)
    directory = Path(server.index_directory())
    embedder.fail_on = "나나나"

    with pytest.raises(EmbeddingError):
        migrate_index_form(directory, lambda form: _indexer(tmp_path, embedder, form), _rows, MIGRATION_BATCH_NODES)

    assert read_index_form(directory) == LEGACY_FORM
    assert server.index_form() == LEGACY_FORM
    # The run after the server came back moves it.
    embedder.fail_on = ""
    assert migrate_index_form(directory, lambda form: _indexer(tmp_path, embedder, form), _rows, MIGRATION_BATCH_NODES).moved()
    assert read_index_form(directory) == ONE_PIECE_FORM


def test_a_node_a_server_wrote_in_form_1_during_the_migration_is_caught_up(tmp_path: Path) -> None:
    """The defence: a server writes between the first pass and the form file — the second pass puts it right."""
    embedder = CountingEmbedder()
    server = _legacy_index(tmp_path, embedder)
    directory = Path(server.index_directory())
    late = (GIST, "라" * BODY_MAX_CHARS_DEFAULT)
    reads = {"count": 0}

    def rows_while_a_server_writes() -> Dict[int, Tuple[str, str]]:
        reads["count"] += 1
        if reads["count"] == 1:
            # The server writes right after the first read, before the form file: built in form 1, two pieces.
            assert server.admit(4, *late) == 2
            return _rows()
        return {**_rows(), 4: late}

    result = migrate_index_form(directory, lambda form: _indexer(tmp_path, embedder, form), rows_while_a_server_writes,
                                MIGRATION_BATCH_NODES)

    assert (result.reindexed, result.caught_up) == (1, 1)
    assert server.differing({**_rows(), 4: late}) == {}
    assert len(server.pieces_of(*late)) == 1


def _many_rows() -> Dict[int, Tuple[str, str]]:
    """Five nodes whose pieces change (numbers 10..50) between two that do not."""
    rows = {1: ("짧은 요지", "짧은 본문 낱말"), 99: (GIST, "다" * (BODY_MAX_CHARS_DEFAULT + 600))}
    rows.update({no: (GIST, chr(0xAC00 + no) * BODY_MAX_CHARS_DEFAULT) for no in (10, 20, 30, 40, 50)})
    return rows


def _legacy_many(root: Path, embedder: CountingEmbedder) -> ItemCorpusIndexer:
    server = _indexer(root, embedder)
    assert server.reconcile(_many_rows()) == 7
    embedder.texts.clear()
    return server


def test_a_batch_puts_in_at_most_limit_nodes_answers_the_cursor_and_leaves_the_form(tmp_path: Path) -> None:
    """One call's work is bounded by limit, not by the store: the time limit covers one batch."""
    embedder = CountingEmbedder()
    server = _legacy_many(tmp_path, embedder)
    directory = Path(server.index_directory())
    of_form = lambda form: _indexer(tmp_path, embedder, form)  # noqa: E731

    first = migrate_index_form(directory, of_form, _many_rows, 2)

    assert (first.reindexed, first.remaining, first.next_after_no) == (2, 3, 20)
    assert not first.finished() and not first.moved()
    assert len(embedder.texts) == 2
    assert read_index_form(directory) == LEGACY_FORM and server.index_form() == LEGACY_FORM

    second = migrate_index_form(directory, of_form, _many_rows, 2, first.next_after_no)
    assert (second.reindexed, second.remaining, second.next_after_no) == (2, 1, 40)
    assert read_index_form(directory) == LEGACY_FORM

    last = migrate_index_form(directory, of_form, _many_rows, 2, second.next_after_no)
    assert (last.reindexed, last.remaining, last.next_after_no) == (1, 0, 50)
    assert last.finished() and last.moved() and last.legacy_kept == 1
    assert read_index_form(directory) == ONE_PIECE_FORM
    # Each changed node was embedded once over the three batches — none twice, the unchanged ones never.
    assert len(embedder.texts) == 5
    assert server.differing(_many_rows()) == {}


def test_a_run_cut_between_batches_starts_again_without_embedding_what_it_put_in(tmp_path: Path) -> None:
    """The defence: the embedder dies in the second batch — the form stays 1, and a new pass from cursor 0 embeds
    only the nodes that still differ."""
    embedder = CountingEmbedder()
    server = _legacy_many(tmp_path, embedder)
    directory = Path(server.index_directory())
    of_form = lambda form: _indexer(tmp_path, embedder, form)  # noqa: E731
    first = migrate_index_form(directory, of_form, _many_rows, 2)
    embedder.fail_on = chr(0xAC00 + 30) * 3

    with pytest.raises(EmbeddingError):
        migrate_index_form(directory, of_form, _many_rows, 2, first.next_after_no)

    assert read_index_form(directory) == LEGACY_FORM
    embedder.fail_on = ""
    embedder.texts.clear()
    again = migrate_index_form(directory, of_form, _many_rows, MIGRATION_BATCH_NODES)
    assert again.finished() and again.reindexed == 3
    assert len(embedder.texts) == 3


@pytest.mark.parametrize("limit, after_no", [(0, 0), (MIGRATION_BATCH_CAP + 1, 0), (True, 0), (2, -1), (2, None)])
def test_a_limit_or_cursor_out_of_range_is_refused_before_anything_is_read(tmp_path: Path, limit, after_no) -> None:
    embedder = CountingEmbedder()
    server = _legacy_many(tmp_path, embedder)
    directory = Path(server.index_directory())

    def never_read() -> Dict[int, Tuple[str, str]]:
        raise AssertionError("the rows were read for a refused batch")

    with pytest.raises(ValueError):
        migrate_index_form(directory, lambda form: _indexer(tmp_path, embedder, form), never_read, limit, after_no)
    assert read_index_form(directory) == LEGACY_FORM and embedder.texts == []
