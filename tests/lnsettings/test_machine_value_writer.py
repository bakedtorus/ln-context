"""write_machine_value — the installer's one way to set a key in an area's machine layer file.

It writes only what the area declares and its check accepts, keeps every other key and the file's order, makes the
file owner-only, and refuses before writing a byte: an area whose machine layer is not a file, an unknown key, a
refused value, a broken file (each a defence made inside the test, 설계 규칙 — the file stays as it was).
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any, Optional

import pytest

from lnsettings.layered_policy import LayeredPolicyError
from lnsettings.machine_value_writer import write_machine_value
from lnsettings.settings_area import FileLayer, MappingLayer, SettingsArea
from lnsettings.settings_reader import shared_reader

DEFAULTS = {"host": None, "count": 3, "note": "none"}


def _check(key: str, value: Any) -> Optional[str]:
    if key == "count" and (type(value) is not int or value < 1):
        return f"count must be a positive integer, got {value!r}"
    if key == "host" and value is not None and not (isinstance(value, str) and value.startswith("http")):
        return f"host must be an http URL, got {value!r}"
    return None


def _area(path: Path) -> SettingsArea:
    return SettingsArea("sample", DEFAULTS, _check, global_source=FileLayer(path))


def test_an_absent_file_and_directory_are_made_owner_only(tmp_path: Path) -> None:
    path = tmp_path / "made" / "sample.json"
    assert write_machine_value(_area(path), "host", "http://h:1") == path
    assert json.loads(path.read_text(encoding="utf-8")) == {"host": "http://h:1"}
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert shared_reader(_area(path)).values().values["host"] == "http://h:1"


def test_the_other_keys_and_their_order_stay(tmp_path: Path) -> None:
    path = tmp_path / "sample.json"
    path.write_text(json.dumps({"note": "kept", "count": 5}), encoding="utf-8")
    write_machine_value(_area(path), "host", "http://h:1")
    write_machine_value(_area(path), "count", 7)
    assert list(json.loads(path.read_text(encoding="utf-8")).items()) == [
        ("note", "kept"), ("count", 7), ("host", "http://h:1")]
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["sample.json"]  # no staging file left


@pytest.mark.parametrize(("key", "value", "reason"), [
    ("colour", "red", "colour is not one of its keys"),
    ("count", 0, "count must be a positive integer"),
    ("host", "ftp://h", "host must be an http URL"),
])
def test_an_unknown_key_or_a_refused_value_writes_nothing(tmp_path: Path, key: str, value: Any, reason: str) -> None:
    path = tmp_path / "sample.json"
    path.write_text(json.dumps({"count": 5}), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match=reason):
        write_machine_value(_area(path), key, value)
    assert path.read_bytes() == before
    # The refusal changed nothing: the next good write stands.
    write_machine_value(_area(path), "count", 6)
    assert json.loads(path.read_text(encoding="utf-8")) == {"count": 6}


def test_a_broken_file_is_refused_and_left_as_it_is(tmp_path: Path) -> None:
    path = tmp_path / "sample.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(LayeredPolicyError) as refused:
        write_machine_value(_area(path), "count", 6)
    assert str(path) in str(refused.value)
    assert path.read_text(encoding="utf-8") == "{not json"


def test_an_area_whose_machine_layer_is_not_a_file_is_refused(tmp_path: Path) -> None:
    area = SettingsArea("sample", DEFAULTS, _check,
                        global_source=MappingLayer(lambda: {"count": 4}, tmp_path / "host.yaml", "entry"))
    with pytest.raises(ValueError, match="its machine layer is not a file"):
        write_machine_value(area, "count", 6)
    assert list(tmp_path.iterdir()) == []
