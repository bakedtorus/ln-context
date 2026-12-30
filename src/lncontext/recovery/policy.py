"""RecoveryPolicy — 분류 문턱과 검토 예산의 **버전 있는 정책**.

정책은 계획에 통째로 박힌다(설계 «정책·모델 버전을 고정»). 값이 바뀌면
버전이 오르고, 옛 계획은 옛 값으로 읽힌다 — 문턱을 코드 상수로 두면 같은 계획이
배포마다 다르게 읽힌다.

예산 넷은 **필수**이고 무제한 기본값이 없다: 누적 검토 묶음 수 B ·
분할 깊이 D · 한 번의 분할 폭 F · 증거 본문 총량 T. 값은 합성 대량 시험이 정하는
것이라 여기 적힌 기본은 **출시 전 잠정값**이고, 그 사실은
:attr:`RecoveryPolicy.auto_add_enabled` 가 거짓인 것으로 드러난다 — 사람이 분류한
시험 자료로 보정하기 전에는 «관련 후보 없음»이 자동 추가가 아니라 검토다(설계
 마지막 문장).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping

DEFAULT_POLICY_ID = "default-v1"


@dataclass(frozen=True)
class RecoveryPolicy:
    """한 벌의 문턱과 예산 — 계획이 통째로 싣는다."""

    policy_id: str
    version: int
    # 검토 예산 넷.
    review_bundles_max: int
    split_depth_max: int
    split_width_max: int
    evidence_chars_max: int
    # 의미 비교: 이 값 이상의 최대 유사도를 가진 대상이 하나라도
    # 있으면 «관련 후보 있음»이고, 그 묶음은 상위 검토로 간다.
    related_threshold: float
    # 보정 전에는 거짓 — 관련 후보가 없어도 자동 추가하지 않고 검토로 보낸다.
    auto_add_enabled: bool
    # 블록 행렬 비교의 한 블록 행 수 — 텍스트 쌍마다 모델을 부르지 않는다.
    block_rows: int

    def __post_init__(self) -> None:
        for name in (
            "review_bundles_max",
            "split_depth_max",
            "split_width_max",
            "evidence_chars_max",
            "block_rows",
        ):
            if int(getattr(self, name)) <= 0:
                raise ValueError(
                    f"recovery policy {self.policy_id!r}: {name} must be a positive "
                    "finite number — an unlimited budget is not a policy"
                )
        if not 0.0 < self.related_threshold <= 1.0:
            raise ValueError("related_threshold has to be within (0, 1]")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "policy_id": self.policy_id,
            "version": self.version,
            "review_bundles_max": self.review_bundles_max,
            "split_depth_max": self.split_depth_max,
            "split_width_max": self.split_width_max,
            "evidence_chars_max": self.evidence_chars_max,
            "related_threshold": self.related_threshold,
            "auto_add_enabled": self.auto_add_enabled,
            "block_rows": self.block_rows,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "RecoveryPolicy":
        return cls(
            policy_id=str(raw["policy_id"]),
            version=int(raw["version"]),
            review_bundles_max=int(raw["review_bundles_max"]),
            split_depth_max=int(raw["split_depth_max"]),
            split_width_max=int(raw["split_width_max"]),
            evidence_chars_max=int(raw["evidence_chars_max"]),
            related_threshold=float(raw["related_threshold"]),
            auto_add_enabled=bool(raw["auto_add_enabled"]),
            block_rows=int(raw["block_rows"]),
        )


# 잠정 기본값(출시 전 보정 대상 — 모듈 도크). B·D·F·T 는 «사람이 개별 항목을 전수
# 검토하지 않게» 하는 상한이지 작업 규모의 예측이 아니다.
POLICIES: Mapping[str, RecoveryPolicy] = {
    DEFAULT_POLICY_ID: RecoveryPolicy(
        policy_id=DEFAULT_POLICY_ID,
        version=1,
        review_bundles_max=24,
        split_depth_max=3,
        split_width_max=8,
        evidence_chars_max=60_000,
        related_threshold=0.80,
        auto_add_enabled=False,
        block_rows=256,
    ),
}


def policy_of(policy_id: str) -> RecoveryPolicy:
    """이름 → 정책. 모르는 이름은 KeyError — 표면이 FIX_ARGUMENT 로 옮긴다."""
    try:
        return POLICIES[policy_id]
    except KeyError:
        raise KeyError(
            f"unknown recovery policy {policy_id!r}; known: {tuple(POLICIES)}"
        ) from None
