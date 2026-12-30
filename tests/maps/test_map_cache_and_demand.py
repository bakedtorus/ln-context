"""캐시·수요 파일의 공개 계약 — 본체와 압축기 사이의 유일한 통로.

과녁 여섯:

- **저장소 옆에 선다** — 자리를 부르는 쪽이 정하지 않는다(``:memory:`` 면 자리 없음).
- **없으면 빈 층이다** — 파일 부재는 병이 아니라 해상도 하나의 부재다.
- **깨진 줄은 loud하게 버려진다** — 그 줄만 빠지고 나머지는 산다.
- **같은 bundle_key는 교체된다** — 캐시는 이력이 아니라 «지금의 산문»이다.
- **수요는 중복을 허용한다** — 접는 것은 압축기의 몫이다.
- **append 의 실패는 전파하지 않는다** — 수요는 잃어도 다음 조회가 재생한다.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

import pytest

from lncontext.maps.map_cache_entry import MapCacheEntry
from lncontext.maps.map_cache_file import CACHE_FILE_NAME, MapCacheFile
from lncontext.maps.map_demand_entry import MapDemandEntry
from lncontext.maps.map_demand_file import DEMAND_FILE_NAME, MapDemandFile


def _entry(key: str = "1/7", address: str = "주소", prose: str = "산문") -> MapCacheEntry:
    return MapCacheEntry(
        bundle_key=key,
        parent_no=3,
        member_nos=(7, 9),
        content_address=address,
        prose=prose,
    )


def _demand(key: str = "1/7", address: str = "주소") -> MapDemandEntry:
    return MapDemandEntry(
        bundle_key=key, parent_no=3, member_nos=(7, 9), content_address=address
    )


# ------------------------------------------------------------------ 자리


def test_both_files_stand_beside_the_store(tmp_path: Path) -> None:
    database = str(tmp_path / "vault.sqlite3")

    assert MapCacheFile.beside(database).path_text() == str(
        tmp_path / CACHE_FILE_NAME
    )
    assert MapDemandFile.beside(database).path_text() == str(
        tmp_path / DEMAND_FILE_NAME
    )


def test_a_memory_store_has_no_place_for_either_file() -> None:
    """자리가 없는 것과 «쓰기에 실패했다»는 다른 사실이다(사고 열과 같은 결)."""
    assert MapCacheFile.beside(":memory:").path_text() is None
    assert MapDemandFile.beside(":memory:").path_text() is None


# ------------------------------------------------------------------ 캐시


def test_an_absent_cache_is_an_empty_layer_not_a_failure(tmp_path: Path) -> None:
    assert MapCacheFile.beside(str(tmp_path / "vault.sqlite3")).load() == {}


def test_a_laid_entry_comes_back_whole(tmp_path: Path) -> None:
    cache = MapCacheFile.beside(str(tmp_path / "vault.sqlite3"))

    cache.replace(_entry())

    assert cache.load() == {"1/7": _entry()}


def test_the_same_bundle_key_replaces_rather_than_piles_up(
    tmp_path: Path,
) -> None:
    cache = MapCacheFile.beside(str(tmp_path / "vault.sqlite3"))
    cache.replace(_entry(prose="옛 산문", address="옛"))

    cache.replace(_entry(prose="새 산문", address="새"))

    laid = cache.load()
    assert len(laid) == 1
    assert laid["1/7"].prose == "새 산문"
    assert (
        len(
            (tmp_path / CACHE_FILE_NAME)
            .read_text(encoding="utf-8")
            .splitlines()
        )
        == 1
    )


def test_a_broken_line_is_dropped_loudly_and_the_rest_survives(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / CACHE_FILE_NAME
    path.write_text(
        "{이건 JSON이 아니다\n"
        + json.dumps(_entry(key="1/20").as_dict(), ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )

    with caplog.at_level(logging.ERROR):
        laid = MapCacheFile(path).load()

    assert list(laid) == ["1/20"]
    assert "unreadable line" in caplog.text


# ------------------------------------------------------------------ 수요


def test_demand_allows_duplicates_and_keeps_the_order(tmp_path: Path) -> None:
    demand = MapDemandFile.beside(str(tmp_path / "vault.sqlite3"))

    demand.append(_demand(key="1/7"))
    demand.append(_demand(key="1/20"))
    demand.append(_demand(key="1/7", address="다른 주소"))

    keys = [one.bundle_key for one in demand.load()]
    assert keys == ["1/7", "1/20", "1/7"]


def test_consume_removes_only_the_exact_key_and_address_pairs(
    tmp_path: Path,
) -> None:
    """채운 것만 걷어 낸다 — 같은 묶음의 새 주소 수요와 다른 묶음은 남는다."""
    demand = MapDemandFile.beside(str(tmp_path / "vault.sqlite3"))
    demand.append(_demand(key="1/7"))
    demand.append(_demand(key="1/20"))
    demand.append(_demand(key="1/7"))  # 중복 — 같은 쌍이라 함께 걷힌다
    demand.append(_demand(key="1/7", address="새 주소"))

    removed = demand.consume([("1/7", "주소")])

    assert removed == 2
    assert [(one.bundle_key, one.content_address) for one in demand.load()] == [
        ("1/20", "주소"),
        ("1/7", "새 주소"),
    ]


def test_consume_with_nothing_matching_rewrites_nothing(tmp_path: Path) -> None:
    demand = MapDemandFile.beside(str(tmp_path / "vault.sqlite3"))
    demand.append(_demand(key="1/7"))
    before = demand._path.stat().st_mtime_ns  # type: ignore[union-attr]

    assert demand.consume([("1/99", "주소")]) == 0
    assert demand._path.stat().st_mtime_ns == before  # type: ignore[union-attr]


def test_replace_keeps_a_piece_another_producer_laid_meanwhile(
    tmp_path: Path,
) -> None:
    """읽고·고치고·되쓰기가 잠금 아래 «지금의 파일»을 읽는다."""
    cache = MapCacheFile.beside(str(tmp_path / "vault.sqlite3"))
    cache.replace(_entry(key="1/7"))
    stale_view = cache.load()  # 실행 초의 사본 — 이것을 되쓰면 남의 편이 지워진다
    MapCacheFile.beside(str(tmp_path / "vault.sqlite3")).replace(
        _entry(key="1/20", prose="동시 공급자의 편")
    )

    cache.replace(_entry(key="1/7", prose="새 산문"))

    laid = cache.load()
    assert set(laid) == {"1/7", "1/20"}
    assert laid["1/20"].prose == "동시 공급자의 편"
    assert "1/20" not in stale_view


def test_append_gives_up_loudly_when_the_lock_is_held(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lnportableio.file_lock import exclusive_file_lock
    from lncontext.maps import map_demand_file

    monkeypatch.setattr(map_demand_file, "APPEND_LOCK_SECONDS", 0.1)
    demand = MapDemandFile.beside(str(tmp_path / "vault.sqlite3"))
    demand.append(_demand(key="1/7"))
    held = threading.Event()
    release = threading.Event()

    def holder() -> None:
        with exclusive_file_lock(demand._path.with_suffix(".lock"), timeout=None):  # type: ignore[union-attr]
            held.set()
            release.wait(5)

    thread = threading.Thread(target=holder)
    thread.start()
    held.wait(5)
    try:
        with caplog.at_level(logging.ERROR):
            demand.append(_demand(key="1/20"))  # 예외 없음
        assert "could not append the map demand" in caplog.text
    finally:
        release.set()
        thread.join(5)
    assert [one.bundle_key for one in demand.load()] == ["1/7"]


def test_a_failed_append_is_loud_but_never_propagates(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """수요는 잃어도 다음 조회가 재생한다 — 가라앉는 것이 없다."""
    blocked = tmp_path / "디렉토리인 자리"
    blocked.mkdir()

    with caplog.at_level(logging.ERROR):
        MapDemandFile(blocked).append(_demand())

    assert "could not append" in caplog.text


def test_a_memory_place_swallows_nothing_because_there_is_nothing_to_write(
    caplog: pytest.LogCaptureFixture
) -> None:
    """자리가 없는 것은 실패가 아니다 — 로그도 안 뜬다(시험·in-process의 정상)."""
    with caplog.at_level(logging.ERROR):
        MapDemandFile(None).append(_demand())

    assert caplog.text == ""


# ------------------------------------------------------- 두 프로세스 (외부 판의 증거)


def test_two_processes_replacing_the_cache_keep_both_keys(tmp_path: Path) -> None:
    """외부 판이 세운 실 프로세스 경합 — 30회씩 교체하는 두 프로세스가 서로의 편을 못 지운다."""
    import subprocess
    import sys

    path = tmp_path / "map_cache.jsonl"
    code = """
import sys
from pathlib import Path
from lncontext.maps.map_cache_file import MapCacheFile
from lncontext.maps.map_cache_entry import MapCacheEntry
cache = MapCacheFile(Path(sys.argv[1]))
for i in range(30):
    cache.replace(MapCacheEntry(sys.argv[2], 0, (1, 2), str(i), "[1] [2]", False))
    cache.load()
"""
    src = str(Path(__file__).resolve().parents[2] / "src")
    children = [
        subprocess.Popen(
            [sys.executable, "-c", code, str(path), key],
            stderr=subprocess.PIPE, env={"PATH": "/usr/bin:/bin", "PYTHONPATH": src},
        )
        for key in ("a", "b")
    ]
    for child in children:
        _, stderr = child.communicate(timeout=60)
        assert child.returncode == 0, stderr.decode()
    laid = MapCacheFile(path).load()
    assert set(laid) == {"a", "b"}
    assert all(entry.content_address == "29" for entry in laid.values())
