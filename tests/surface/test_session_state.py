"""세션 운용 파일 — 결속·epoch·소비의 계약.

여기서 세우는 것은 파일 하나와 그것을 읽는 장부다. 훅도 서버도 없이 계약의 알맹이만
본다 — 두 실행 모드가 이 부품을 재사용하므로 여기가 계약의 자리다.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import List

import pytest

from lncontext.interface_text import (
    NOTICE_CONTEXT_EPOCH_CLEARED,
    NOTICE_BODIES_SENT_IN_FULL,
    NOTICE_SESSION_UNBOUND,
)
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.delivered_bodies import (
    SUSPENDED_BINDING_LOST,
    SUSPENDED_LEGACY_MARK_ONLY,
    SUSPENDED_NOT_BOUND,
    SUSPENDED_NO_SESSION,
    SUSPENDED_STATE_UNREADABLE,
    DeliveredBodies,
    SourceReading,
)
from lncontextservice.surface.session_epochs import SessionEpochSource, token_triple
from lncontextservice.surface import session_state
from lncontextservice.surface.session_state import (
    BIND_BOUND,
    BIND_CONFLICT,
    BIND_HANDOFF,
    BIND_IDEMPOTENT,
    BIND_UNIDENTIFIED,
    MAX_CONTEXTS,
    STALE_TTL_SECONDS,
    SessionKey,
    SessionStateFile,
    SessionStateUnreadable,
)

A = SessionKey("claude", "session-a")
B = SessionKey("claude", "session-b")


def _settled(state: SessionStateFile, context_id: str) -> None:
    """결속 자체의 토큰을 소비해 둔다 — 서버가 결속 뒤 첫 표면 진입에서 하는 일."""
    reading = state.reading_for(context_id)
    if reading.token is not None:
        assert state.consume(context_id, reading.token)


def _state(tmp_path: Path, clock: List[float] | None = None) -> SessionStateFile:
    (tmp_path / ".ln_context").mkdir(exist_ok=True)
    database = str(tmp_path / ".ln_context" / "store.sqlite3")
    if clock is None:
        state = SessionStateFile.beside(database)
    else:
        state = SessionStateFile(
            Path(database).parent / "session_state.json", clock=lambda: clock[0]
        )
    assert state is not None
    return state


# ------------------------------------------------------------------ 키


def test_the_session_key_needs_both_halves() -> None:
    """빈 ID 를 공용 세션에 모으지 않는다 — 이름공간만·ID 만으로는 키가 아니다."""
    assert SessionKey("claude", "s").is_known()
    assert not SessionKey("", "s").is_known()
    assert not SessionKey("claude", "").is_known()
    assert SessionKey("claude", "s").text() == "claude:s"
    assert SessionKey("", "s").text() == "s"


def test_the_same_id_under_another_host_is_another_session(tmp_path: Path) -> None:
    """호스트 간 동일 ID 충돌 방지 — 키의 반쪽이 이름공간이다."""
    state = _state(tmp_path)
    state.bind(SessionKey("claude", "same"), "ctx-claude")
    state.bind(SessionKey("codex", "same"), "ctx-codex")
    _settled(state, "ctx-claude")
    _settled(state, "ctx-codex")
    state.announce_epoch(SessionKey("codex", "same"), "compact")

    assert state.reading_for("ctx-codex").token is not None
    assert state.reading_for("ctx-claude").token is None


# ------------------------------------------------------------------ 결속


def test_binding_is_idempotent_and_a_second_session_is_a_conflict(tmp_path: Path) -> None:
    state = _state(tmp_path)

    assert state.bind(A, "ctx-1").kind == BIND_BOUND
    assert state.bind(A, "ctx-1").kind == BIND_IDEMPOTENT
    refused = state.bind(B, "ctx-1")
    assert refused.kind == BIND_CONFLICT and refused.bound_session == A.text()
    assert state.bound_session_of("ctx-1") == A.text()


def test_an_explicit_handoff_moves_the_context_and_clears_its_ledger(tmp_path: Path) -> None:
    """어댑터가 이전 키를 명시한 전환만 인계다 — 옛 세션의 «이미 줬다»는 넘어가지 않는다.

    새 세션의 번호가 0 이어도, 옛 세션에서 소비한 번호와 같아도 결속 세대가 토큰을
    가르므로 인계 뒤 첫 대면은 장부를 비운다.
    """
    state = _state(tmp_path)
    state.bind(A, "ctx-1")
    ledger = DeliveredBodies(SessionEpochSource(state, "ctx-1"))
    ledger.refreshed()
    state.announce_epoch(A, "compact")  # A 의 (·, 1) 을 소비해 둔다
    ledger.refreshed()
    ledger.record(7, 1)
    assert state.reading_for("ctx-1").token is None

    moved = state.bind(B, "ctx-1", previous=A)
    assert moved.kind == BIND_HANDOFF
    assert state.bound_session_of("ctx-1") == B.text()
    assert len(ledger.refreshed()) == 1 and ledger.size() == 0
    assert ledger.remembers(7, 1) is False
    # B 의 번호가 A 에서 소비한 번호와 같아져도(1) 다시 비운다 — 결속 세대가 다르다.
    ledger.record(7, 1)
    state.announce_epoch(B, "compression")
    assert len(ledger.refreshed()) == 1 and ledger.size() == 0
    # 인계 전 결속 세대의 토큰으로 늦게 소비하려 하면 거절된다.
    assert state.consume("ctx-1", (state.generation(), moved.binding_seq - 1, 1)) is False
    # 늦은 훅이 옛 키로 되돌리려 하면 충돌이다 — 결속 세대가 역행을 막는다.
    assert state.bind(A, "ctx-1").kind == BIND_CONFLICT
    assert state.bind(B, "ctx-1").binding_seq == moved.binding_seq


def test_an_unknown_key_or_empty_context_binds_nothing(tmp_path: Path) -> None:
    state = _state(tmp_path)
    assert state.bind(SessionKey("claude", ""), "ctx-1").kind == BIND_UNIDENTIFIED
    assert state.bind(A, "").kind == BIND_UNIDENTIFIED
    assert not state.path.exists()


def test_release_forgets_only_that_context(tmp_path: Path) -> None:
    """연결 종료는 해당 문맥만 정리한다."""
    state = _state(tmp_path)
    state.bind(A, "ctx-1")
    state.bind(A, "ctx-2")

    assert state.release("ctx-1") is True
    assert state.release("ctx-1") is False
    assert state.bound_session_of("ctx-1") == ""
    assert state.bound_session_of("ctx-2") == A.text()


# ------------------------------------------------------------------ epoch


def test_each_connection_of_one_session_consumes_the_same_epoch_separately(tmp_path: Path) -> None:
    """한 세션의 여러 연결 문맥은 같은 epoch 를 각각 소비한다."""
    state = _state(tmp_path)
    state.bind(A, "ctx-1")
    state.bind(A, "ctx-2")
    one = DeliveredBodies(SessionEpochSource(state, "ctx-1"))
    two = DeliveredBodies(SessionEpochSource(state, "ctx-2"))
    one.refreshed()
    two.refreshed()
    one.record(1, 1)
    two.record(1, 1)

    announced = state.announce_epoch(A, "compact")
    assert announced.seq == 1 and announced.bound_contexts == 2

    assert one.refreshed()[0].kind == NOTICE_CONTEXT_EPOCH_CLEARED
    assert one.refreshed() == ()  # 같은 epoch 를 두 번 소비하지 않는다
    assert two.size() == 1  # 아직 진입하지 않은 연결은 그대로다
    assert len(two.refreshed()) == 1 and two.size() == 0


def test_an_epoch_before_binding_is_kept_and_consumed_after_binding(tmp_path: Path) -> None:
    """결속보다 먼저 온 신호도 잃지 않는다."""
    state = _state(tmp_path)
    state.announce_epoch(A, "startup")
    ledger = DeliveredBodies(SessionEpochSource(state, "ctx-late"))
    # 결속 전 — 아무 세션의 신호도 아니고, 장부는 보류다.
    assert ledger.refreshed() == ()
    assert ledger.suspended_reason() == SUSPENDED_NOT_BOUND
    ledger.record(3, 1)
    assert ledger.remembers(3, 1) is False

    bound = state.bind(A, "ctx-late")
    assert bound.kind == BIND_BOUND and bound.pending_epoch == 1
    assert ledger.refreshed() == ()  # 보류가 풀리며 (결속, 1) 을 소비한다 — 비울 본문은 없었다
    assert state.reading_for("ctx-late").token is None
    ledger.record(3, 1)
    assert ledger.remembers(3, 1) is True


def test_duplicate_event_ids_fold_and_missing_ids_do_not_claim_dedupe(tmp_path: Path) -> None:
    state = _state(tmp_path)
    state.bind(A, "ctx-1")

    assert state.announce_epoch(A, "compact", event_id="e1").seq == 1
    again = state.announce_epoch(A, "compact", event_id="e1")
    assert again.seq == 1 and again.duplicate is True
    assert state.announce_epoch(A, "compact", event_id="e2").seq == 2
    # ID 가 없으면 접지 않는다 — 추가 초기화만 허용한다.
    assert state.announce_epoch(A, "compact").seq == 3
    assert state.announce_epoch(A, "compact").seq == 4


def test_epochs_compare_by_generation_and_number_not_by_wall_clock(tmp_path: Path) -> None:
    """시계 역행 — 시각이 뒤로 가도 번호는 앞으로만 간다."""
    clock = [10_000.0]
    state = _state(tmp_path, clock)
    state.bind(A, "ctx-1")
    ledger = DeliveredBodies(SessionEpochSource(state, "ctx-1"))
    ledger.refreshed()
    ledger.record(1, 1)
    state.announce_epoch(A, "compact")
    assert len(ledger.refreshed()) == 1

    clock[0] = 1_000.0  # 시계가 뒤로 간다
    ledger.record(1, 1)
    state.announce_epoch(A, "compact")
    assert len(ledger.refreshed()) == 1 and ledger.size() == 0
    assert state.reading_for("ctx-1").token is None


def test_concurrent_announcements_are_serialized_by_the_lock(tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    # What is asked is that no announcement is lost, not the hook's own half second: on a busy disk the four writers'
    # forty writes make the last one wait longer than that.
    monkeypatch.setattr(session_state, "LOCK_TIMEOUT_SECONDS", 30.0)
    state = _state(tmp_path)
    state.bind(A, "ctx-1")
    failures: List[BaseException] = []

    def announce() -> None:
        try:
            for _ in range(10):
                state.announce_epoch(A, "compact", timeout_seconds=30.0)
        except BaseException as failed:  # noqa: BLE001 — 시험이 모은다.
            failures.append(failed)

    workers = [threading.Thread(target=announce) for _ in range(4)]
    for one in workers:
        one.start()
    for one in workers:
        one.join()

    assert failures == []
    token = state.reading_for("ctx-1").token
    assert token is not None and token[2] == 40


# ------------------------------------------------------------------ 보류


def test_an_unreadable_state_file_suspends_elision_loudly(tmp_path: Path) -> None:
    """운용 파일 읽기 실패에서는 세션 간 열람 생략을 끈다."""
    state = _state(tmp_path)
    state.bind(A, "ctx-1")
    ledger = DeliveredBodies(SessionEpochSource(state, "ctx-1"))
    ledger.refreshed()
    ledger.record(1, 1)
    state.path.write_text("{not json", encoding="utf-8")

    with pytest.raises(SessionStateUnreadable):
        state.reading_for("ctx-1")
    notices = ledger.refreshed()
    assert notices[0].kind == NOTICE_BODIES_SENT_IN_FULL
    assert notices[0].value("reason_tag") == SUSPENDED_STATE_UNREADABLE
    assert ledger.remembers(1, 1) is False
    ledger.record(2, 1)
    assert ledger.remembers(2, 1) is False  # 보류 중에는 적지도 않는다
    assert ledger.refreshed() == ()  # 같은 사유는 한 번만 고지한다


def test_a_legacy_mark_after_start_suspends_elision_bound_or_not(tmp_path: Path) -> None:
    """옛 전역 표식을 세션 신호로 변환하지 않는다 — 혼합 판은 결속이 있어도 드러난다."""
    state = _state(tmp_path)
    mark = CompactionMark.beside(str(tmp_path / ".ln_context" / "store.sqlite3"))
    state.bind(A, "ctx-1")
    ledger = DeliveredBodies(SessionEpochSource(state, "ctx-1", mark, started_at=100.0))
    ledger.refreshed()
    ledger.record(1, 1)
    assert ledger.refreshed() == () and ledger.remembers(1, 1)

    mark.stamp(200.0, "precompact")  # 옛 판의 PreCompact 훅이 찍은 표식 — 결속은 새 판이다
    notices = ledger.refreshed()
    assert notices[0].kind == NOTICE_BODIES_SENT_IN_FULL
    assert notices[0].value("reason_tag") == SUSPENDED_LEGACY_MARK_ONLY
    assert ledger.remembers(1, 1) is False
    # 이 프로세스가 사는 동안 혼합 판은 그대로다 — 결속을 다시 알려도 풀리지 않는다.
    state.bind(A, "ctx-1")
    assert ledger.refreshed() == ()
    assert ledger.suspended_reason() == SUSPENDED_LEGACY_MARK_ONLY


def test_an_unbound_context_is_suspended_not_trusted(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """최초 미결속은 명시적 보류다 — 결속 전달이 실패한 연결이 생략을 계속하지 않는다."""
    state = _state(tmp_path)
    ledger = DeliveredBodies(SessionEpochSource(state, "ctx-1"))
    assert ledger.refreshed() == ()
    assert not caplog.records  # 정상 시작은 경고 로그도 내지 않는다
    ledger.record(7, 1)
    state.announce_epoch(A, "compact")  # 이 문맥의 것일지 모를 compact
    notices = ledger.refreshed()  # 다음 호출에도 미결속이면 고지한다
    assert [notice.kind for notice in notices] == [NOTICE_SESSION_UNBOUND]
    assert notices[0].value("reason_tag") == SUSPENDED_NOT_BOUND
    assert ledger.remembers(7, 1) is False and ledger.suspended_reason() == SUSPENDED_NOT_BOUND


def test_a_session_still_unbound_is_told_on_every_entry_until_it_binds(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """첫 진입 뒤의 not_bound 는 진입마다 session_unbound 하나이고 error 로그는 한 번이다.

    결속이 서면 고지가 멎고 접기가 다시 돈다 — 실패가 제어되어 끝난다는 증거가 같은 케이스의 뒤 단언이다.
    """
    state = _state(tmp_path)
    ledger = DeliveredBodies(SessionEpochSource(state, "ctx-1"))
    assert ledger.refreshed() == ()  # 첫 진입 — 훅이 결속하기 전의 정상 순간
    caplog.clear()
    told = [ledger.refreshed() for _ in range(3)]
    assert [[notice.kind for notice in notices] for notices in told] == [[NOTICE_SESSION_UNBOUND]] * 3
    assert all(notice.kind != NOTICE_BODIES_SENT_IN_FULL for notices in told for notice in notices)
    message = told[0][0].value("message_text")
    assert "Tell the user" in message and "python -m lninstaller project" in message
    errors = [record for record in caplog.records if record.levelname == "ERROR"]
    assert len(errors) == 1 and NOTICE_SESSION_UNBOUND in errors[0].getMessage()
    ledger.record(7, 1)
    assert ledger.remembers(7, 1) is False  # 보류 중에는 «이미 줬다»를 적지 않는다

    state.bind(A, "ctx-1")
    assert all(notice.kind != NOTICE_SESSION_UNBOUND for notice in ledger.refreshed())
    assert ledger.suspended_reason() == ""
    ledger.record(7, 1)
    assert ledger.remembers(7, 1) is True  # 결속 뒤에는 접기가 다시 돈다
    assert ledger.refreshed() == ()


@pytest.mark.parametrize("reason", [
    SUSPENDED_STATE_UNREADABLE, SUSPENDED_LEGACY_MARK_ONLY,
    SUSPENDED_BINDING_LOST, SUSPENDED_NO_SESSION,
])
def test_other_tracking_problems_are_reported_on_first_entry(reason: str) -> None:
    class UnavailableSource:
        def current(self) -> SourceReading:
            return SourceReading(suspended=reason)

        def consume(self, token: object) -> None:
            raise AssertionError("a suspended source has no epoch to consume")

    ledger = DeliveredBodies(UnavailableSource())
    notices = ledger.refreshed()
    assert notices[0].value("reason_tag") == reason
    assert notices[0].value("message_text")
    assert ledger.refreshed() == ()


def test_a_mark_stamped_before_start_is_not_a_signal(tmp_path: Path) -> None:
    state = _state(tmp_path)
    mark = CompactionMark.beside(str(tmp_path / ".ln_context" / "store.sqlite3"))
    mark.stamp(50.0, "old")
    state.bind(A, "ctx-1")
    ledger = DeliveredBodies(SessionEpochSource(state, "ctx-1", mark, started_at=100.0))
    ledger.refreshed()
    ledger.record(1, 1)
    assert ledger.refreshed() == () and ledger.remembers(1, 1)


def test_a_lost_binding_suspends_elision(tmp_path: Path) -> None:
    """만료 뒤 과거 대면을 조용히 인정하지 않는다."""
    state = _state(tmp_path)
    state.bind(A, "ctx-1")
    ledger = DeliveredBodies(SessionEpochSource(state, "ctx-1"))
    ledger.refreshed()
    ledger.record(1, 1)
    assert ledger.refreshed() == ()

    state.release("ctx-1")
    notices = ledger.refreshed()
    assert notices[0].value("reason_tag") == SUSPENDED_BINDING_LOST
    assert ledger.remembers(1, 1) is False


# ------------------------------------------------------------------ 만료


def test_stale_contexts_and_sessions_expire_under_one_policy(tmp_path: Path) -> None:
    clock = [0.0]
    state = _state(tmp_path, clock)
    state.bind(A, "ctx-old")
    clock[0] = STALE_TTL_SECONDS + 10.0
    state.bind(B, "ctx-new")

    assert state.bound_session_of("ctx-old") == ""
    assert state.bound_session_of("ctx-new") == B.text()
    document = json.loads(state.path.read_text(encoding="utf-8"))
    assert A.text() not in document["sessions"]


def test_the_context_cap_evicts_the_least_recently_seen(tmp_path: Path) -> None:
    clock = [0.0]
    state = _state(tmp_path, clock)
    for index in range(MAX_CONTEXTS + 1):
        clock[0] += 1.0
        state.bind(SessionKey("claude", f"s{index}"), f"ctx-{index}")

    assert state.bound_session_of("ctx-0") == ""
    assert state.bound_session_of(f"ctx-{MAX_CONTEXTS}") == f"claude:s{MAX_CONTEXTS}"


def test_a_memory_store_has_no_state_file() -> None:
    assert SessionStateFile.beside(":memory:") is None
    assert SessionStateFile.beside("") is None


def test_a_token_that_is_not_a_triple_stops_before_the_ledger_moves(tmp_path: Path) -> None:
    """원천의 consume 은 Hashable 을 받는다 — 셋짝으로 풀 수 없는 값은 소비 기록 전에 멈춘다."""
    state = _state(tmp_path)
    state.bind(A, "ctx-1")
    source = SessionEpochSource(state, "ctx-1")
    reading = state.reading_for("ctx-1")
    assert reading.token is not None
    assert token_triple(reading.token) == reading.token
    before = state.path.read_bytes()

    with pytest.raises(TypeError):
        source.consume(7)
    with pytest.raises(ValueError):
        source.consume(("only", 1))
    with pytest.raises(TypeError):
        token_triple(None)

    assert state.path.read_bytes() == before
    assert state.reading_for("ctx-1").token == reading.token
