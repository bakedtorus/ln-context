"""색인을 무는 **다른 프로세스** — 프로세스 사이 가시·경합 시험의 반대편.

시험이 하위 프로세스로 부른다(``python index_child.py <할 일> <자리> ...``).
스레드가 아니라 프로세스인 것이 요점이다: 이 색인의 계약 절반이 «파일 하나를 여러
프로세스가 나눠 쓴다»라, 한 프로세스 안에서는 그 계약이 시험되지 않는다.

할 일 둘:

- ``admit <자리> <첫 번호> <개수> <차원> <씨앗>`` — 그만큼 편입하고 «앉은 행 수»를
  찍는다.
- ``train <자리> <출발 표식>`` — 그 표식 파일이 생길 때까지 기다렸다가 판을 세우고
  ``won``/``lost`` 를 찍는다. 두 프로세스가 학습 표본을 복사한 뒤 별도 장벽에서
  기다려 같은 판 번호를 노리도록 한다. 프로세스 시작 속도에 기대지 않는다.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "src"))

import numpy as np  # noqa: E402

from lnsealedrecord.disk_region_index import (  # noqa: E402
    DiskRegionIndex,
)
from lnsealedrecord.document_chunk import DocumentChunk  # noqa: E402
from lnsealedrecord.index_layout import IndexLayout  # noqa: E402
from lnsealedrecord.routing_policy import RoutingPolicy  # noqa: E402

GENERATION = "test-embedder|index"
GATE_WAIT_SECONDS = 30.0


def _index(root: str) -> DiskRegionIndex:
    return DiskRegionIndex(
        IndexLayout.beside(
            str(Path(root) / "one" / "embed_cache.sqlite3"), GENERATION
        ),
        RoutingPolicy(
            bucket_target=86,
            routing_threshold=1_000,
            retrain_ratio=0.3,
            rebuild_ratio=0.3,
            budget_share=0.2,
            budget_floor=200,
            budget_ceiling=20_000,
        ),
    )


def _admit(root: str, first: int, count: int, dim: int, seed: int) -> None:
    index = _index(root)
    rng = np.random.default_rng(seed)
    for offset in range(count):
        item_no = first + offset
        rows = rng.normal(size=(2, dim))
        rows /= np.linalg.norm(rows, axis=1, keepdims=True)
        index.admit(
            item_no,
            [
                DocumentChunk(f"§{order}", f"항목 {item_no} 조각 {order}")
                for order in range(2)
            ],
            rows.tolist(),
        )
    print(index.row_totals()[1])


def _train(root: str, gate: str) -> None:
    index = _index(root)
    marker = Path(gate)
    deadline = time.monotonic() + GATE_WAIT_SECONDS
    while not marker.exists():
        if time.monotonic() > deadline:
            raise SystemExit("출발 표식이 안 왔다")
        time.sleep(0.001)
    snapshot = index._training_snapshot

    def both_captured():
        captured = snapshot()
        marker.with_name(f"{marker.name}.snapshot-{os.getpid()}").touch()
        while len(list(marker.parent.glob(f"{marker.name}.snapshot-*"))) < 2:
            if time.monotonic() > deadline:
                raise RuntimeError("the other trainer did not capture its snapshot")
            time.sleep(0.001)
        return captured

    index._training_snapshot = both_captured
    print("won" if index.train() else "lost")


def main(argv: list[str]) -> int:
    what = argv[1]
    if what == "admit":
        _admit(
            argv[2], int(argv[3]), int(argv[4]), int(argv[5]), int(argv[6])
        )
        return 0
    if what == "train":
        _train(argv[2], argv[3])
        return 0
    raise SystemExit(f"모르는 할 일: {what!r}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
