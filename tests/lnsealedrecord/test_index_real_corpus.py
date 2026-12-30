"""라우팅을 **실 분포**에 태운다 — 이 저장소의 조각 임베딩.

동작설계의 검증 셋째: 합성 군집만으로 회수율을 재면 실 분포에서 샌다. 형제
프로젝트의 실 동일도메인 코퍼스에서 옛 제품 점(고정 P)이 리콜 문턱을 놓친 것이
그 증거였고, 그래서 «우리 실 코퍼스에 문턱을 낮춰 판을 세우고 재는 게이트»가
설계에 들어왔다.

재료는 **이 저장소의 임베딩 캐시**다 — 같은 임베더가 이 저장소의 항목 본문을 갈라
이미 계산해 둔 조각 벡터들이라, 합성 군집이 못 나르는 것(이방성·같은 도메인의
가까운 이웃들)을 그대로 나른다. 캐시는 **읽기 전용으로만** 연다(``mode=ro``) —
게이트가 제 재료를 건드리면 다음 실행의 재료가 이번 실행의 함수가 된다.

★**이 코퍼스는 예산 하한 아래다**: 저장소의 조각 수가 제품 예산 하한보다 적어,
제품 상수 그대로면 예산이 코퍼스를 통째로 덮는다 — 그것이 하한의 **설계된 값**
이므로(작은 저장소에서 라우팅 = 전수) 그 자리를 먼저 재고, 예산이 실제로 조이는
자리는 하한을 코퍼스에 맞춰 내려 따로 잰다. 비율 0.2가 리콜 0.95를 내는 규모는
2만 문서 코퍼스에서 관측된 것이고, 그보다 훨씬 작은 코퍼스에서 같은
비율이 같은 회수율을 낸다는 관측은 **없다** — 그래서 조이는 자리에서는 회수율에
바닥을 세우지 않고 **예산 규칙의 계약**(예산만큼 모으고 멈춘다)을 잰다.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import List, Tuple

import numpy as np
import numpy.typing as npt
import pytest
from index_stage import GENERATION, numbers_of

from lnsealedrecord.disk_region_index import DiskRegionIndex
from lnsealedrecord.document_chunk import DocumentChunk
from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.result_breadth import ResultBreadth
from lnsealedrecord.routing_policy import RoutingPolicy
from lnsealedrecord.vector_matrix import SCORING_DTYPE, STORED_DTYPE

# 이 저장소의 임베딩 캐시 — 조각 벡터가 사는 자리(백업 범위 밖의 파생물).
CACHE_PATH = Path(__file__).resolve().parents[2] / ".ln_context" / (
    "embed_cache.sqlite3"
)
# 캐시가 나르는 벡터의 저장 형식 — 리틀엔디언 float16 한 줄이 한 벡터다.
CACHE_DTYPE = "<f2"
# 이보다 적으면 «실 분포»라 부를 재료가 아니다 — 그때는 크게 건너뛴다.
LEAST_ROWS = 300
# 질의로 쓸 실 벡터 수 — 코퍼스에서 결정적으로 고르게 뽑는다.
QUERIES = 200
RECALL_FLOOR = 0.95
TOP = 10

_Rows = npt.NDArray[np.float32]


def _real_rows() -> _Rows:
    """캐시의 벡터 전량 — 읽기 전용 연결, 키 순서라 결정적이다."""
    if not CACHE_PATH.exists():
        pytest.skip(
            f"실 코퍼스 게이트의 재료가 없다 — {CACHE_PATH} (이 저장소를 한 번도 "
            "색인하지 않은 체크아웃이다. 재료는 서버가 돌면 다시 선다)"
        )
    connection = sqlite3.connect(f"file:{CACHE_PATH}?mode=ro", uri=True)
    try:
        drawn = [
            np.frombuffer(row[0], dtype=CACHE_DTYPE).astype(SCORING_DTYPE)
            for row in connection.execute(
                "SELECT v FROM embedding ORDER BY k"
            )
        ]
    finally:
        connection.close()
    if len(drawn) < LEAST_ROWS:
        pytest.skip(
            f"실 코퍼스 게이트의 재료가 {len(drawn)}행뿐이다 — {LEAST_ROWS}행 "
            "미만은 실 분포의 이웃 구조를 못 나른다"
        )
    return _stored(np.vstack(drawn))


def _stored(rows: _Rows) -> _Rows:
    """색인이 저장하는 그대로 — 단위 정규화 뒤 float16으로 접었다 편 값.

    기준을 float32 원본으로 계산하면 «라우팅이 놓쳤다»와 «저장 형식이 반올림
    했다»가 한 얼굴이 된다.
    """
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    united = np.asarray(rows / norms, dtype=SCORING_DTYPE)
    folded: _Rows = np.asarray(
        united.astype(STORED_DTYPE), dtype=SCORING_DTYPE
    )
    return folded


def _query_rows(count: int, wanted: int) -> List[int]:
    """질의로 쓸 행 번호들 — 코퍼스를 고르게 훑는 결정적 선택."""
    step = max(1, count // wanted)
    return list(range(0, count, step))[:wanted]


def _planted(root: Path, rows: _Rows, policy: RoutingPolicy) -> DiskRegionIndex:
    """실 벡터를 한 조각씩 제 항목으로 눕힌 색인 — 항목 번호는 행 번호 + 1.

    한 항목에 한 조각인 것이 이 게이트의 선택이다: 접기가 여러 조각을 한 줄로
    모으면 «라우팅이 그 항목을 봤나»가 조각 하나의 운이 아니라 셋의 합이 되어,
    재는 것이 라우팅에서 접기로 미끄러진다.
    """
    index = DiskRegionIndex(
        IndexLayout.beside(
            str(root / "real" / "embed_cache.sqlite3"), GENERATION
        ),
        policy,
    )
    for ordinal, row in enumerate(rows):
        index.admit(
            ordinal + 1,
            [DocumentChunk("§1", f"실 조각 {ordinal}")],
            [row.tolist()],
        )
    return index


def _reference(rows: _Rows, asked: int) -> List[int]:
    """메모리 전수 기준 — 제 행을 뺀 상위 열 항목 번호."""
    scores = rows @ rows[asked]
    scores[asked] = -2.0
    return [int(one) + 1 for one in np.argsort(-scores)[:TOP]]


def _routed(
    index: DiskRegionIndex, rows: _Rows, asked: int
) -> List[int]:
    """색인의 답 — 제 항목을 뺀 상위 열."""
    found = numbers_of(
        index.search(rows[asked].tolist(), ResultBreadth(cap=TOP + 1))
    )
    return [one for one in found if one != asked + 1][:TOP]


def _recall(index: DiskRegionIndex, rows: _Rows) -> float:
    """실 질의 200개의 recall@10 — 전수 기준과 겹친 비율."""
    hit = 0
    total = 0
    for asked in _query_rows(len(rows), QUERIES):
        wanted = set(_reference(rows, asked))
        hit += len(wanted & set(_routed(index, rows, asked)))
        total += len(wanted)
    return hit / total


def _budget_records(
    caplog: pytest.LogCaptureFixture,
) -> List[Tuple[int, int, int, int, int]]:
    """예산 로그가 남긴 (판·예산·연 버킷·중심·후보) 튜플들."""
    return [
        (
            int(one.args[0]),
            int(one.args[1]),
            int(one.args[2]),
            int(one.args[3]),
            int(one.args[4]),
        )
        for one in caplog.records
        if isinstance(one.args, tuple)
        and one.name == "lnsealedrecord.disk_region_index"
        and str(one.msg).startswith("candidate budget")
    ]


def _policy(rows: int, budget_floor: int) -> RoutingPolicy:
    """제품 값 한 벌에서 **문턱과 예산 하한만** 이 코퍼스에 맞춘 정책."""
    return RoutingPolicy(
        bucket_target=720,
        routing_threshold=max(1, rows // 2),
        retrain_ratio=0.3,
        rebuild_ratio=0.3,
        budget_share=0.2,
        budget_floor=budget_floor,
        budget_ceiling=20_000,
    )


def test_the_real_corpus_keeps_the_exhaustive_top_ten(
    tmp_path: Path,
) -> None:
    """실 벡터 위의 recall@10 ≥ 0.95 — 제품 예산 상수 그대로.

    이 저장소의 조각 수는 예산 하한 아래라 예산이 코퍼스를 덮는다 — 하한이 약속한
    바로 그것이다(작은 저장소에서 라우팅은 전수와 같은 답을 낸다). 판은 실제로
    서고 배정도 실제로 돌므로, 이 게이트가 지키는 것은 «실 분포에서 판을 세우고
    답하는 길 전체가 전수와 같은 답을 내는가»다.

    ★**저장소가 하한을 넘겨 자라면 이 바닥은 비율을 무는 바닥이 된다**: 그때 이
    시험이 붉어지면 그것은 흔들림이 아니라 **관측**이다 — 비율 0.2가 이 저장소의
    실 분포·그 규모에서 0.95를 못 낸다는 사실이고, 상수를 다시 재라는 신호다.
    """
    rows = _real_rows()
    index = _planted(tmp_path, rows, _policy(len(rows), budget_floor=4_000))

    assert index.wants_training() is True
    assert index.train() is True
    assert index.epoch_number() == 1

    recall = _recall(index, rows)

    assert recall >= RECALL_FLOOR, recall


def test_the_centroid_rule_partitions_the_real_corpus_by_the_root(
    tmp_path: Path,
) -> None:
    """이 규모에서는 제곱근이 이겨 잘게 나눈다 — 버킷 목표는 하나만 부른다."""
    rows = _real_rows()
    policy = _policy(len(rows), budget_floor=4_000)
    index = _planted(tmp_path, rows, policy)
    assert index.train() is True

    wanted = policy.centroid_count(len(rows))

    assert wanted == int(np.ceil(np.sqrt(len(rows))))
    assert wanted > int(np.ceil(len(rows) / 720))


def test_the_budget_stops_the_opening_on_the_real_corpus(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """예산이 조이면 그 자리에서 멈춘다 — 모은 후보가 예산을 갓 넘는다.

    ★**바닥을 회수율에 안 세운다**: 이 코퍼스는 비율 0.2의 근거가 관측된 규모보다
    훨씬 작아, 여기서 회수율에 바닥을 세우면 그 수는 상수의 근거가 아니라 이
    코퍼스의 크기를 재는 것이 된다(설계의 «남는 경계는 규모다»). 여기서
    재는 것은 계약이다 — 예산만큼 모으고, 마지막 버킷이 통째로 들어와 조금 넘고,
    전수보다는 적게 본다.
    """
    rows = _real_rows()
    budget_floor = 100
    index = _planted(tmp_path, rows, _policy(len(rows), budget_floor))
    assert index.train() is True

    with caplog.at_level(
        logging.DEBUG, logger="lnsealedrecord.disk_region_index"
    ):
        index.search(rows[0].tolist(), ResultBreadth(cap=TOP))

    seen = _budget_records(caplog)
    assert len(seen) == 1
    _, budget, opened, centroids, candidates = seen[0]
    assert budget == max(budget_floor, int(np.ceil(0.2 * len(rows))))
    assert candidates >= budget            # 예산이 찰 때까지 연다
    assert candidates < len(rows)          # 그러나 전수는 아니다
    assert 0 < opened < centroids          # 연 버킷은 일부다

