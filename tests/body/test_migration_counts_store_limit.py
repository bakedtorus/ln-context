"""The design against the design: the index form migration's legacy count uses the store's
body limit, not the unset 900.

The design names as a finishing condition «이행 셈이 그 값으로 세는 시험». This test moves a form-1 index to form 2
with a migration indexer whose body limit is 3000 and asserts that a body between 900 and 3000 becomes one piece and
is not counted as legacy, while a body past 3000 is.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

from read_stage import FAKE_GENERATION, WindowedFakeEmbedder, fake_routing_policy

from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.index_form_migration import MIGRATION_BATCH_NODES, migrate_index_form
from lncontext.search.index_form import LEGACY_FORM, ONE_PIECE_FORM, read_index_form

RAISED = 3000
GIST = "요" * 120
SHORT, BETWEEN, PAST = 1, 2, 3


class CountingEmbedder:
    def __init__(self) -> None:
        self._inner = WindowedFakeEmbedder()
        self.texts: List[str] = []

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.texts.extend(texts)
        return self._inner.embed(texts)


def _rows() -> Dict[int, Tuple[str, str]]:
    return {
        SHORT: ("짧은 요지", "짧은 본문 낱말"),
        BETWEEN: (GIST, "나" * 2000),
        PAST: (GIST, "다" * (RAISED + 500)),
    }


def _indexer(root: Path, embedder: CountingEmbedder, form: int = 0) -> ItemCorpusIndexer:
    return ItemCorpusIndexer.beside(embedder, str(root / "store" / "embed_cache.sqlite3"), FAKE_GENERATION,
                                    fake_routing_policy(), form_source=None if form == 0 else (lambda: form),
                                    body_max_chars=RAISED)


def test_the_migration_counts_legacy_nodes_by_the_stores_limit(tmp_path: Path) -> None:
    embedder = CountingEmbedder()
    server = _indexer(tmp_path, embedder)
    assert server.index_form() == LEGACY_FORM
    assert server.reconcile(_rows()) == 3
    directory = Path(server.index_directory())
    embedder.texts.clear()

    result = migrate_index_form(directory, lambda form: _indexer(tmp_path, embedder, form), _rows,
                                MIGRATION_BATCH_NODES)

    assert read_index_form(directory) == ONE_PIECE_FORM
    assert (result.reindexed, result.legacy_kept, result.searchable) == (1, 1, 3)
    assert embedder.texts == [ItemCorpusIndexer.embed_text(*_rows()[BETWEEN])]
