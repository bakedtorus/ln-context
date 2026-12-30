"""Synthetic mmap lifetime checks; retained memmaps are never read after close."""

from concurrent.futures import ThreadPoolExecutor
import threading

import numpy as np
import pytest

from lnsealedrecord.vector_matrix import VectorMatrix


def populated(tmp_path):
    matrix = VectorMatrix(tmp_path / "matrix.f16", 8)
    matrix.append(np.arange(24).reshape(3, 8).tolist())
    return matrix


@pytest.mark.parametrize("reader", ["gather", "block"])
def test_close_releases_mapping_and_keeps_returned_rows(tmp_path, reader):
    matrix = populated(tmp_path)
    rows = (matrix.gather(np.array([2, 0], dtype=np.int64))
            if reader == "gather" else matrix.block(0, 2))
    expected = rows.copy()
    mapped = matrix._map
    assert not np.shares_memory(rows, mapped)
    matrix.close()
    matrix.close()
    assert mapped._mmap.closed
    assert matrix._map is None
    assert matrix._mapped_rows == 0
    np.testing.assert_array_equal(rows, expected)
    moved = matrix.path().with_suffix(".moved")
    matrix.path().rename(moved)
    moved.unlink()


def test_growth_releases_previous_mapping(tmp_path):
    matrix = populated(tmp_path)
    rows = matrix.block(0, 3)
    expected = rows.copy()
    old = matrix._map
    matrix.append([[1.0] * 8])
    assert matrix.block(3, 4).shape == (1, 8)
    assert old._mmap.closed
    assert matrix._map is not old
    np.testing.assert_array_equal(rows, expected)
    matrix.close()
    np.testing.assert_array_equal(rows, expected)


def test_failed_remap_leaves_empty_state_and_can_retry(tmp_path, monkeypatch):
    matrix = populated(tmp_path)
    matrix.block(0, 3)
    old = matrix._map
    matrix.append([[1.0] * 8])
    real_memmap = np.memmap

    def fail(*args, **kwargs):
        raise OSError("injected mapping failure")

    with monkeypatch.context() as patch:
        patch.setattr(np, "memmap", fail)
        with pytest.raises(OSError, match="injected"):
            matrix.block(3, 4)
    assert old._mmap.closed
    assert matrix._map is None
    assert matrix._mapped_rows == 0
    assert isinstance(matrix.block(0, 4), np.ndarray)
    assert isinstance(matrix._map, real_memmap)
    matrix.close()


@pytest.mark.parametrize("reader", ["gather", "block"])
@pytest.mark.parametrize("action", ["close", "remap"])
def test_copy_finishes_before_close_or_remap(tmp_path, monkeypatch, reader, action):
    matrix = populated(tmp_path)
    expected = matrix.block(0, 2)
    old = matrix._map
    matrix.append([[1.0] * 8])
    entered = threading.Event()
    release = threading.Event()
    attempted = threading.Event()
    finished = threading.Event()
    real_array = np.array
    indices = np.array([0, 1], dtype=np.int64)

    def gated_copy(*args, **kwargs):
        # Copy first: a broken implementation must fail assertions, not segfault.
        result = real_array(*args, **kwargs)
        if threading.current_thread().name.startswith("reader"):
            entered.set()
            assert release.wait(5)
        return result

    def read():
        return matrix.gather(indices) if reader == "gather" else matrix.block(0, 2)

    def compete():
        attempted.set()
        try:
            if action == "close":
                matrix.close()
            else:
                matrix.block(3, 4)
        finally:
            finished.set()

    monkeypatch.setattr(np, "array", gated_copy)
    with ThreadPoolExecutor(1, thread_name_prefix="reader") as readers:
        with ThreadPoolExecutor(1, thread_name_prefix="closer") as closers:
            pending = readers.submit(read)
            try:
                assert entered.wait(5)
                competing = closers.submit(compete)
                assert attempted.wait(5)
                assert not finished.wait(0.1)
                assert not old._mmap.closed
            finally:
                release.set()
            rows = pending.result(timeout=5)
            competing.result(timeout=5)
    assert old._mmap.closed
    np.testing.assert_array_equal(rows, expected)
    matrix.close()


def test_empty_reads_do_not_map_and_read_after_close_reopens(tmp_path):
    matrix = populated(tmp_path)
    assert matrix.block(0, 0).shape == (0, 8)
    assert matrix.gather(np.array([], dtype=np.int64)).shape == (0, 8)
    assert matrix._map is None
    expected = matrix.block(0, 3)
    old = matrix._map
    matrix.close()
    np.testing.assert_array_equal(matrix.block(0, 3), expected)
    assert matrix._map is not old
    matrix.close()
