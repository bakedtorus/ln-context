"""Retirement — stage 하나의 물러남. 판정은 :mod:`~lncontext.body.stage_retirement` 가 진다."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Retirement:
    """물러남 — 근거가 된 결정의 node 번호와 갈 stage 의 식별자. 둘 다 없을 수 있다.

    번호는 이 저장소의 번호다. 제품의 정의와 다른 저장소에서 들어온 chain 에는 이 저장소의 결정이 없다.
    """

    decision_no: Optional[int] = None
    goes_to: Optional[str] = None


__all__ = ["Retirement"]
