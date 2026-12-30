"""The settings reader.

* an unchanged file read more than the racy window after its mtime is not read again (counted reads);
* a same-size edit in place whose mtime was put back stands when the last read came within the racy window;
* a read that breaks once and stands at the settle retry gives the new values;
* an edited file's values stand at the next call, and so do a file that appears and one that goes away;
* a broken edit raises naming its layer and place, logs an error, never gives the previous values, and the call after
  the repair gives the new ones;
* a mapping layer is fetched at every call;
* threads asking together each get one whole answer;
* one reader per area and places is shared in the process.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from lnsettings import settings_area
from lnsettings.layered_policy import LAYER_CODE, LAYER_GLOBAL, LAYER_LOCAL, LayeredPolicyError
from lnsettings.settings_area import FileLayer, MappingLayer, SettingsArea
from lnsettings.settings_reader import RACY_WINDOW_SECONDS, SETTLE_SECONDS, SettingsReader, shared_reader

DEFAULTS = {"first": 1, "second": 2}


def _check(key: str, value: Any) -> Optional[str]:
    return None if type(value) is int else f"{key} must be an integer, got {value!r}"


def _write(path: Path, values: Any, *, tick: int = 0) -> Path:
    path.write_text(values if isinstance(values, str) else json.dumps(values), encoding="utf-8")
    if tick:
        # The filesystem's clock may be coarser than two writes: move the mtime on, as a later edit would.
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + tick * 1_000_000_000))
    return path


@pytest.fixture()
def reads(monkeypatch: pytest.MonkeyPatch) -> List[Path]:
    counted: List[Path] = []
    real = settings_area.read_layer

    def counting(layer: str, path: Path, known: frozenset, max_bytes: int = 4096) -> Dict[str, Any]:
        counted.append(path)
        return real(layer, path, known, max_bytes)

    monkeypatch.setattr(settings_area, "read_layer", counting)
    return counted


def _later_than_the_racy_window() -> float:
    """A clock past the racy window of every file the test wrote just now, and of the ticks it moved them by."""
    return time.time() + 60.0


def _reader(machine: Path, local: Optional[Path] = None) -> SettingsReader:
    return SettingsReader(SettingsArea("sample", DEFAULTS, _check, FileLayer(machine),
                                       None if local is None else FileLayer(local)),
                          sleep=lambda seconds: None, clock=_later_than_the_racy_window)


def test_an_unchanged_file_is_not_read_again(tmp_path: Path, reads: List[Path]) -> None:
    machine = _write(tmp_path / "sample.json", {"first": 5})
    reader = _reader(machine)

    first = reader.values()
    second = reader.values()

    assert dict(first.values) == {"first": 5, "second": 2} and second is first
    assert reads == [machine]


def test_an_edited_file_stands_at_the_next_call_and_only_its_layer_is_read(tmp_path: Path, reads: List[Path],
                                                                         caplog: pytest.LogCaptureFixture) -> None:
    machine = _write(tmp_path / "machine.json", {"first": 5})
    local = _write(tmp_path / "local.json", {"second": 7})
    reader = _reader(machine, local)
    reader.values()
    reads.clear()

    _write(local, {"second": 86421}, tick=1)
    with caplog.at_level(logging.INFO, logger="lnsettings.settings_reader"):
        edited = reader.values()

    assert dict(edited.values) == {"first": 5, "second": 86421}
    assert dict(edited.sources) == {"first": LAYER_GLOBAL, "second": LAYER_LOCAL}
    assert reads == [local]
    assert f"settings area sample: the local layer {local} changed; keys with a new value: ['second']" in caplog.text
    assert "86421" not in caplog.text


def test_a_file_that_appears_or_goes_away_stands_at_the_next_call(tmp_path: Path) -> None:
    machine = tmp_path / "sample.json"
    reader = _reader(machine)
    assert dict(reader.values().sources) == {"first": LAYER_CODE, "second": LAYER_CODE}

    _write(machine, {"second": 4})
    assert reader.values().values["second"] == 4

    machine.unlink()
    assert dict(reader.values().values) == DEFAULTS


def test_a_broken_edit_gives_no_previous_values_and_the_repair_stands_at_once(tmp_path: Path,
                                                                            caplog: pytest.LogCaptureFixture) -> None:
    machine = _write(tmp_path / "sample.json", {"first": 5})
    reader = _reader(machine)
    assert reader.values().values["first"] == 5

    for tick, broken in enumerate(("{not json", {"third": 1}, {"first": "five"}), start=1):
        _write(machine, broken, tick=tick)
        with caplog.at_level(logging.ERROR, logger="lnsettings.settings_reader"), \
                pytest.raises(LayeredPolicyError) as refused:
            reader.values()
        assert (refused.value.layer, refused.value.path) == (LAYER_GLOBAL, machine)
        # The reader is left as it was: the next call reads the same broken file again and refuses again.
        with pytest.raises(LayeredPolicyError):
            reader.values()
    assert "settings area sample:" in caplog.text and "its previous values are not given" in caplog.text

    _write(machine, {"first": 6}, tick=9)
    assert reader.values().values["first"] == 6


def test_a_mapping_layer_is_fetched_at_every_call(tmp_path: Path) -> None:
    handed: Dict[str, Any] = {"first": 3}
    calls: List[int] = []

    def fetch() -> Dict[str, Any]:
        calls.append(1)
        return dict(handed)

    reader = SettingsReader(SettingsArea("sample", DEFAULTS, _check,
                                         local_source=MappingLayer(fetch, tmp_path / "config.yaml", "entry")))

    assert reader.values().values["first"] == 3
    handed["first"] = 4
    assert reader.values().values["first"] == 4
    assert len(calls) == 2


def _replace(path: Path, values: Any, tick: int) -> None:
    """Write as an editor saves: a whole new file put in place, so no reader meets a half-written one."""
    staged = _write(path.with_name(path.name + ".new"), values)
    os.replace(staged, path)
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + tick * 1_000_000_000))


def test_threads_asking_together_each_get_one_whole_answer(tmp_path: Path) -> None:
    machine = _write(tmp_path / "sample.json", {"first": 0, "second": 0})
    reader = _reader(machine)
    seen: List[tuple] = []
    failures: List[BaseException] = []
    stop = threading.Event()

    def ask() -> None:
        try:
            while not stop.is_set():
                values = reader.values().values
                seen.append((values["first"], values["second"]))
        except BaseException as failed:  # noqa: BLE001 — a thread's failure is reported to the test
            failures.append(failed)

    threads = [threading.Thread(target=ask) for _ in range(4)]
    for thread in threads:
        thread.start()
    for value in range(1, 30):
        _replace(machine, {"first": value, "second": value}, tick=value)
    stop.set()
    for thread in threads:
        thread.join()

    assert not failures
    assert seen and all(first == second for first, second in seen)


def test_one_reader_per_area_and_places_is_shared(tmp_path: Path) -> None:
    machine = tmp_path / "shared.json"

    def area() -> SettingsArea:
        return SettingsArea("shared_sample", DEFAULTS, _check, FileLayer(machine))

    assert shared_reader(area()) is shared_reader(area())
    assert shared_reader(area()) is not shared_reader(SettingsArea("shared_sample", DEFAULTS, _check,
                                                                   FileLayer(tmp_path / "other.json")))


def test_a_same_size_edit_in_place_with_its_mtime_put_back_stands_within_the_racy_window(tmp_path: Path) -> None:
    """inode, mtime and size are the same, but the last read came within RACY_WINDOW_SECONDS of the
    mtime, so the layer is read again."""
    machine = _write(tmp_path / "sample.json", {"first": 5})
    before = machine.stat()
    reader = SettingsReader(SettingsArea("sample", DEFAULTS, _check, FileLayer(machine)),
                            clock=lambda: before.st_mtime_ns / 1e9 + RACY_WINDOW_SECONDS / 2)
    assert reader.values().values["first"] == 5

    _write(machine, {"first": 6})
    os.utime(machine, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = machine.stat()
    assert (after.st_ino, after.st_mtime_ns, after.st_size) == (before.st_ino, before.st_mtime_ns, before.st_size)

    assert reader.values().values["first"] == 6


def test_a_read_that_breaks_once_and_stands_at_the_settle_retry_gives_the_new_values(
        tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """an in-place write seen half-way is read once more after SETTLE_SECONDS; no error is logged."""
    machine = _write(tmp_path / "sample.json", {"first": 5})
    pauses: List[float] = []

    def settle(seconds: float) -> None:
        pauses.append(seconds)
        _write(machine, {"first": 7}, tick=2)

    reader = SettingsReader(SettingsArea("sample", DEFAULTS, _check, FileLayer(machine)), sleep=settle,
                            clock=_later_than_the_racy_window)
    assert reader.values().values["first"] == 5

    _write(machine, '{"first": ', tick=1)
    with caplog.at_level(logging.ERROR, logger="lnsettings.settings_reader"):
        assert reader.values().values["first"] == 7
    assert pauses == [SETTLE_SECONDS]
    assert "its previous values are not given" not in caplog.text
