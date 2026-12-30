"""PreCompact 훅 — 압축을 그 세션의 epoch 로 알리고, 무슨 일이 있어도 압축을 막지 않는다."""

from __future__ import annotations

from pathlib import Path

import pytest

from lncontextservice.surface.cc_precompact_hook import database_path, handle
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.session_state import SessionKey, SessionStateFile


def _store(tmp_path: Path) -> str:
    (tmp_path / ".ln_context").mkdir()
    database = tmp_path / ".ln_context" / "store.sqlite3"
    database.write_bytes(b"")  # 자리 판정은 파일의 존재다 — 훅은 DB 를 열지 않는다.
    return str(database)


def test_cwd에서_프로젝트_저장소를_유도한다(tmp_path: Path) -> None:
    # 저장소 자리는 사람에게 보이는 파일 경로라 그 플랫폼의 꼴이다.
    project = tmp_path / "project"
    found = database_path({"cwd": str(project)})
    assert found == str(project / ".ln_context" / "store.sqlite3")


def test_cwd가_없으면_저장소를_모른다() -> None:
    """자리를 말해 주는 칸은 payload의 ``cwd`` 하나다 — 대신할 env가 없다."""
    assert database_path({}) is None


def test_세션의_epoch를_적고_그_세션에_결속된_문맥이_그것을_읽는다(tmp_path: Path) -> None:
    """훅과 서버가 같은 운용 파일을 물고 있는가 — 이 경로의 전부다."""
    database = _store(tmp_path)
    state = SessionStateFile.beside(database)
    assert state is not None
    state.bind(SessionKey("claude", "S"), "ctx-1")

    assert handle({"cwd": str(tmp_path), "trigger": "manual", "session_id": "S"}, 5_000.0) is True

    reading = state.reading_for("ctx-1")
    assert reading.bound and reading.token is not None and reading.token[1] == 1
    assert reading.source == "precompact:manual"
    # 옛 전역 표식은 더 찍지 않는다 — 남의 장부를 비우던 파일이다.
    assert CompactionMark.beside(database).stamped_at() is None


def test_저장소를_못_찾으면_조용히_성공하지_않는다() -> None:
    assert handle({}, 5_000.0) is False


def test_찍을_수_없는_자리여도_예외를_안_낸다(tmp_path: Path) -> None:
    """압축은 우리 없이도 진행돼야 한다 — 훅의 실패가 호스트를 막지 않는다."""
    assert handle({"cwd": str(tmp_path / "없는디렉토리")}, 5_000.0) is False


def test_세션_ID가_없으면_알리지_않고_거짓을_답한다(tmp_path: Path) -> None:
    """빈 ID 를 공용 세션에 모으지 않는다."""
    database = _store(tmp_path)

    assert handle({"cwd": str(tmp_path), "trigger": "auto"}, 7_000.0) is False

    state = SessionStateFile.beside(database)
    assert state is not None and state.generation() == ""  # 파일조차 생기지 않는다


def test_결속_전의_알림은_세션에_남아_결속_때_미소비로_선다(tmp_path: Path) -> None:
    """결속보다 먼저 온 신호도 잃지 않는다."""
    database = _store(tmp_path)

    assert handle({"cwd": str(tmp_path), "trigger": "auto", "session_id": "S"}, 7_000.0) is True

    state = SessionStateFile.beside(database)
    assert state is not None
    outcome = state.bind(SessionKey("claude", "S"), "ctx-late")
    assert outcome.kind == "bound" and outcome.pending_epoch == 1
    assert state.reading_for("ctx-late").token is not None


def test_직접_자리의_알림은_저장소_옆_운용_파일을_말한다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """직접 자리(HookSite)는 결속 번호가 없다 — 알림 문면은 운용 파일을 가리킨다."""
    database = _store(tmp_path)
    state = SessionStateFile.beside(database)
    assert state is not None
    state.bind(SessionKey("claude", "S"), "ctx-1")

    assert handle({"cwd": str(tmp_path), "trigger": "manual", "session_id": "S"}, 5_000.0) is True

    err = capsys.readouterr().err
    assert "context epoch announced to the session state beside the store" in err
    assert "marking failed" not in err
