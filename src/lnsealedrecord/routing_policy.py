"""RoutingPolicy — 라우팅과 유지보수의 수치 한 벌.

일곱 수가 **함께** 색인의 모양을 정하고 색인·유지보수·표면 세 층을 같이 흐른다:
버킷 목표 크기, 라우팅이 서는 문턱 행 수, 재학습 비율, 재구축 죽은 행 비율,
그리고 후보 예산의 비율·하한·상한. 나란한 일곱 인자로 흘리면 층마다 짝을 다시
맞춰야 하므로 값 객체 하나로 묶는다 —
:class:`~lnsealedrecord.result_breadth.ResultBreadth` 가 답의 폭을 그렇게 묶은
것과 같은 결이다.

★**고정된 탐색 폭 P는 없다**: 질의는 가까운 순으로 버킷을 열되
**후보 예산이 찰 때까지** 연다. 여는 버킷 수는 그때그때의 버킷 크기가 정하므로
값이 아니라 결과이고, 후보의 실제 수는 연 버킷들의 **합**이라 예산을 조금 넘길 수
있다 — 그래서 예산은 «상한»이 아니다.

★**값의 자리는 여기가 아니다**: 이 객체는 «어떻게 쓰이는가»만 안다. 값의 근거와
SSOT는 표면 설정(:mod:`~lncontextservice.surface.surface_settings`)이고, 그 근거는 대결
프로브와 실 동일도메인 코퍼스 프로브다. 여기에 기본값을 두면 그 기본값이 근거 없이 정본의 자리를 차지한다
(잔여 자리표 규율과 같은 결) — 그래서 **기본값이 없다**.

★**균형 배정도 상한도 없다**: 살아 있는 행마다 가장 가까운 중심 하나
에 앉는다. 큰 버킷의 분할은 첫 판의 대상이 아니다.
"""

from __future__ import annotations

import logging
import math

logger = logging.getLogger(__name__)

# 구면 k-means 반복 횟수 — 대결 프로브가 돌린 값 그대로. 손잡이가 아니라 조리법의
# 일부라 자리표로 열지 않는다(값이 바뀌면 중심이 바뀌고 회수율이 바뀐다).
KMEANS_ITERATIONS = 12

# 학습 표본의 상한 — 중심 학습은 표본으로 하고 배정은 전량으로 한다(색인 관례).
# 20만 행이면 768차원에서 float32 약 600MB의 곱 한 번이라 상주가 감당된다.
TRAINING_SAMPLE_CAP = 200_000

# 학습에 쓰는 난수 씨앗 — 같은 재료에서 같은 중심이 나와야 시험이 결정적이다.
TRAINING_SEED = 20260906


class RoutingPolicy:
    """라우팅 판과 유지보수가 함께 쓰는 일곱 수 — 기본값 없이 받는다."""

    def __init__(
        self,
        *,
        bucket_target: int,
        routing_threshold: int,
        retrain_ratio: float,
        rebuild_ratio: float,
        budget_share: float,
        budget_floor: int,
        budget_ceiling: int,
        iterations: int = KMEANS_ITERATIONS,
        sample_cap: int = TRAINING_SAMPLE_CAP,
        seed: int = TRAINING_SEED,
    ) -> None:
        self._require_positive("bucket_target", bucket_target)
        self._require_positive("routing_threshold", routing_threshold)
        self._require_ratio("retrain_ratio", retrain_ratio)
        self._require_ratio("rebuild_ratio", rebuild_ratio)
        self._require_ratio("budget_share", budget_share)
        self._require_positive("budget_floor", budget_floor)
        self._require_positive("budget_ceiling", budget_ceiling)
        self._require_ordered_budget(budget_floor, budget_ceiling)
        self._require_positive("iterations", iterations)
        self._require_positive("sample_cap", sample_cap)
        self._bucket_target = int(bucket_target)
        self._routing_threshold = int(routing_threshold)
        self._retrain_ratio = float(retrain_ratio)
        self._rebuild_ratio = float(rebuild_ratio)
        self._budget_share = float(budget_share)
        self._budget_floor = int(budget_floor)
        self._budget_ceiling = int(budget_ceiling)
        self._iterations = int(iterations)
        self._sample_cap = int(sample_cap)
        self._seed = int(seed)
        logger.debug(
            "routing policy — bucket target %d · threshold %d rows · "
            "retrain %.2f · rebuild %.2f · candidate budget %.2f (floor %d "
            "rows · ceiling %d rows)",
            self._bucket_target,
            self._routing_threshold,
            self._retrain_ratio,
            self._rebuild_ratio,
            self._budget_share,
            self._budget_floor,
            self._budget_ceiling,
        )

    # ------------------------------------------------------------------ 질의

    def candidate_budget(self, live_rows: int) -> int:
        """이 질의가 모을 후보 행 수의 **목표** — 비율에 하한·상한을 씌운다.

        가까운 버킷을 이 수가 찰 때까지 열고 멈춘다. 하한은 작은 저장소에서
        라우팅이 전수와 같아지는 자리이고(예산이 살아 있는 행보다 크면 버킷을
        다 연다), 상한은 큰 저장소에서 질의 시간을 묶는 자리다.

        ★**경계가 아니라 목표다**: 마지막으로 연 버킷이 통째로 들어오므로 실제
        후보 수는 이 수를 조금 넘는다. «상한»이라 부르면 그 문면이 틀린다
        («P×버킷 목표가 후보의 상한»이라는 옛 문면을 거둔 자리).
        """
        wanted = math.ceil(max(0, live_rows) * self._budget_share)
        return min(self._budget_ceiling, max(self._budget_floor, wanted))

    # ------------------------------------------------------------------ 학습

    def centroid_count(self, live_rows: int) -> int:
        """중심 수 = 버킷 목표가 부르는 수와 √(행 수) 중 **큰 쪽**(최소 1).

        두 규칙이 자리를 나눠 가진다: 라우팅 문턱 근처에서는 제곱근이
        이겨 **잘게** 나누고 — 실 동일도메인 코퍼스에서 같은 후보 예산이면 더 잘게
        나눈 쪽이 언제나 회수율이 높았다 — 아주 큰 저장소에서는 버킷 목표가 이겨
        버킷 하나의 크기를 묶는다.
        """
        return max(
            1,
            math.ceil(live_rows / self._bucket_target),
            math.ceil(math.sqrt(max(0, live_rows))),
        )

    def iterations(self) -> int:
        """구면 k-means 반복 횟수."""
        return self._iterations

    def sample_cap(self) -> int:
        """학습 표본의 상한 행 수."""
        return self._sample_cap

    def seed(self) -> int:
        """학습 난수 씨앗 — 같은 재료에 같은 중심(결정적 시험)."""
        return self._seed

    def wants_training(
        self, epoch: int, epoch_rows: int, live_rows: int
    ) -> bool:
        """판을 (다시) 세울 때인가 — 조건은 둘뿐이다.

        1. 판이 **없는데** 행 수가 문턱을 넘었다.
        2. 판을 세운 뒤 늘어난 행이 그때 행 수의 일정 비율을 넘었다.

        문턱 아래에서는 전수가 정확하고 빠르므로 판을 아예 안 세운다 — 라우팅은
        규모가 요구할 때만 서는 구조다.
        """
        if live_rows < self._routing_threshold:
            return False
        if epoch <= 0:
            return True
        if epoch_rows <= 0:
            return True
        return (live_rows - epoch_rows) > epoch_rows * self._retrain_ratio

    # ------------------------------------------------------------------ 재구축

    def wants_rebuild(
        self, dead_rows: int, orphan_rows: int, total_rows: int
    ) -> bool:
        """죽은 행과 고아의 합이 전체의 비율을 넘었나.

        고아 = 행렬 길이에서 장부 최대 행 번호를 뺀 것(행렬에는 덧붙였으나 장부가
        가리키지 않는 행). 둘을 한 저울에 다는 것은 둘 다 «읽히지 않는데 자리를
        먹는 행»이기 때문이다.
        """
        if total_rows <= 0:
            return False
        return (dead_rows + orphan_rows) > total_rows * self._rebuild_ratio

    # ------------------------------------------------------------------ 검증

    @staticmethod
    def _require_positive(name: str, value: float) -> None:
        if value <= 0:
            raise ValueError(
                f"the routing setting {name} must be positive: got "
                f"{value!r}. Zero and negative values are not read as "
                "\"unlimited\"."
            )

    @staticmethod
    def _require_ordered_budget(floor: int, ceiling: int) -> None:
        """하한이 상한보다 크면 예산이 어느 쪽도 못 지킨다 — 그 자리에서 올린다."""
        if floor > ceiling:
            raise ValueError(
                f"the candidate budget floor {floor!r} is greater than "
                f"the ceiling {ceiling!r}. Letting one of them quietly win "
                "makes \"what is the budget\" answerable only by opening "
                "the code."
            )

    @staticmethod
    def _require_ratio(name: str, value: float) -> None:
        if not 0.0 < value <= 1.0:
            raise ValueError(
                f"the routing setting {name} must be a ratio greater "
                f"than 0 and at most 1: got {value!r}"
            )
