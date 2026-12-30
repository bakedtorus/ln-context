"""project_registry — 실행 환경 하나의 프로젝트 등록부(판 2)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from lncontextservice.access.project_registry import (
    MODE_DIRECT,
    PROJECT_AMBIGUOUS,
    PROJECT_UNREGISTERED,
    REGISTRY_FILE_NAME,
    ProjectNotResolved,
    ProjectRegistry,
    RegistryEntry,
    RegistryUnreadable,
    resolve_entry,
)
from lncontextservice.access.project_registry_file import REGISTRY_LOCK_NAME
from lnportableio.file_lock import exclusive_file_lock


def _entry(store_id: str, name: str) -> RegistryEntry:
    return RegistryEntry(
        store_id=store_id, mode=MODE_DIRECT, name=name, registered_at=1.0, registered_from=f"/projects/{name}",
        store_directory=f"/projects/{name}/.ln_context",
    )


def test_an_absent_file_is_an_empty_registry(tmp_path: Path) -> None:
    assert ProjectRegistry(tmp_path).entries() == ()


def test_entries_round_trip_through_the_file(tmp_path: Path) -> None:
    registry = ProjectRegistry(tmp_path)
    written = (_entry("aa" * 16, "alpha"), _entry("bb" * 16, "beta"))

    registry.replace_entries(written)

    assert registry.entries() == written


@pytest.mark.parametrize("text", ["not json", '{"version": 3, "entries": []}', '{"version": 1}',
                                  '{"version": 1, "entries": [{"store_id": "zz"}]}',
                                  '{"version": 2, "entries": [{"store_id": "' + "aa" * 16 + '", "mode": "direct"}]}'])
def test_a_broken_file_is_refused_not_read_as_empty(tmp_path: Path, text: str) -> None:
    (tmp_path / REGISTRY_FILE_NAME).write_text(text, encoding="utf-8")

    with pytest.raises(RegistryUnreadable):
        ProjectRegistry(tmp_path).entries()


def test_two_entries_for_one_store_id_are_not_written(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        ProjectRegistry(tmp_path).replace_entries((_entry("aa" * 16, "x"), _entry("aa" * 16, "y")))
    assert not (tmp_path / REGISTRY_FILE_NAME).exists()


def test_resolution_by_store_id_prefix_and_by_name() -> None:
    entries = (_entry("abcdef01" + "0" * 24, "alpha"), _entry("12345678" + "0" * 24, "beta"))

    assert resolve_entry(entries, "abcdef01").name == "alpha"
    assert resolve_entry(entries, "beta").store_id.startswith("12345678")


def test_a_hex_looking_name_loses_to_a_store_id_prefix() -> None:
    entries = (_entry("deadbeef" + "0" * 24, "first"), _entry("11111111" + "0" * 24, "deadbeef"))

    assert resolve_entry(entries, "deadbeef").name == "first"


def test_ambiguous_and_unregistered_are_refused_with_their_reasons() -> None:
    entries = (_entry("aa" * 16, "same"), _entry("bb" * 16, "same"))

    with pytest.raises(ProjectNotResolved) as ambiguous:
        resolve_entry(entries, "same")
    assert ambiguous.value.reason_tag == PROJECT_AMBIGUOUS and len(ambiguous.value.candidates) == 2

    with pytest.raises(ProjectNotResolved) as unknown:
        resolve_entry(entries, "nowhere")
    assert unknown.value.reason_tag == PROJECT_UNREGISTERED


def test_the_location_is_the_store_directory() -> None:
    assert _entry("aa" * 16, "alpha").location() == "/projects/alpha/.ln_context"


def test_a_row_takes_the_name_its_store_holds_now_and_none_is_added(tmp_path: Path) -> None:
    """the name in a row is a copy of the store's; a store with no row gets none here."""
    registry = ProjectRegistry(tmp_path)

    def unread() -> str:
        raise AssertionError("a store with no row is not read")

    assert registry.sync_name("aa" * 16, unread) is False and not registry.path().exists()
    rows = (_entry("aa" * 16, "alpha"), _entry("bb" * 16, "beta"))
    registry.replace_entries(rows)

    def read_under_the_lock() -> str:
        with pytest.raises(TimeoutError):
            with exclusive_file_lock(tmp_path / REGISTRY_LOCK_NAME, 0.05):
                pass
        return "new"

    assert registry.sync_name("bb" * 16, read_under_the_lock) is True
    assert registry.entries() == (rows[0], replace(rows[1], name="new"))
    written = registry.path().read_bytes()
    assert registry.sync_name("bb" * 16, lambda: "new") is False
    assert registry.sync_name("bb" * 16, lambda: None) is False and registry.sync_name("cc" * 16, unread) is False
    with pytest.raises(OSError, match="gone"):
        registry.sync_name("bb" * 16, _raising)
    assert registry.path().read_bytes() == written


def _raising() -> str:
    raise OSError("the store is gone")
