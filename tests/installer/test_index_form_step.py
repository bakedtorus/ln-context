"""The installer's index form step — the stores it walks, its batches and the line each one gets.


The defence cases make what the step must survive inside the test — an embedding server that does not answer, a store
that raises — and assert the line and that the next store still runs.
"""

from __future__ import annotations

import io
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "body"))

from read_stage import FAKE_GENERATION, WindowedFakeEmbedder, fake_routing_policy  # noqa: E402

from lncontext.body.corpus_indexer import ItemCorpusIndexer  # noqa: E402
from lncontext.body.index_form_migration import MIGRATION_BATCH_NODES, IndexFormMigration  # noqa: E402
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT  # noqa: E402
from lncontext.search.region_embedder import EmbeddingError  # noqa: E402
from lncontext.store.store_qualification import STORE_FILE_NAME  # noqa: E402
from lncontextservice.access.project_registry import ProjectRegistry  # noqa: E402
from lncontextservice.installer.index_form_step import (  # noqa: E402
    WHERE,
    HeldStore,
    OpenedForMigration,
    held_stores,
    MigrationStalled,
    index_form_outcomes,
    migrate_in_batches,
)
from lninstallbase.installer_log import no_run_log  # noqa: E402
from lninstallbase.progress import ProgressStream  # noqa: E402
from lninstallbase.install_outcome import STATE_FAILED, STATE_SAME, STATE_SKIPPED, STATE_WROTE  # noqa: E402
from lncontextservice.access.project_registry_file import MODE_DIRECT, RegistryEntry  # noqa: E402

HOST = "http://127.0.0.1:1"


def _store(root: Path, name: str) -> Path:
    directory = root / name / ".ln_context"
    directory.mkdir(parents=True)
    (directory / STORE_FILE_NAME).write_bytes(b"")
    return directory


def test_the_direct_lines_of_the_registry_are_walked_once_each(tmp_path: Path) -> None:
    one, two = _store(tmp_path, "one"), _store(tmp_path, "two")
    registry = tmp_path / "registry"
    registry.mkdir()
    now = time.time()
    ProjectRegistry(registry).replace_entries([
        RegistryEntry("a" * 32, MODE_DIRECT, "one", now, str(one.parent), store_directory=str(one)),
        RegistryEntry("b" * 32, MODE_DIRECT, "two", now, str(two.parent), store_directory=str(two)),
    ])
    stores = held_stores(registry, HOST)
    assert [(store.directory, store.embed_host) for store in stores] == [(one.resolve(), HOST), (two.resolve(), HOST)]


def _rows() -> Dict[int, Tuple[str, str]]:
    return {1: ("짧은 요지", "짧은 본문"), 2: ("요" * 120, "나" * BODY_MAX_CHARS_DEFAULT)}


# More changing nodes than two batches hold: 2 * MIGRATION_BATCH_NODES + 3 of them, numbered from 10.
_MANY = 2 * MIGRATION_BATCH_NODES + 3


def _many_rows() -> Dict[int, Tuple[str, str]]:
    return {10 + index: ("요" * 120, f"{index:04d}" + "나" * (BODY_MAX_CHARS_DEFAULT - 4)) for index in range(_MANY)}


def _opener(fail: Exception | None = None, rows=_rows):
    """A seam that answers a real disk index under the store, built in form 1 first, with a fake embedder."""
    embedder = WindowedFakeEmbedder()
    _rows = rows

    @contextmanager
    def open_store(store: HeldStore) -> Iterator[OpenedForMigration]:
        if fail is not None:
            raise fail
        cache = str(store.directory / "embed_cache.sqlite3")
        built: List[ItemCorpusIndexer] = []

        def indexer_of_form(form: int) -> ItemCorpusIndexer:
            indexer = ItemCorpusIndexer.beside(embedder, cache, FAKE_GENERATION, fake_routing_policy(),
                                               form_source=lambda: form)
            built.append(indexer)
            return indexer

        server = ItemCorpusIndexer.beside(embedder, cache, FAKE_GENERATION, fake_routing_policy())
        if server.covered() == 0:
            server.reconcile(_rows())
        try:
            yield OpenedForMigration(Path(server.index_directory()), indexer_of_form, _rows)
        finally:
            for indexer in [server, *built]:
                indexer.close()

    return open_store


def test_a_store_in_form_1_gets_a_wrote_line_with_the_counts_and_then_a_same_line(tmp_path: Path) -> None:
    store = HeldStore(_store(tmp_path, "one"), HOST, "registry one")
    opener = _opener()
    (moved,) = index_form_outcomes([store], opener)
    assert moved.state == STATE_WROTE and moved.where == f"{WHERE} {store.directory}"
    assert "form 1 → 2: 1 of 2 nodes re-indexed, 0 legacy nodes kept" in moved.why
    (again,) = index_form_outcomes([store], opener)
    assert again.state == STATE_SAME and "form 2" in again.why


def test_a_place_without_a_store_file_is_skipped_and_said(tmp_path: Path) -> None:
    empty = tmp_path / "empty" / ".ln_context"
    empty.mkdir(parents=True)
    (outcome,) = index_form_outcomes([HeldStore(empty, HOST, "registry empty")], _opener())
    assert outcome.state == STATE_SKIPPED and "no store file" in outcome.why


def test_an_embedding_server_that_does_not_answer_is_failed_with_cause_and_action(tmp_path: Path) -> None:
    store = HeldStore(_store(tmp_path, "one"), HOST, "registry one")
    (outcome,) = index_form_outcomes([store], _opener(EmbeddingError("could not reach the embedding server")))
    assert outcome.state == STATE_FAILED and outcome.failed
    assert "could not reach" in outcome.cause and "embed_host address of search_settings.json" in outcome.action
    assert "LN_CONTEXT_EMBED_HOST" not in outcome.action


def test_a_failed_embedding_line_names_where_the_address_came_from(tmp_path: Path) -> None:
    """설계의 끝 조건 넷째 — [failed] 줄이 주소의 출처(이제 search_settings.json)를 말한다."""
    store = HeldStore(_store(tmp_path, "one"), HOST, "registry one",
                      embed_host_source="embed_host of /home/x/search_settings.json")
    (outcome,) = index_form_outcomes([store], _opener(EmbeddingError("the model is absent")))
    assert outcome.state == STATE_FAILED
    assert outcome.cause.endswith("(address from embed_host of /home/x/search_settings.json)"), outcome.cause


def test_a_store_that_raises_is_its_own_failed_line_and_the_next_store_runs(tmp_path: Path) -> None:
    broken = HeldStore(_store(tmp_path, "broken"), HOST, "registry broken")
    fine = HeldStore(_store(tmp_path, "fine"), HOST, "registry fine")
    good = _opener()
    bad = _opener(RuntimeError("the stage broke this store"))

    def open_store(store: HeldStore):
        return bad(store) if store is broken else good(store)

    first, second = index_form_outcomes([broken, fine], open_store)
    assert first.failed and "the stage broke this store" in first.why + first.cause
    assert second.state == STATE_WROTE


def test_a_direct_store_larger_than_a_batch_goes_in_batches_and_the_line_sums_them(tmp_path: Path) -> None:
    """The time a call takes is bounded by the batch, not the store; each batch is a progress line on
    the terminal while the step runs."""
    store = HeldStore(_store(tmp_path, "big"), HOST, "registry big")
    terminal = io.StringIO()

    with ProgressStream(terminal, no_run_log()).active():
        (moved,) = index_form_outcomes([store], _opener(rows=_many_rows))

    assert moved.state == STATE_WROTE
    assert f"form 1 → 2: {_MANY} of {_MANY} nodes re-indexed" in moved.why
    progress_lines = [line for line in terminal.getvalue().splitlines() if "differing nodes remain" in line]
    assert len(progress_lines) == 2 and all(line.startswith(f"{WHERE} {store.directory}:") for line in progress_lines)
    assert f"{MIGRATION_BATCH_NODES} nodes re-indexed through node {10 + MIGRATION_BATCH_NODES - 1}" in progress_lines[0]


def test_a_batch_whose_cursor_does_not_grow_ends_the_loop_with_the_cursor_named() -> None:
    """The defence: a batch answers the same cursor with nodes left — the loop would never end, so it stops at once."""
    calls: List[int] = []

    def stuck(after_no: int) -> IndexFormMigration:
        calls.append(after_no)
        return IndexFormMigration(directory="index", form_before=1, form_after=1, reindexed=0, caught_up=0, legacy_kept=0, searchable=9,
                                  remaining=5, next_after_no=after_no)

    with pytest.raises(MigrationStalled, match="cursor 0 with 5 differing nodes left"):
        migrate_in_batches("one", stuck)
    assert calls == [0]
