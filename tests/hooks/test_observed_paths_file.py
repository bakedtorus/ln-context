"""관측 열 — append는 절대 안 터지고, 읽기는 경로별 최신으로 접고, 커지면 접힌다.

과녁 다섯: **경로별 최신 상위 N**(같은 파일을 스무 번 읽어도 한 줄) · **못 읽는
줄은 버리고 계속 간다**(한 줄이 깨졌다고 목록이 통째로 사라지면 주입이 빈다) ·
**append 실패는 예외가 아니라 사연으로 나온다** · **문턱을 넘으면 원자적으로
접힌다**(반쯤 지워진 목록이 남는 창이 없다) · **접기는 주입 상한보다 넉넉히
남긴다**(접힌 직후 목록이 스무 줄에서 다시 자라지 않게).
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path

import pytest

from lncontextservice.hooks.observed_path import OP_READ, OP_WRITE, ObservedPath
from lncontextservice.hooks.observed_paths_file import (
    COMPACTION_KEEP_PATHS,
    ObservedPathsFile,
)
from lncontextservice.hooks.warm_supply import RECENT_PATH_LIMIT


def _file(tmp_path: Path) -> ObservedPathsFile:
    store = tmp_path / ".ln_context" / "store.sqlite3"
    store.parent.mkdir(parents=True, exist_ok=True)
    return ObservedPathsFile.beside(str(store))


def test_경로별_최신만_남고_최신이_먼저다(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    for entry in (
        ObservedPath("/a.py", OP_READ, 1.0),
        ObservedPath("/b.py", OP_WRITE, 2.0),
        ObservedPath("/a.py", OP_WRITE, 3.0),
    ):
        assert sink.append(entry) is None

    found = sink.latest_per_path(10)

    assert [entry.path for entry in found] == ["/a.py", "/b.py"]
    assert found[0].op == OP_WRITE and found[0].at == 3.0


def test_상한을_넘으면_최신부터_자른다(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    for index in range(5):
        sink.append(ObservedPath(f"/{index}.py", OP_READ, float(index)))

    found = sink.latest_per_path(2)

    assert [entry.path for entry in found] == ["/4.py", "/3.py"]


def test_못_읽는_줄은_버리고_계속_간다(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    sink.append(ObservedPath("/a.py", OP_READ, 1.0))
    path = Path(sink.path_text() or "")
    with path.open("a", encoding="utf-8") as handle:
        handle.write("{깨진 줄\n")
        handle.write(json.dumps({"path": "/b.py"}) + "\n")  # 칸이 모자라다
    sink.append(ObservedPath("/c.py", OP_READ, 2.0))

    assert [entry.path for entry in sink.latest_per_path(10)] == [
        "/c.py",
        "/a.py",
    ]
    assert sink.damaged() == 2


def test_적을_수_없는_자리는_예외가_아니라_사연을_준다(
    tmp_path: Path,
) -> None:
    """도구 호출 뒤에 실패가 튀면 잃는 것(한 줄)보다 무는 것(턴)이 크다."""
    blocked = tmp_path / "blocked"
    blocked.write_text("파일이지 디렉토리가 아니다", encoding="utf-8")
    sink = ObservedPathsFile.beside(str(blocked / "store.sqlite3"))

    failure = sink.append(ObservedPath("/a.py", OP_READ, 1.0))

    assert failure is not None
    assert "could not be written" in failure


def test_문턱_아래면_안_접는다(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    for index in range(5):
        sink.append(ObservedPath(f"/{index}.py", OP_READ, float(index)))

    assert sink.compact_if_large(threshold=100) is None
    assert sink.line_count() == 5


def test_문턱을_넘으면_경로별_최신으로_접힌다(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    for round_number in range(4):
        for index in range(3):
            sink.append(
                ObservedPath(f"/{index}.py", OP_READ, float(round_number * 10 + index))
            )

    folded = sink.compact_if_large(threshold=5)

    assert folded is not None and "folded the observation log" in folded
    assert sink.line_count() == 3
    assert {entry.path for entry in sink.latest_per_path(10)} == {
        "/0.py",
        "/1.py",
        "/2.py",
    }
    # 접힌 뒤에도 append는 그대로 이어진다.
    sink.append(ObservedPath("/새것.py", OP_WRITE, 99.0))
    assert sink.latest_per_path(1)[0].path == "/새것.py"


def test_접기가_남기는_수는_주입_상한보다_넉넉하다() -> None:
    """둘을 같게 두면 접기가 주입 밖의 이력을 통째로 버린다."""
    assert COMPACTION_KEEP_PATHS > RECENT_PATH_LIMIT


def test_메모리_저장소_옆에는_자리가_없다() -> None:
    sink = ObservedPathsFile.beside(":memory:")

    assert sink.path_text() is None
    assert sink.append(ObservedPath("/a.py", OP_READ, 1.0)) is None
    assert sink.latest_per_path(10) == ()


def test_append_waits_for_compaction_and_is_not_lost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sink = _file(tmp_path)
    sink.append(ObservedPath("/old", OP_WRITE, 1.0))
    rewriting, release, appended = Event(), Event(), Event()
    original = sink._rewrite

    def paused(entries):  # type: ignore[no-untyped-def]
        rewriting.set()
        assert release.wait(5)
        original(entries)

    monkeypatch.setattr(sink, "_rewrite", paused)

    def append() -> None:
        assert sink.append(ObservedPath("/new", OP_READ, 2.0)) is None
        appended.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        compacting = pool.submit(sink.compact_if_large, threshold=0)
        assert rewriting.wait(5)
        writing = pool.submit(append)
        try:
            assert not appended.wait(0.1)
        finally:
            release.set()
        assert compacting.result(5) is not None
        writing.result(5)
    assert [one.path for one in sink.latest_per_path(10)] == ["/new", "/old"]


def test_same_path_limit_keeps_each_operation(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    for entry in (
        ObservedPath("/a", OP_WRITE, 1.0),
        ObservedPath("/b", OP_WRITE, 2.0),
        ObservedPath("/a", OP_READ, 3.0),
    ):
        sink.append(entry)
    assert [(one.path, one.op) for one in sink.recent_accesses(1)] == [
        ("/a", OP_READ),
        ("/a", OP_WRITE),
    ]
