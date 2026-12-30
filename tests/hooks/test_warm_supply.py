"""조립기와 그 자리 — 임베더 0·한 절이 깨져도 나머지는 가고, 삼킨 것은 크게 남는다.

과녁 다섯: **조립기는 임베더를 세우지 않는다**(지도는 그래프 계산이라 접속처가
필요 없다 — 요구하면 훅이 임베딩 서버를 기다리게 된다) · **지도가 깨져도 목록은
실린다**(다른 저장에서 오므로 함께 죽을 이유가 없다) · **삼킨 예외는 전문으로
일지에 눕는다** · **훅의 자리는 캐시를 요구하지 않는다**(임베딩 캐시는
임베더를 세우는 프로세스의 것이다) · **저장소가 없는 자리는 부재이지 실패가
아니다**.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Iterator

import pytest
from hook_stage import HookStage
from write_stage import CONCEPT, STRUCTURE

from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.observed_path import OP_READ, ObservedPath
from lncontextservice.hooks.warm_supply import WarmSupply
from lncontextservice.surface.session_state import SessionKey
from lncontext.store.store_discovery import CACHE_FILE_NAME


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


KEY = SessionKey("claude", "S-warm")


def _site(stage: HookStage) -> HookSite:
    found = HookSite.beneath(str(stage.root), KEY)
    assert found is not None
    return found


def _mine(path: str, op: str, at: float) -> ObservedPath:
    return ObservedPath(path, op, at, session_id=KEY.session_id, host=KEY.namespace, source_namespace="local")


def _assembled(site: HookSite, journal=None):  # type: ignore[no-untyped-def]
    return WarmSupply(site, journal or site.journal("시험")).assemble(site.supply_request("startup"))


def test_지도와_목록을_한_봉투로_모은다(stage: HookStage) -> None:
    concept = stage.plant("세션 연속 공급", CONCEPT)
    stage.plant("주입 골격", STRUCTURE, concept)
    site = _site(stage)
    site.observed_paths().append(_mine("/a.py", OP_READ, 1.0))

    material = _assembled(site)

    assert "주입 골격" in material.open_work
    assert material.boundary
    assert [entry.path for entry in material.recent] == ["/a.py"]
    assert material.notes == ()


def test_임베더도_접속처도_요구하지_않는다(stage: HookStage) -> None:
    """임베딩 주소(search_settings.json의 embed_host)가 없어도 지도가 선다 — 계산이기 때문이다."""
    stage.plant("concept", CONCEPT)
    site = _site(stage)

    material = _assembled(site)

    assert material.has_open_work()


def test_지도가_깨져도_목록은_실리고_사실이_남는다(
    stage: HookStage,
) -> None:
    """서로 다른 저장(DB ⊥ 파일)에서 오므로 함께 죽을 이유가 없다.

    스키마가 없는 저장소에 붙으면 조회가 그 자리에서 loud로 실패한다(:func:
    `~lncontext.body.body_assembly.attach_body_context` 의 계약) — 자리를 정한
    **뒤에** 합성 DB의 스키마를 비워 그 실패를 실제로 재현한다. Windows는
    열린 DB 파일을 삭제할 수 없으므로 파일 unlink에 기대지 않는다.
    """
    stage.plant("concept", CONCEPT)
    site = _site(stage)
    site.observed_paths().append(_mine("/a.py", OP_READ, 1.0))
    with closing(sqlite3.connect(site.database_path())) as connection:
        connection.execute("PRAGMA writable_schema = ON")
        connection.execute("DELETE FROM sqlite_master WHERE type = 'table'")
        connection.execute("PRAGMA writable_schema = OFF")
        connection.commit()
    journal = site.journal("시험")

    material = _assembled(site, journal)

    assert material.open_work == ""
    assert [entry.path for entry in material.recent] == ["/a.py"]
    assert any(
        "map of open leaves could not be read" in note
        for note in material.notes
    )
    journal_text = stage.journal_text()
    assert "traceback" in journal_text  # 전문이 눕는다(요약하면 재현이 안 된다).


def test_자리는_캐시를_요구하지_않는다(stage: HookStage) -> None:
    """임베딩 캐시가 없어도 훅의 자리는 선다 — 훅은 임베더를 안 문다.

    캐시를 함께 요구하면 «훅만 안 도는 프로젝트»가 생기고, 그 침묵은 «주입이
    왜 안 뜨지»로만 드러난다.
    """
    assert not (stage.store_dir / CACHE_FILE_NAME).exists()

    found = HookSite.beneath(str(stage.root))

    assert found is not None
    assert found.database_path() == stage.database_path


def test_저장소가_없는_자리는_부재다(tmp_path: Path) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()

    assert HookSite.beneath(str(bare)) is None


def test_없는_저장소를_만들지_않는다(tmp_path: Path) -> None:
    """``.ln_context/`` 만 있고 sqlite가 없으면 부재다 — 빈 DB를 낳지 않는다."""
    empty = tmp_path / "empty"
    (empty / ".ln_context").mkdir(parents=True)

    assert HookSite.beneath(str(empty)) is None
    assert list((empty / ".ln_context").iterdir()) == []


def test_일지_자리가_없으면_stderr가_받는다(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """저장소를 못 찾은 실패는 정의상 «저장소 옆»에 못 적힌다."""
    journal = HookJournal.beside(None, "시험")

    journal.failure("무언가 실패했다", ValueError("사유"))

    captured = capsys.readouterr().err
    assert "무언가 실패했다" in captured
    assert "ValueError" in captured
