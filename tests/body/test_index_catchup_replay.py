"""IndexCatchup after the design — no per-entry poll; a recovered index replays the current nodes once.

The store has one owner process (store.lock), so no other process lays revisions this index must poll for.
What stays is the replay after the index recovered: a changed recovery generation, or a replay still pending, re-reads the
touched nodes from the start once, absorbs their current text and marks the recovery finished. A replay that fails is a
notice, and the next entry tries it again. The corpus here is a double that answers the recovery state the test sets.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from read_stage import ReadStage
from write_stage import CONCEPT

from lncontext.interface_text import NOTICE_INDEX_CATCHUP_FAILED
from lncontextservice.surface.index_catchup import IndexCatchup


class _Corpus:
    """The indexer's three answers the catch-up reads, set by the test."""

    def __init__(self) -> None:
        self.recovery = 0
        self.pending = False
        self.absorbed: List[Dict[int, Tuple[str, str]]] = []
        self.finished: List[int] = []
        self.fail_absorb = False

    def recovery_state(self) -> Tuple[int, bool]:
        return self.recovery, self.pending

    def absorb(self, rows: Dict[int, Tuple[str, str]]) -> int:
        if self.fail_absorb:
            raise RuntimeError("the index refused the replay")
        self.absorbed.append(dict(rows))
        return len(rows)

    def finish_recovery(self, expected: int) -> bool:
        self.finished.append(expected)
        self.pending = False
        return True


def _stage() -> Tuple[ReadStage, _Corpus, IndexCatchup, List[int]]:
    stage = ReadStage(floor=-1.0)
    first = stage.plant("첫 컨셉", CONCEPT, body="첫 본문")
    second = stage.plant("둘째 컨셉", CONCEPT, body="둘째 본문")
    corpus = _Corpus()
    catchup = IndexCatchup(stage.write.ctx, corpus)  # type: ignore[arg-type]
    catchup.initialize()
    return stage, corpus, catchup, [first, second]


def test_an_entry_without_a_recovery_reads_and_absorbs_nothing() -> None:
    stage, corpus, catchup, _ = _stage()
    try:
        stage.plant("나중 컨셉", CONCEPT, body="나중 본문")  # a write after start is not polled for
        assert catchup.catch_up() == ()
        assert corpus.absorbed == [] and corpus.finished == []
    finally:
        stage.close()


def test_a_recovered_index_replays_every_current_node_once() -> None:
    stage, corpus, catchup, numbers = _stage()
    try:
        corpus.recovery = 1
        assert catchup.catch_up() == ()
        assert len(corpus.absorbed) == 1 and set(numbers) <= set(corpus.absorbed[0])
        assert corpus.finished == [1]
        assert catchup.cursor() == stage.write.ctx.items().latest_birth()
        assert catchup.catch_up() == ()  # the same recovery is not replayed again
        assert len(corpus.absorbed) == 1
    finally:
        stage.close()


def test_a_replay_left_pending_at_start_runs_on_the_first_entry() -> None:
    stage = ReadStage(floor=-1.0)
    try:
        number = stage.plant("기동 때 남은 재생", CONCEPT, body="본문")
        corpus = _Corpus()
        corpus.pending = True
        catchup = IndexCatchup(stage.write.ctx, corpus)  # type: ignore[arg-type]
        catchup.initialize()
        assert catchup.catch_up() == ()
        assert number in corpus.absorbed[0] and corpus.finished == [0]
    finally:
        stage.close()


def test_a_failed_replay_is_a_notice_and_the_next_entry_tries_again() -> None:
    stage, corpus, catchup, numbers = _stage()
    try:
        corpus.recovery = 2
        corpus.fail_absorb = True
        notices = catchup.catch_up()
        assert [one.kind for one in notices] == [NOTICE_INDEX_CATCHUP_FAILED]
        assert notices[0].values["index_catchup_error"]["message"] == "the index refused the replay"
        assert corpus.finished == []
        corpus.fail_absorb = False
        assert catchup.catch_up() == ()
        assert set(numbers) <= set(corpus.absorbed[0]) and corpus.finished == [2]
    finally:
        stage.close()


def test_named_written_nodes_are_absorbed_with_their_current_text() -> None:
    """The recovery apply's bulk write names the nodes it laid; they are absorbed without any recovery or poll."""
    stage, corpus, catchup, numbers = _stage()
    try:
        assert catchup.absorb_written([numbers[1], numbers[0], numbers[1], 999_999]) == ()
        assert sorted(corpus.absorbed[0]) == sorted(numbers), "the absent number is left out, duplicates fold"
        assert corpus.absorbed[0][numbers[0]][1] == "첫 본문"
        assert corpus.finished == []
    finally:
        stage.close()


def test_a_failed_absorb_of_written_nodes_is_a_notice() -> None:
    stage, corpus, catchup, numbers = _stage()
    try:
        corpus.fail_absorb = True
        notices = catchup.absorb_written(numbers)
        assert [one.kind for one in notices] == [NOTICE_INDEX_CATCHUP_FAILED]
        assert notices[0].values["index_catchup_error"]["stage"] == "absorb"
    finally:
        stage.close()
