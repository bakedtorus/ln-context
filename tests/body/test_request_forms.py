"""Receipt boundaries exercised through real mutation forms."""

import sqlite3
import time
from pathlib import Path
from contextlib import closing

import pytest
from write_stage import WriteStage

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    GENERATION_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)
from lncontext.body import (
    cancel_op,
    concept_move_op,
    followup_mark_op,
    register_op,
    relocate_op,
    reserve_op,
    supersede_op,
)
from lncontext.body.cancel_reason import CancelReason
from lncontext.body.register_request import RegisterRequest
from lncontext.body.request_form import (
    FormRequest,
    RequestBinding,
    RequestForm,
    RequestReplayed,
)
from lncontext.body.request_outcome import (
    RequestEvidenceError,
    RequestIdentity,
    RequestOutcomeStore,
)
from lncontext.body.write_rejection import WriteRejection
from lncontext.store.durable_op import DurableOp

KINDS = ("reserve", "cancel", "register", "relocate", "concept_move", "supersede", "followup_mark")


def request(stage: WriteStage, method: str, key: str = "key") -> FormRequest:
    current = stage.ctx.store_identity()
    binding = RequestBinding(current.store_id, current.incarnation, "caller")
    return FormRequest(RequestIdentity(current.store_id, current.incarnation,
                                       "caller", key, method, "digest"), binding,
                       time.time())


def receipt(connection: sqlite3.Connection, req: FormRequest):
    return RequestOutcomeStore(connection, store_id=req.binding.store_id,
                               incarnation=req.binding.incarnation,
                               authorized_scope="caller").inspect(req.identity)


def snapshot(connection: sqlite3.Connection) -> tuple:
    return tuple(tuple(connection.execute(f"SELECT * FROM {table} ORDER BY 1"))
                 for table in ("item_revision", "reservation_event", "derivation",
                               "derivation_migration", "citation", "parallel",
                               "citation_role_event", "tree_state"))


def make(stage: WriteStage, kind: str, invalid: bool = False
         ) -> tuple[DurableOp[object], FormRequest]:
    bad = 999999
    if kind == "reserve":
        req = request(stage, reserve_op.SURFACE)
        return reserve_op.ReserveOp("new", "body", GENERATION_ID, bad if invalid else 0,
                                    stage.confrontation, stage.tick(), 60,
                                    receipt=req), req
    if kind in ("cancel", "register"):
        draft = stage.reserve("draft", GENERATION_ID, 0)
        if kind == "cancel":
            req = request(stage, cancel_op.SURFACE)
            return cancel_op.CancelOp(bad if invalid else draft.reservation_no,
                                      CancelReason("discard"), stage.tick(), receipt=req), req
        req = request(stage, register_op.DEFAULT_SURFACE)
        return register_op.RegisterOp(
            RegisterRequest(draft.reservation_no, bad if invalid else 0, as_reserved=True),
            stage.corpus, stage.confrontation, stage.tick(), receipt=req,
        ), req
    concept = stage.plant(CONCEPT_ID, CONCEPT_ID)
    if kind == "concept_move":
        generation = stage.plant("new generation", GENERATION_ID, 0)
        req = request(stage, concept_move_op.SURFACE)
        return concept_move_op.ConceptMoveOp(
            concept, stage.body_of(concept), bad if invalid else generation,
            "move", stage.tick(), receipt=req,
        ), req
    if kind == "relocate":
        node = stage.plant("design", STRUCTURE_ID, concept)
        destination = stage.plant("other", CONCEPT_ID)
        req = request(stage, relocate_op.DEFAULT_SURFACE)
        return relocate_op.RelocateOp(
            node, stage.body_of(node), bad if invalid else destination,
            stage.tick(), reason="move", receipt=req,
        ), req
    if kind == "supersede":
        knot = stage.knot_under(stage.plant("reason", CONCEPT_ID))
        successor = stage.plant("successor", CONCEPT_ID)
        req = request(stage, supersede_op.SURFACE)
        return supersede_op.SupersedeWithExistingOp(
            concept, successor, stage.body_of(concept), stage.body_of(successor),
            bad if invalid else knot, stage.corpus, stage.tick(), receipt=req,
        ), req
    reflection = stage.plant(REFLECTION_ID, REFLECTION_ID, stage.ladder(concept)[-1])
    draft = stage.reserve("followup", STRUCTURE_ID, concept)
    followup = stage.register(RegisterRequest(
        draft.reservation_no, concept, "followup", "followup body", STRUCTURE_ID,
        citations=(reflection,),
    )).item_no
    req = request(stage, followup_mark_op.SURFACE)
    return followup_mark_op.MarkCitationAsReflectionFollowupOp(
        reflection, followup, "wrong" if invalid else stage.body_of(reflection),
        stage.body_of(followup), stage.tick(), receipt=req,
    ), req


@pytest.mark.parametrize("kind", KINDS)
def test_success_and_replay_never_repeat_form_effects(tmp_path: Path, kind: str) -> None:
    database = tmp_path / "store.db"
    stage = WriteStage(str(database))
    reader = sqlite3.connect(database)
    try:
        op, req = make(stage, kind)
        stage.ctx.begin_immediate()
        op.apply(stage.ctx)
        outcome = receipt(reader, req)
        assert outcome is not None and outcome.kind == "committed"
        assert outcome.effect_refs and outcome.result_refs
        before = snapshot(reader)
        calls = len(stage.corpus.calls)
        stage.ctx.begin_immediate()
        with pytest.raises(RequestReplayed) as replay:
            op.apply(stage.ctx)
        assert replay.value.outcome == outcome
        assert snapshot(reader) == before
        assert len(stage.corpus.calls) == calls
        assert not stage.ctx.in_transaction()
    finally:
        reader.close()
        stage.ctx.close()


@pytest.mark.parametrize("kind", KINDS)
def test_refusal_is_durable_and_has_no_domain_effects(tmp_path: Path, kind: str) -> None:
    database = tmp_path / "store.db"
    stage = WriteStage(str(database))
    reader = sqlite3.connect(database)
    try:
        op, req = make(stage, kind, invalid=True)
        before = snapshot(reader)
        stage.ctx.begin_immediate()
        with pytest.raises(WriteRejection) as rejection:
            op.apply(stage.ctx)
        outcome = receipt(reader, req)
        assert outcome is not None and outcome.kind == "refused"
        assert outcome.refusal == rejection.value.codes()
        assert not outcome.effect_refs
        assert snapshot(reader) == before
        stage.ctx.begin_immediate()
        with pytest.raises(RequestReplayed) as replay:
            op.apply(stage.ctx)
        assert replay.value.outcome == outcome
        assert snapshot(reader) == before
    finally:
        reader.close()
        stage.ctx.close()


@pytest.mark.parametrize("kind", KINDS)
def test_receipt_failure_rolls_back_real_form(tmp_path: Path, kind: str) -> None:
    database = tmp_path / "store.db"
    stage = WriteStage(str(database))
    reader = sqlite3.connect(database)
    try:
        op, req = make(stage, kind)
        reader.execute("CREATE TRIGGER fail_receipt BEFORE INSERT ON request_outcome "
                       "BEGIN SELECT RAISE(ABORT, 'receipt failure'); END")
        reader.commit()
        before = snapshot(reader)
        stage.ctx.begin_immediate()
        with pytest.raises(sqlite3.IntegrityError, match="receipt failure"):
            op.apply(stage.ctx)
        assert receipt(reader, req) is None
        assert snapshot(reader) == before
        assert not stage.ctx.in_transaction()
    finally:
        reader.close()
        stage.ctx.close()


def test_reconfrontation_is_retained_once_with_refusal(tmp_path: Path) -> None:
    database = tmp_path / "store.db"
    stage = WriteStage(str(database))
    reader = sqlite3.connect(database)
    try:
        draft = stage.reserve("draft", GENERATION_ID, 0, body="old")
        req = request(stage, register_op.DEFAULT_SURFACE)
        op = register_op.RegisterOp(
            RegisterRequest(draft.reservation_no, 0, "new", "new body", GENERATION_ID, drift=0.9),
            stage.corpus, stage.confrontation, stage.tick(), receipt=req,
        )
        stage.ctx.begin_immediate()
        with pytest.raises(WriteRejection):
            op.apply(stage.ctx)
        outcome = receipt(reader, req)
        assert outcome is not None and outcome.kind == "refused"
        assert len(outcome.effect_refs) == 1
        assert outcome.effect_refs[0].table_kind == "reservation_event"
        assert stage.ctx.reservations().state(draft.reservation_no) == "open"
        before = snapshot(reader)
        stage.ctx.begin_immediate()
        with pytest.raises(RequestReplayed):
            op.apply(stage.ctx)
        assert snapshot(reader) == before
        # The user accepting the new baseline is a new attempt, not a replay.
        next_req = request(stage, register_op.DEFAULT_SURFACE, "next-attempt")
        stage.ctx.begin_immediate()
        register_op.RegisterOp(
            RegisterRequest(draft.reservation_no, 0, "new", "new body", GENERATION_ID, drift=0.0),
            stage.corpus, stage.confrontation, stage.tick(), receipt=next_req,
        ).apply(stage.ctx)
        assert receipt(reader, next_req).kind == "committed"
    finally:
        reader.close()
        stage.ctx.close()


def test_no_change_has_receipt_without_new_effects(tmp_path: Path) -> None:
    database = tmp_path / "store.db"
    stage = WriteStage(str(database))
    reader = sqlite3.connect(database)
    try:
        node = stage.plant("design", STRUCTURE_ID, stage.plant(CONCEPT_ID, CONCEPT_ID))
        parent = stage.ctx.projection().current_parent_of(node)
        assert parent is not None
        req = request(stage, relocate_op.DEFAULT_SURFACE)
        op = relocate_op.RelocateOp(node, stage.body_of(node), parent, stage.tick(),
                                   reason="unchanged", receipt=req)
        before = snapshot(reader)
        stage.ctx.begin_immediate()
        op.apply(stage.ctx)
        outcome = receipt(reader, req)
        assert outcome is not None and outcome.result_refs and not outcome.effect_refs
        assert snapshot(reader) == before
    finally:
        reader.close()
        stage.ctx.close()


def test_wrong_method_releases_lock_without_execution() -> None:
    stage = WriteStage()
    req = request(stage, "wrong")
    stage.ctx.begin_immediate()
    try:
        with pytest.raises(RequestEvidenceError, match="request_method_mismatch"):
            reserve_op.ReserveOp("new", "body", GENERATION_ID, 0,
                                 stage.confrontation, stage.tick(), 60,
                                 receipt=req).apply(stage.ctx)
        assert not stage.ctx.in_transaction()
    finally:
        stage.ctx.close()


def test_queued_request_rechecks_durable_generation(tmp_path: Path) -> None:
    from lncontext.body.store_identity import renew_incarnation

    database = tmp_path / "store.db"
    stage = WriteStage(str(database))
    req = request(stage, reserve_op.SURFACE)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        renew_incarnation(connection)
    try:
        stage.ctx.begin_immediate()
        with pytest.raises(RequestEvidenceError, match="request_store_mismatch"):
            reserve_op.ReserveOp("new", "body", GENERATION_ID, 0,
                                 stage.confrontation, stage.tick(), 60,
                                 receipt=req).apply(stage.ctx)
        assert not stage.ctx.in_transaction()
        with closing(sqlite3.connect(database)) as reader, reader:
            assert reader.execute("SELECT count(*) FROM request_outcome").fetchone()[0] == 0
            assert reader.execute("SELECT count(*) FROM reservation_event").fetchone()[0] == 0
    finally:
        stage.ctx.close()


@pytest.mark.parametrize("kind", KINDS)
def test_response_loss_after_commit_recovers_across_contexts(
        tmp_path: Path, kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    database = tmp_path / "store.db"
    stage = WriteStage(str(database))
    reader = sqlite3.connect(database)
    original_commit = RequestForm.commit

    def lost_response(self: RequestForm, *, node_nos: tuple[int, ...] = ()) -> None:
        original_commit(self, node_nos=node_nos)
        raise ConnectionError("response lost after commit")

    try:
        op, req = make(stage, kind)
        with monkeypatch.context() as patch:
            patch.setattr(RequestForm, "commit", lost_response)
            stage.ctx.begin_immediate()
            with pytest.raises(ConnectionError, match="response lost"):
                op.apply(stage.ctx)
        outcome = receipt(reader, req)
        assert outcome is not None and outcome.kind == "committed"
        before = snapshot(reader)
        stage.ctx.close()
        stage = WriteStage(str(database))
        stage.ctx.begin_immediate()
        with pytest.raises(RequestReplayed) as replay:
            op.apply(stage.ctx)
        assert replay.value.outcome == outcome
        assert snapshot(reader) == before
        assert not stage.ctx.in_transaction()
    finally:
        reader.close()
        stage.ctx.close()


def test_a_request_sent_twice_executes_one_reservation(tmp_path: Path) -> None:
    """one owner writes the store, so the two sends of one request meet in order: the first executes,
    the second replays its receipt (the race of two writer connections the old test made is refused by the lock)."""
    database = tmp_path / "store.db"
    initial = WriteStage(str(database))
    req = request(initial, reserve_op.SURFACE)
    initial.ctx.close()

    def write() -> str:
        stage = WriteStage(str(database))
        try:
            op = reserve_op.ReserveOp("new", "body", GENERATION_ID, 0,
                                     stage.confrontation, stage.tick(), 60, receipt=req)
            stage.ctx.begin_immediate()
            try:
                op.apply(stage.ctx)
                return "executed"
            except RequestReplayed:
                return "replayed"
        finally:
            stage.ctx.close()

    assert [write(), write()] == ["executed", "replayed"]
    with closing(sqlite3.connect(database)) as reader, reader:
        assert reader.execute("SELECT count(*) FROM reservation_event WHERE kind='opened'").fetchone()[0] == 1
        assert receipt(reader, req) is not None


def test_reconfrontation_cannot_commit_other_domain_changes(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = tmp_path / "store.db"
    stage = WriteStage(str(database))
    reader = sqlite3.connect(database)
    try:
        left = stage.plant("left", GENERATION_ID, 0)
        right = stage.plant("right", GENERATION_ID, 0)
        draft = stage.reserve("draft", GENERATION_ID, 0, body="old")
        req = request(stage, register_op.DEFAULT_SURFACE)
        op = register_op.RegisterOp(
            RegisterRequest(draft.reservation_no, 0, "new", "new body", GENERATION_ID, drift=0.9),
            stage.corpus, stage.confrontation, stage.tick(), receipt=req,
        )
        original = op._reconfront

        def faulty_reconfront(ctx, refusals):
            result = original(ctx, refusals)
            ctx.edges().add_parallel(from_no=right, to_no=left, attr="complements",
                                     ground_knot=None, at=stage.tick())
            return result

        monkeypatch.setattr(op, "_reconfront", faulty_reconfront)
        before = snapshot(reader)
        stage.ctx.begin_immediate()
        with pytest.raises(RequestEvidenceError, match="request_refusal_has_domain_effects"):
            op.apply(stage.ctx)
        assert receipt(reader, req) is None
        assert snapshot(reader) == before
        assert not stage.ctx.in_transaction()
    finally:
        reader.close()
        stage.ctx.close()
