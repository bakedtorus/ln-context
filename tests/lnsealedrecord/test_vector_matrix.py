"""덧붙이기만 하는 float16 행렬 파일.

과녁 다섯:

- **행 번호 = 파일 안의 물리적 위치** — 덧붙임이 첫 번호를 주고, 그 번호의 뜻이
  나중에 안 바뀐다.
- **행은 들어올 때 단위 정규화된다** — 코사인 = 내적이 되어 질의가 한 번의 곱으로
  닫힌다.
- **매핑은 파일이 자란 만큼 다시 연다** — 형제가 덧붙인 행이 이 프로세스에 보인다.
- **길이가 곧 개수다** — 배수가 아닌 길이는 조용히 내림하지 않고 올린다.
- **옮겨 적기는 값을 안 건드린다**(:meth:`append_units`) — 재구축이 «다시 계산»이
  되면 재구축 전후의 점수가 미세하게 갈린다.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from lnsealedrecord.vector_matrix import (
    VectorMatrix,
    unit_rows,
    unit_vector,
)

DIM = 8


def _matrix(tmp_path: Path, name: str = "matrix.f16") -> VectorMatrix:
    return VectorMatrix(tmp_path / name, DIM)


def test_an_absent_file_is_zero_rows(tmp_path: Path) -> None:
    """아직 아무것도 안 썼다 — 없는 파일은 0행이다(오류가 아니다)."""
    assert _matrix(tmp_path).row_count() == 0
    assert _matrix(tmp_path).disk_bytes() == 0


def test_appending_gives_the_first_row_number(tmp_path: Path) -> None:
    """덧붙임이 첫 번호를 주고, 그 번호는 파일 안의 자리다."""
    matrix = _matrix(tmp_path)
    rng = np.random.default_rng(3)

    first = matrix.append(rng.normal(size=(4, DIM)).tolist())
    second = matrix.append(rng.normal(size=(2, DIM)).tolist())

    assert first == 0
    assert second == 4
    assert matrix.row_count() == 6


def test_an_empty_bundle_writes_nothing(tmp_path: Path) -> None:
    """0개를 넣는 것은 오류가 아니다 — 지금의 행 수를 그대로 준다."""
    matrix = _matrix(tmp_path)
    matrix.append(np.zeros((3, DIM)).tolist())
    assert matrix.append([]) == 3
    assert matrix.row_count() == 3


def test_rows_come_back_unit_normalised(tmp_path: Path) -> None:
    """정규화는 저장 쪽에 선다 — 임베더는 원 벡터를 준다."""
    matrix = _matrix(tmp_path)
    raw = (np.arange(DIM, dtype=np.float64) + 1.0) * 3.0
    matrix.append([raw.tolist()])

    stored = matrix.gather(np.array([0], dtype=np.int64))[0]

    assert float(np.linalg.norm(stored)) == pytest.approx(1.0, abs=1e-3)


def test_the_mapping_grows_with_the_file(tmp_path: Path) -> None:
    """형제가 덧붙인 행을 이 매핑이 그 자리에서 다시 연다."""
    matrix = _matrix(tmp_path)
    rng = np.random.default_rng(5)
    matrix.append(rng.normal(size=(2, DIM)).tolist())
    matrix.gather(np.array([0, 1], dtype=np.int64))    # 매핑이 선다

    sibling = _matrix(tmp_path)
    sibling.append(rng.normal(size=(3, DIM)).tolist())

    assert matrix.gather(np.array([4], dtype=np.int64)).shape == (1, DIM)


def test_a_row_past_the_end_is_refused_loudly(tmp_path: Path) -> None:
    """없는 행을 조용히 0벡터로 주지 않는다."""
    matrix = _matrix(tmp_path)
    matrix.append(np.ones((1, DIM)).tolist())

    with pytest.raises(IndexError):
        matrix.gather(np.array([5], dtype=np.int64))


def test_a_truncated_file_is_refused_loudly(tmp_path: Path) -> None:
    """길이가 행 크기의 배수가 아니면 마지막 행이 쓰레기가 된다."""
    matrix = _matrix(tmp_path)
    matrix.append(np.ones((2, DIM)).tolist())
    with open(tmp_path / "matrix.f16", "rb+") as handle:
        handle.truncate(matrix.disk_bytes() - 3)

    with pytest.raises(ValueError) as raised:
        matrix.row_count()

    assert "is truncated" in str(raised.value)


def test_carrying_units_over_does_not_change_the_bytes(
    tmp_path: Path,
) -> None:
    """재구축은 «같은 벡터를 새 자리에»이지 «다시 계산»이 아니다."""
    source = _matrix(tmp_path, "source.f16")
    rng = np.random.default_rng(9)
    source.append(rng.normal(size=(5, DIM)).tolist())
    carried = source.gather(np.arange(5, dtype=np.int64))

    sink = _matrix(tmp_path, "sink.f16")
    sink.append_units(carried)

    assert np.array_equal(
        sink.gather(np.arange(5, dtype=np.int64)), carried
    )


def test_a_wrong_shape_is_refused_loudly(tmp_path: Path) -> None:
    """차원이 다른 행이 조용히 섞이면 코사인이 쓰레기가 된다."""
    with pytest.raises(ValueError):
        unit_rows([[1.0, 0.0]], DIM)
    with pytest.raises(ValueError):
        _matrix(tmp_path).append([[1.0, 0.0]])


def test_a_zero_vector_survives_normalisation(tmp_path: Path) -> None:
    """0으로 나누지 않는다 — 퇴화 벡터의 거절은 임베더의 몫이다."""
    assert list(unit_vector([0.0, 0.0])) == [0.0, 0.0]
    assert unit_rows([[0.0] * DIM], DIM).shape == (1, DIM)


def test_a_non_positive_dimension_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        VectorMatrix(tmp_path / "x.f16", 0)
