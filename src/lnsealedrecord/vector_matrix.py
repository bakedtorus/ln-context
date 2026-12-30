"""VectorMatrix — 덧붙이기만 하는 float16 행렬 파일.

조각 하나가 행 하나이고, **행 번호는 파일 안의 물리적 위치**다. 파일은 끝에만
자라므로 이미 나간 행 번호의 뜻이 바뀌지 않는다 — 그래서 장부가 번호 하나로 행을
가리킬 수 있다.

★**모든 프로세스가 같은 파일을 메모리 매핑으로 읽는다**: 세션마다 서버가 떠도
벡터 사본은 하나이고 페이지 캐시를 나눠 쓴다. 프로세스마다 float64로 전량을
올리던 메모리와 기동 채움이 이 한 줄로 사라진다.

★**행은 들어올 때 단위 정규화된다**: 코사인 = 내적이 되어 질의 경로가 한 번의
행렬곱으로 닫힌다. 정규화가 저장 쪽에 서는 것은 계승 스토어와 같은 규율이다
(임베더는 원 벡터를 준다).

★**덧붙임은 fsync까지 간다**: 장부의 커밋이 «그 행이 파일에 있다»를 전제하므로,
행이 디스크에 닿기 전에 장부가 커밋되면 장부가 없는 행을 가리키게 된다. 반대
순서(행 먼저·장부 나중)의 실패는 고아 행이고 그것은 재구축이 거둔다.

★**매핑은 파일이 자란 만큼 다시 연다**: 형제 프로세스가 덧붙인 행은 이 프로세스
의 옛 매핑 밖이라, 장부가 가리키는 최대 행이 매핑된 행 수를 넘으면 그 자리에서
다시 매핑한다.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Optional, Sequence

import numpy as np
import numpy.typing as npt

logger = logging.getLogger(__name__)

# 저장 성분 = float16(임베딩 캐시와 같은 형식 — 코사인 오차가 랭킹 간격보다 세
# 자리 아래라는 실측이 그 자리에 이미 서 있다).
STORED_DTYPE = np.float16
# 점수는 float32로 낸다 — float16 누산은 768차원에서 눈에 띄게 어긋난다.
SCORING_DTYPE = np.float32
# 색인 유지보수(배정, 학습, 옮겨 적기)가 한 번에 메모리에 쥐는 행 수 — 상주 메모리를 묶는 유일한 장치다.
RESIDENT_ROW_BLOCK = 20_000

_Rows = npt.NDArray[np.float32]


class VectorMatrix:
    """한 쌍의 행렬 파일 — 덧붙이기·모아 읽기·행 수만 안다."""

    def __init__(self, path: Path, dimension: int) -> None:
        if dimension <= 0:
            raise ValueError(
                f"the matrix dimension must be positive: got "
                f"{dimension!r}"
            )
        self._path = Path(path)
        self._dimension = dimension
        self._stride = dimension * int(np.dtype(STORED_DTYPE).itemsize)
        self._lock = threading.RLock()
        self._map: Optional[np.memmap] = None
        self._mapped_rows = 0

    # ------------------------------------------------------------------ 조회

    def dimension(self) -> int:
        """한 행의 성분 수."""
        return self._dimension

    def path(self) -> Path:
        """이 행렬 파일의 자리."""
        return self._path

    def row_count(self) -> int:
        """파일이 담은 행 수 — **파일 길이가 곧 개수**다.

        길이가 행 크기의 배수가 아니면 조용히 내림하지 않고 올린다: 잘린 파일을
        «조금 적은 행»으로 읽으면 마지막 행이 쓰레기 벡터가 된다.
        """
        try:
            size = self._path.stat().st_size
        except FileNotFoundError:
            return 0
        rows, remainder = divmod(size, self._stride)
        if remainder:
            raise ValueError(
                f"the index matrix is truncated — the length {size} of "
                f"{self._path} is not a multiple of the row size "
                f"{self._stride} (dimension {self._dimension}). A rebuild "
                "must build this file again."
            )
        return rows

    def disk_bytes(self) -> int:
        """파일 크기 — 관측용(probe·로그)."""
        try:
            return self._path.stat().st_size
        except FileNotFoundError:
            return 0

    # ------------------------------------------------------------------ 쓰기

    def append(self, vectors: Sequence[Sequence[float]]) -> int:
        """행들을 파일 끝에 잇고 **첫 행 번호**를 준다(단위 정규화·fsync).

        빈 묶음은 아무것도 안 쓰고 지금의 행 수를 준다 — 부르는 쪽이 «0개를
        넣었다»를 자연스럽게 표현할 수 있게.

        직렬화는 이 객체가 지지 않는다: 부르는 쪽이 장부의 즉시 쓰기 트랜잭션
        안에서 부르므로 두 프로세스의 덧붙임이 겹치지 않는다.
        """
        if not len(vectors):
            return self.row_count()
        return self.append_units(unit_rows(vectors, self._dimension))

    def append_units(self, rows: _Rows) -> int:
        """**이미 단위 정규화된** 행들을 그대로 잇는다(재구축이 옮겨 적는 문).

        정규화를 한 번 더 걸면 float16으로 반올림된 값이 다시 나뉘어 바이트가
        미세하게 달라진다 — 재구축은 «같은 벡터를 새 자리에»이지 «다시 계산»이
        아니므로, 옮겨 적기는 값을 건드리지 않는다.
        """
        start = self.row_count()
        if not len(rows):
            return start
        if rows.ndim != 2 or rows.shape[1] != self._dimension:
            raise ValueError(
                f"index rows have the wrong shape — expected (n, "
                f"{self._dimension}), got {tuple(rows.shape)}"
            )
        payload = np.ascontiguousarray(
            rows.astype(STORED_DTYPE)
        ).tobytes()
        with open(self._path, "ab") as sink:
            sink.write(payload)
            sink.flush()
            os.fsync(sink.fileno())
        logger.debug(
            "matrix append — %d rows (from number %d · %s)",
            len(rows),
            start,
            self._path.name,
        )
        return start

    # ------------------------------------------------------------------ 읽기

    def gather(self, rows: npt.NDArray[np.int64]) -> _Rows:
        """그 행 번호들만 모아 float32로 올린다(순서는 준 대로)."""
        if not len(rows):
            return np.empty((0, self._dimension), dtype=SCORING_DTYPE)
        with self._lock:
            mapped = self._mapping(int(rows.max()) + 1)
            return np.array(mapped[rows], dtype=SCORING_DTYPE, copy=True)

    def block(self, start: int, stop: int) -> _Rows:
        """[start, stop) 구간을 float32로 — 재구축이 옮겨 적을 때 쓴다."""
        if stop <= start:
            return np.empty((0, self._dimension), dtype=SCORING_DTYPE)
        with self._lock:
            mapped = self._mapping(stop)
            return np.array(mapped[start:stop], dtype=SCORING_DTYPE, copy=True)

    def close(self) -> None:
        """진행 중인 읽기의 복사가 끝난 뒤 매핑을 반납한다(파일은 보존)."""
        with self._lock:
            self._release_mapping()

    # ------------------------------------------------------------------ 내부

    def _release_mapping(self) -> None:
        """잠금 안에서만 호출한다. 해제 실패는 숨기거나 참조를 버리지 않는다."""
        if self._map is not None:
            # NumPy has no public memmap close; no mapped views escape our lock.
            self._map._mmap.close()  # type: ignore[attr-defined]
            logger.debug("matrix unmapped — %s", self._path.name)
        self._map = None
        self._mapped_rows = 0

    def _mapping(self, needed: int) -> np.memmap:
        """*needed* 행까지 닿는 매핑 — 모자라면 그 자리에서 다시 연다."""
        with self._lock:
            if self._map is not None and self._mapped_rows >= needed:
                return self._map
            rows = self.row_count()
            if rows < needed:
                raise IndexError(
                    f"tried to read a row the index matrix does not "
                    f"have — {self._path} holds {rows} rows but {needed} "
                    "are needed"
                )
            self._release_mapping()
            self._map = np.memmap(
                self._path,
                dtype=STORED_DTYPE,
                mode="r",
                shape=(rows, self._dimension),
            )
            self._mapped_rows = rows
            logger.debug(
                "matrix mapped — %s · %d rows (dimension %d)",
                self._path.name,
                rows,
                self._dimension,
            )
            return self._map


def unit_rows(
    vectors: Sequence[Sequence[float]], dimension: int
) -> _Rows:
    """벡터 묶음을 (n, dim) float32 **단위 벡터**로 — 모양은 loud하게 검사한다.

    영벡터는 그대로 둔다(정규화가 0으로 나누지 않게) — 임베더가 이미 퇴화
    벡터를 거절하므로 여기 오는 영벡터는 시험이 지어낸 자리뿐이다.
    """
    rows = np.asarray(vectors, dtype=SCORING_DTYPE)
    if rows.ndim != 2 or rows.shape[1] != dimension:
        raise ValueError(
            f"index rows have the wrong shape — expected (n, "
            f"{dimension}), got {tuple(rows.shape)}"
        )
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    united: _Rows = rows / norms
    return united


def unit_vector(vector: Sequence[float]) -> _Rows:
    """질의 벡터 하나를 단위 float32로 — 코사인 = 내적의 나머지 절반."""
    row = np.asarray(vector, dtype=SCORING_DTYPE)
    norm = float(np.linalg.norm(row))
    return row if norm == 0.0 else row / norm


__all__ = ["RESIDENT_ROW_BLOCK", "SCORING_DTYPE", "STORED_DTYPE", "VectorMatrix", "unit_rows", "unit_vector"]
