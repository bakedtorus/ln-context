"""A module's settings area.

* a mapping layer a host hands over overrides a file layer key by key, and each value carries its layer's name;
* an area without a layer reads only the code defaults, and reading creates no file;
* the defences stop loudly and leave nothing behind: a key the area does not know, a refused value, a handed value that
  is not a mapping, a file over the area's own size cap — each names its layer and place, and the next read of a
  repaired source stands;
* a refused code default is the module's own defect: the declaration itself raises.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Optional

import pytest

from lnsettings.layered_policy import LAYER_CODE, LAYER_GLOBAL, LAYER_LOCAL, LayeredPolicyError
from lnsettings.settings_area import FileLayer, MappingLayer, SettingsArea, check_by_value_object, read_area

DEFAULTS = {"host": "http://localhost:1", "count": 3, "note": "none"}


def _check(key: str, value: Any) -> Optional[str]:
    if key == "count" and (type(value) is not int or value < 1):
        return f"count must be a positive integer, got {value!r}"
    if key == "host" and not (isinstance(value, str) and value.startswith(("http://", "https://"))):
        return f"host must be an http or https URL, got {value!r}"
    return None


def _write(path: Path, values: Any) -> Path:
    path.write_text(values if isinstance(values, str) else json.dumps(values), encoding="utf-8")
    return path


def _area(global_source: Any = None, local_source: Any = None, max_bytes: int = 4096) -> SettingsArea:
    return SettingsArea("sample", DEFAULTS, _check, global_source, local_source, max_bytes)


def test_a_mapping_layer_overrides_a_file_layer_key_by_key_and_names_its_layer(tmp_path: Path) -> None:
    machine = _write(tmp_path / "sample.json", {"host": "http://machine:1", "count": 4})
    entry: Mapping[str, Any] = {"count": 9}

    merged = read_area(_area(FileLayer(machine), MappingLayer(lambda: entry, tmp_path / "config.yaml", "plugin entry")))

    assert dict(merged.values) == {"host": "http://machine:1", "count": 9, "note": "none"}
    assert dict(merged.sources) == {"host": LAYER_GLOBAL, "count": LAYER_LOCAL, "note": LAYER_CODE}


def test_an_area_without_layers_reads_its_defaults_and_creates_nothing(tmp_path: Path) -> None:
    absent = tmp_path / "absent.json"

    assert dict(read_area(_area()).values) == DEFAULTS
    assert dict(read_area(_area(FileLayer(absent), MappingLayer(lambda: None, tmp_path / "c.yaml", "e"))).values) \
        == DEFAULTS
    assert not absent.exists()


def test_an_unknown_key_and_a_refused_value_name_the_layer_and_the_place(tmp_path: Path) -> None:
    machine = _write(tmp_path / "sample_settings.json", {"colour": "red"})

    with pytest.raises(LayeredPolicyError) as unknown:
        read_area(_area(FileLayer(machine)))
    assert str(unknown.value) == f"global sample settings {machine}: unknown fields ['colour']"

    _write(machine, {"count": 0})
    with pytest.raises(LayeredPolicyError) as refused:
        read_area(_area(FileLayer(machine)))
    assert (refused.value.layer, refused.value.path) == (LAYER_GLOBAL, machine)
    assert str(refused.value) == f"global sample settings {machine}: count must be a positive integer, got 0"

    _write(machine, {"count": 2})
    assert read_area(_area(FileLayer(machine))).values["count"] == 2


def test_a_handed_layer_that_cannot_stand_names_its_entry_and_place(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    handed: Any = ["not", "a", "mapping"]
    area = _area(local_source=MappingLayer(lambda: handed, config, "plugin entry ln-context"))

    with pytest.raises(LayeredPolicyError) as not_mapping:
        read_area(area)
    assert str(not_mapping.value) == f"local plugin entry ln-context {config}: not a mapping (list)"

    handed = {"host": "ftp://x"}
    with pytest.raises(LayeredPolicyError) as refused:
        read_area(area)
    assert str(refused.value) == f"local plugin entry ln-context {config}: host must be an http or https URL, got 'ftp://x'"

    handed = {"host": "https://x"}
    assert read_area(area).values["host"] == "https://x"


def test_a_file_over_the_area_s_own_cap_is_refused(tmp_path: Path) -> None:
    machine = _write(tmp_path / "sample.json", {"note": "x" * 100})

    with pytest.raises(LayeredPolicyError, match="over the 64 byte limit"):
        read_area(_area(FileLayer(machine), max_bytes=64))
    assert read_area(_area(FileLayer(machine), max_bytes=4096)).values["note"] == "x" * 100


def test_a_refused_code_default_is_the_module_s_own_defect() -> None:
    with pytest.raises(ValueError, match="the code default of count is refused"):
        SettingsArea("sample", {**DEFAULTS, "count": 0}, _check)


def test_a_check_by_value_object_answers_the_object_s_refusal() -> None:
    def build(values: Mapping[str, Any]) -> object:
        if values.get("count", 1) < 1:
            raise ValueError("count must be positive")
        return values

    check = check_by_value_object(build)

    assert check("count", 2) is None
    assert check("count", 0) == "count must be positive"
