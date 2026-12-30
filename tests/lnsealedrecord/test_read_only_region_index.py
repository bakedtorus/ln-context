"""Another project's index, read without writing.

* a read-only index answers a query exactly as the owner's index does, and reports the same reach;
* every write is refused loudly, and the refusal leaves every file of the index as it was while its owner is open —
  reading goes on after it;
* an absent directory or a directory of another generation is :class:`IndexAbsent` and creates nothing there;
* a ledger that holds another generation is :class:`IndexUnreadable`.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict

import pytest
from index_stage import GENERATION, ClusteredVectors, numbers_of, open_index, pieces, plant, stage_policy

from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.read_only_region_index import IndexAbsent, IndexUnreadable, ReadOnlyRegionIndex
from lnsealedrecord.result_breadth import ResultBreadth

BREADTH = ResultBreadth(cap=10)


def _layout(root: Path, generation: str = GENERATION) -> IndexLayout:
    return IndexLayout.beside(str(root / "one" / "embed_cache.sqlite3"), generation)


def _files(directory: Path) -> Dict[str, str]:
    """Names and bytes; a WAL ``-shm`` by name only — every SQLite reader writes its read mark there."""
    return {str(path.relative_to(directory)): ("shm" if path.name.endswith("-shm")
                                               else hashlib.sha256(path.read_bytes()).hexdigest())
            for path in sorted(directory.rglob("*")) if path.is_file()}


def test_the_read_only_index_answers_as_the_owners_index_does(tmp_path: Path) -> None:
    material = ClusteredVectors()
    owner = open_index(tmp_path)
    plant(owner, material, items=30)
    query = material.query()
    expected = numbers_of(owner.search(query, BREADTH))

    reader = ReadOnlyRegionIndex.open(_layout(tmp_path), stage_policy())
    try:
        assert numbers_of(reader.search(query, BREADTH)) == expected
        assert reader.max_covered_item() == owner.max_covered_item() == 30
        assert reader.covered() == 30
    finally:
        reader.close()
        owner.close()


def test_every_write_is_refused_and_leaves_the_files_as_they_were(tmp_path: Path) -> None:
    material = ClusteredVectors()
    owner = open_index(tmp_path)
    plant(owner, material, items=5)
    # The owner stays open, as another project's server is while this one reads it: its WAL files stand.
    owner.max_covered_item()
    directory = _layout(tmp_path).directory()
    before = _files(directory)
    reader = ReadOnlyRegionIndex.open(_layout(tmp_path), stage_policy())
    try:
        with pytest.raises(PermissionError, match="admit on a read-only index"):
            reader.admit(6, pieces(6, 1), material.rows(1).tolist())
        with pytest.raises(PermissionError, match="retract on a read-only index"):
            reader.retract(1)
        with pytest.raises(PermissionError, match="train on a read-only index"):
            reader.train()
        with pytest.raises(PermissionError, match="rebuild on a read-only index"):
            reader.rebuild()
        assert _files(directory) == before
        # The refusals are failures it controls: the reader still answers afterwards.
        assert reader.max_covered_item() == 5
    finally:
        reader.close()
        owner.close()


def test_an_absent_index_is_refused_and_nothing_is_created_there(tmp_path: Path) -> None:
    with pytest.raises(IndexAbsent) as nowhere:
        ReadOnlyRegionIndex.open(_layout(tmp_path), stage_policy())
    assert nowhere.value.directory == _layout(tmp_path).directory()
    assert not (tmp_path / "one").exists()

    owner = open_index(tmp_path)
    plant(owner, ClusteredVectors(), items=2)
    owner.close()
    before = _files(tmp_path)
    with pytest.raises(IndexAbsent, match="other-generation"):
        ReadOnlyRegionIndex.open(_layout(tmp_path, "other-generation"), stage_policy())
    assert _files(tmp_path) == before


def test_a_ledger_of_another_generation_is_unreadable(tmp_path: Path) -> None:
    owner = open_index(tmp_path)
    plant(owner, ClusteredVectors(), items=2)
    owner.close()
    real = _layout(tmp_path)
    # The same directory asked for under another generation name: the ledger's stored generation differs.
    foreign = IndexLayout(real.directory(), "a-generation-this-ledger-never-held")
    with pytest.raises(IndexUnreadable, match="generation differs"):
        ReadOnlyRegionIndex.open(foreign, stage_policy())
