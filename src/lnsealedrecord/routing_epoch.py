"""RoutingEpoch — 라우팅 판 하나: 중심 학습·배정·질의.

한 판은 구면 k-means로 세운 중심 행렬이다. 살아 있는 행마다 **가장 가까운 중심
하나**를 버킷 칸에 적고(상한도 균형 배정도 없다), 질의는 중심 전량과 내적해 버킷을
가까운 순으로 세운다 — 그중 몇을 여는지는 후보 예산이 정한다.

★**화이트닝은 두지 않는다**: 라우팅 전용 부분 PCA 백색화는 대결
프로브의 손잡이였고 제품의 첫 판에는 안 든다 — 손잡이 하나가 늘면 «어느 값이
지금 도나»가 코드를 열어야 답해지고, 그 값의 근거를 다시 재야 한다.

★**중심 파일은 판 번호가 곧 이름이다**: 판을 다시 세우는 쪽이 새 번호의 파일을
먼저 쓰고, 장부의 판 번호를 CAS로 올린 뒤 옛 파일을 지운다. 그래서 «옛 판을 읽는
중인 질의»가 파일을 잃지 않는다.

★**중심은 float32 원시 배열**이다 — 행 수는 파일 길이 ÷ 차원으로 계산된다(행렬
파일과 같은 규약: 길이가 곧 개수).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np
import numpy.typing as npt

from lnsealedrecord.vector_matrix import RESIDENT_ROW_BLOCK, SCORING_DTYPE

logger = logging.getLogger(__name__)

_Matrix = npt.NDArray[np.float32]
_Labels = npt.NDArray[np.int32]



class RoutingEpoch:
    """중심 행렬 한 벌 — 세우기·저장·배정·가까운 버킷 고르기."""

    def __init__(self, number: int, centroids: _Matrix) -> None:
        if number <= 0:
            raise ValueError(
                f"the routing epoch number must be 1 or greater: got "
                f"{number!r} (0 means \"no epoch\")"
            )
        self._number = number
        self._centroids = np.ascontiguousarray(
            centroids, dtype=SCORING_DTYPE
        )

    # ------------------------------------------------------------------ 생성

    @classmethod
    def trained(
        cls,
        number: int,
        sample: _Matrix,
        count: int,
        iterations: int,
        seed: int,
    ) -> "RoutingEpoch":
        """표본에서 구면 k-means로 중심 *count* 개를 세운다.

        표본이 중심 수보다 적으면 표본 수만큼만 세운다(빈 중심을 지어내지
        않는다). 씨앗이 인자인 것은 같은 재료에서 같은 판이 나와야 시험이
        결정적이기 때문이다.
        """
        rng = np.random.default_rng(seed)
        rows = np.ascontiguousarray(sample, dtype=SCORING_DTYPE)
        wanted = min(count, len(rows))
        if wanted < 1:
            raise ValueError(
                "no sample to build a routing epoch from; with 0 live "
                "rows no epoch is built"
            )
        picked = rng.choice(len(rows), wanted, replace=False)
        centroids = _normalized(rows[picked].copy())
        for _ in range(iterations):
            labels = _labels_of(rows, centroids)
            fresh = np.zeros_like(centroids)
            np.add.at(fresh, labels, rows)
            empty = ~np.isin(np.arange(len(centroids)), labels)
            if empty.any():
                # 빈 중심은 표본에서 다시 씨를 받는다 — 0벡터로 남으면 그 중심이
                # 모든 질의에서 같은 점수를 내는 유령 버킷이 된다.
                fresh[empty] = rows[
                    rng.choice(len(rows), int(empty.sum()), replace=False)
                ]
            centroids = _normalized(fresh)
        logger.info(
            "routing epoch training — epoch %d · %d centroids · %d "
            "sample rows · %d iterations",
            number,
            len(centroids),
            len(rows),
            iterations,
        )
        return cls(number, centroids)

    @classmethod
    def load(
        cls, path: Path, number: int, dimension: int
    ) -> Optional["RoutingEpoch"]:
        """중심 파일을 연다 — 없으면 ``None``, 모양이 다르면 크게 올린다."""
        try:
            raw = np.fromfile(str(path), dtype=SCORING_DTYPE)
        except FileNotFoundError:
            logger.error(
                "the centroid file of routing epoch %d is missing — "
                "%s. This query goes exhaustive (the epoch must be built "
                "again)",
                number,
                path,
            )
            return None
        if raw.size == 0 or raw.size % dimension:
            raise ValueError(
                f"the routing epoch file is broken — the {raw.size} "
                f"components of {path} are not a multiple of dimension "
                f"{dimension}"
            )
        return cls(number, raw.reshape(-1, dimension))

    # ------------------------------------------------------------------ 조회

    def number(self) -> int:
        """이 판의 번호 — 장부 메타가 기억하는 그 수."""
        return self._number

    def size(self) -> int:
        """중심 수 = 버킷 수."""
        return int(len(self._centroids))

    def dimension(self) -> int:
        """중심 한 줄의 성분 수."""
        return int(self._centroids.shape[1])

    # ------------------------------------------------------------------ 저장

    def save(self, path: Path) -> None:
        """중심을 원시 float32로 쓴다 — 길이가 곧 개수다."""
        self._centroids.tofile(str(path))
        logger.debug(
            "routing epoch saved — epoch %d · %d centroids (%s)",
            self._number,
            self.size(),
            path.name,
        )

    # ------------------------------------------------------------------ 배정

    def assign(self, vectors: _Matrix) -> _Labels:
        """각 행을 **가장 가까운 중심 하나**에 앉힌다(상한 없음)."""
        rows = np.ascontiguousarray(vectors, dtype=SCORING_DTYPE)
        if not len(rows):
            return np.empty(0, dtype=np.int32)
        return _labels_of(rows, self._centroids)

    def ranked(self, query: _Matrix) -> _Labels:
        """버킷 번호 **전량**을 질의에 가까운 순으로.

        몇 개를 여는지는 이 객체가 안 정한다 — 후보 예산이 찰 때까지 이 순서대로
        여는 것이 질의 경로의 일이라, 여기서는 «순서»만 준다. 중심 수는 아주 큰
        저장소에서도 수천 규모라 전량 정렬이 중심 전량과의 내적보다 싸다.
        """
        scores = self._centroids @ np.asarray(query, dtype=SCORING_DTYPE)
        return np.argsort(-scores).astype(np.int32)


def _labels_of(rows: _Matrix, centroids: _Matrix) -> _Labels:
    """블록으로 나눠 각 행의 최근접 중심 번호 — 상주 메모리의 장치."""
    labels = np.empty(len(rows), dtype=np.int32)
    for start in range(0, len(rows), RESIDENT_ROW_BLOCK):
        block = rows[start:start + RESIDENT_ROW_BLOCK]
        labels[start:start + len(block)] = np.argmax(
            block @ centroids.T, axis=1
        )
    return labels


def _normalized(matrix: _Matrix) -> _Matrix:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    united: _Matrix = matrix / norms
    return united
