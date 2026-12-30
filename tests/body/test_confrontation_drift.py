"""표류 계량 공개 계약 — 청크별 max·양방향.

★과녁: **인코더 창 밖의 변경**이다. 전문 1회 계량은 인코더 실효 창(≈900자) 밖을
아예 못 읽어 실측 쌍의 23%가 «측정 불가»였고, 그래서 계량이 청크별 max로 바뀌었다
(사용자 채택 2026-08-12). 이 시험의 임베더는 그 창을 흉내내므로, **전문 1회면 0이
되는 쌍**을 만들어 두 척도가 갈리는 자리를 그대로 볼 수 있다.

계량의 창·겹침은 문턱 0.21과 **한 벌**이다 — 문턱을 잰 측정과 같은 셈이어야 그 값이
재현된다.
"""

from __future__ import annotations

from typing import List

import numpy as np
from read_stage import ReadStage

from lncontext.body.confrontation import DRIFT_OVERLAP, DRIFT_WINDOW
from lncontext.body.write_thresholds import REGISTRATION_DRIFT_THRESHOLD

_FILLER = "공통어휘 " * 260          # 1,300자 — 창(900자)을 넘긴다.
_OLD = _FILLER + "옛꼬리 " * 60      # 꼬리는 창 **밖**에 있다.
_NEW = _FILLER + "새꼬리 " * 60


def _whole_body_drift(stage: ReadStage, old: str, new: str) -> float:
    """옛 척도 — 본문 전체를 한 번 임베드해 코사인 하나로 재던 방식."""
    vectors: List[List[float]] = stage.embedder.embed([old, new])
    units = [
        np.asarray(vector) / float(np.linalg.norm(np.asarray(vector)))
        for vector in vectors
    ]
    return 1.0 - float(np.dot(units[0], units[1]))


def test_a_change_outside_the_window_is_invisible_to_the_whole_body_metric(
) -> None:
    # ★전제의 재현: 옛 척도에서 이 쌍은 **0**이다(측정 불가).
    stage = ReadStage()

    assert _whole_body_drift(stage, _OLD, _NEW) == 0.0


def test_the_chunkwise_max_catches_what_the_whole_body_metric_misses() -> None:
    stage = ReadStage()

    measured = stage.confrontation.drift(_OLD, _NEW)

    # 값 자체는 **실 모델의 함수**라 fake로 문턱(0.21)을 흉내내지 않는다 —
    # 여기서 보는 것은 «옛 척도가 0인 자리에서 새 척도가 무언가를 잡는다»이다.
    assert _whole_body_drift(stage, _OLD, _NEW) == 0.0
    assert measured > 0.0


def test_an_unchanged_body_drifts_nowhere() -> None:
    stage = ReadStage()

    assert stage.confrontation.drift(_OLD, _OLD) <= 1e-9


def test_the_metric_is_symmetric_because_both_directions_are_taken() -> None:
    # 양방향이라 추가와 삭제를 함께 잡는다 — 방향에 따라 답이 달라지지 않는다.
    stage = ReadStage()
    short = "짧은 본문 하나"

    assert stage.confrontation.drift(short, _NEW) == stage.confrontation.drift(
        _NEW, short
    )


def test_an_emptied_body_is_a_full_rewrite_not_a_zero() -> None:
    stage = ReadStage()

    assert stage.confrontation.drift(_OLD, "") == 1.0
    assert stage.confrontation.drift("", "") == 0.0


def test_the_window_and_overlap_stay_paired_with_the_measured_threshold(
) -> None:
    # ★문턱·창은 함께 측정됐다 — 한쪽만 갈면 0.21의 근거가 사라진다.
    assert (DRIFT_WINDOW, DRIFT_OVERLAP) == (900, 180)
    assert REGISTRATION_DRIFT_THRESHOLD == 0.21
