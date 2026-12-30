"""A running surface replays canonical nodes after index corruption."""
import sqlite3

import pytest

from surface_stage import CONCEPT, SurfaceStage

from lncontext.store.store_ownership import StoreAlreadyOwnedError
from lnsealedrecord.index_ledger import IndexLedger


def fail_next_search(monkeypatch):
    original = IndexLedger.live_rows
    injected = []

    def once(self, buckets=None):
        if not injected:
            injected.append(True)
            failure = sqlite3.DatabaseError("synthetic index corruption")
            failure.sqlite_errorcode = sqlite3.SQLITE_CORRUPT
            raise failure
        return original(self, buckets)

    monkeypatch.setattr(IndexLedger, "live_rows", once)


def test_query_corruption_is_reported_and_next_entry_replays_all(stage, monkeypatch):
    numbers = {stage.number_of(f"기록 복구 알바트로스 {i}", CONCEPT) for i in range(3)}
    stage.read.retrieve_nodes({"query_text": "알바트로스"})
    before = stage.assembly.indexed()
    fail_next_search(monkeypatch)

    damaged = stage.read.retrieve_nodes({"query_text": "알바트로스"})

    assert damaged["ok"], damaged
    assert damaged["result"]["index_reach_no"] == 0
    assert "canonical replay" in str(damaged)
    assert stage.assembly._indexer.recovery_state()[1]
    recovered = stage.read.retrieve_nodes({"query_text": "알바트로스"})
    assert recovered["ok"], recovered
    assert stage.assembly.indexed() == before
    assert not stage.assembly._indexer.recovery_state()[1]
    assert all(stage.assembly._indexer.covers(n) for n in numbers)
    assert recovered["result"]["index_reach_no"] >= max(numbers)


def test_failed_replay_keeps_pending_and_retries_on_next_entry(stage, monkeypatch):
    number = stage.number_of("알바트로스", CONCEPT)
    stage.read.retrieve_nodes({"query_text": "알바트로스"})
    fail_next_search(monkeypatch)
    stage.read.retrieve_nodes({"query_text": "알바트로스"})
    corpus = stage.assembly._indexer
    original = corpus.absorb

    def unavailable(_):
        raise RuntimeError("synthetic embedding outage")

    monkeypatch.setattr(corpus, "absorb", unavailable)
    failed = stage.read.get_subtree({})
    assert failed["ok"], failed  # Number/tree reading remains available.
    assert "synthetic embedding outage" in str(failed)
    assert corpus.recovery_state()[1]
    assert corpus.covered_through() == 0
    monkeypatch.setattr(corpus, "absorb", original)
    stage.read.get_subtree({})
    assert not corpus.recovery_state()[1]
    assert corpus.covers(number)


def test_no_sibling_assembly_stands_so_the_one_replay_is_the_store_s(tmp_path, monkeypatch):
    # A running sibling assembly of the same store used to observe this replay; one assembly owns a store in a process
    # now, so the sibling is refused and the replay of this assembly is the only one.
    database = str(tmp_path / "store.sqlite3")
    first = SurfaceStage(database)
    try:
        with pytest.raises(StoreAlreadyOwnedError) as refused:
            SurfaceStage(database)
        assert refused.value.within_process is True
        number = first.number_of("알바트로스", CONCEPT)
        fail_next_search(monkeypatch)
        first.read.retrieve_nodes({"query_text": "알바트로스"})
        first.read.get_subtree({})  # This assembly finishes the replay.
        assert not first.assembly._indexer.recovery_state()[1]
        answer = first.read.retrieve_nodes({"query_text": "알바트로스"})
        assert answer["ok"], answer
        assert number in answer["result"]["node_nos"]
        assert first.read._catchup._recovery == first.assembly._indexer.recovery_state()[0]
    finally:
        first.close()


def test_a_second_reset_mid_replay_does_not_mark_an_incomplete_index_complete(stage, monkeypatch):
    numbers = {stage.number_of(f"알바트로스 {i}", CONCEPT) for i in range(3)}
    stage.read.retrieve_nodes({"query_text": "알바트로스"})
    fail_next_search(monkeypatch)
    stage.read.retrieve_nodes({"query_text": "알바트로스"})
    original = IndexLedger.admit
    reset_at = max(numbers)
    injected = []

    def reset_once(self, connection, item_no, *args):
        if item_no == reset_at and not injected:
            injected.append(True)
            failure = sqlite3.DatabaseError("synthetic second corruption")
            failure.sqlite_errorcode = sqlite3.SQLITE_CORRUPT
            raise failure
        return original(self, connection, item_no, *args)

    monkeypatch.setattr(IndexLedger, "admit", reset_once)
    replay = stage.read.get_subtree({})
    assert replay["ok"], replay
    assert "reset during catch-up" in str(replay)
    assert stage.assembly._indexer.recovery_state()[1]
    assert stage.assembly._indexer.covered_through() == 0
    stage.read.get_subtree({})
    assert not stage.assembly._indexer.recovery_state()[1]
    assert all(stage.assembly._indexer.covers(n) for n in numbers)


def test_empty_replay_acknowledgement_failure_keeps_reading_available(stage, monkeypatch):
    stage.number_of("알바트로스", CONCEPT)
    fail_next_search(monkeypatch)
    stage.read.retrieve_nodes({"query_text": "알바트로스"})
    corpus = stage.assembly._indexer
    catchup = stage.read._catchup
    with monkeypatch.context() as patch:
        patch.setattr(catchup._items, "items_touched_after", lambda _: ([], 0))

        def unavailable(_):
            raise sqlite3.OperationalError("synthetic acknowledgement failure")

        patch.setattr(corpus, "finish_recovery", unavailable)
        failed = stage.read.get_subtree({})
        assert failed["ok"], failed
        assert "synthetic acknowledgement failure" in str(failed)
        assert corpus.recovery_state()[1]
    stage.read.get_subtree({})
    assert not corpus.recovery_state()[1]
