"""옮긴 디스크 색인의 답이 옮기기 전과 같다 (설계의 등가 시험).

``vector_index_golden.json`` 은 색인이 lncontext.search에 있던 커밋(1eadd49b8)에서 같은 시나리오를 돌려 뜬 답이다.
여기서는 lnsealedrecord로 옮긴 클래스로 같은 시나리오를 돌려 전수 경로·라우팅 경로·prefilter·철거·재구축의 답이
한 줄도 다르지 않음을 본다.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, List

from vector_index_scenario import run

from lnsealedrecord.disk_region_index import DiskRegionIndex
from lnsealedrecord.document_chunk import DocumentChunk
from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.result_breadth import ResultBreadth
from lnsealedrecord.routing_policy import RoutingPolicy

GOLDEN = Path(__file__).with_name("vector_index_golden.json")
SCORE_PATHS = ("exact", "routed", "allowed", "retracted", "after_rebuild")
# Dot products rounded to 5 decimals can straddle a half-way boundary by 1 ULP across BLAS/SIMD builds.
SCORE_ABS_TOL = 2e-5


def _assert_matches_equivalent(actual: List[List[List[Any]]], expected: List[List[List[Any]]], path: str) -> None:
    assert len(actual) == len(expected), f"{path}: query count {len(actual)} != {len(expected)}"
    for query_index, (actual_rows, expected_rows) in enumerate(zip(actual, expected)):
        assert len(actual_rows) == len(expected_rows), f"{path}[{query_index}]: row count mismatch"
        for row_index, (actual_row, expected_row) in enumerate(zip(actual_rows, expected_rows)):
            assert actual_row[:3] == expected_row[:3] and actual_row[4:] == expected_row[4:], (
                f"{path}[{query_index}][{row_index}]: {actual_row!r} != {expected_row!r}"
            )
            assert math.isclose(actual_row[3], expected_row[3], abs_tol=SCORE_ABS_TOL), (
                f"{path}[{query_index}][{row_index}]: score {actual_row[3]!r} != {expected_row[3]!r}"
            )


def test_the_moved_index_answers_every_path_as_it_did_before(tmp_path: Path) -> None:
    classes = {
        "DiskRegionIndex": DiskRegionIndex,
        "DocumentChunk": DocumentChunk,
        "IndexLayout": IndexLayout,
        "ResultBreadth": ResultBreadth,
        "RoutingPolicy": RoutingPolicy,
    }
    answers = json.loads(json.dumps(run(tmp_path, classes)))
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert answers["trained"] is True and answers["rebuilt"] is True
    for path in SCORE_PATHS:
        _assert_matches_equivalent(answers[path], golden[path], path)
    assert {k: v for k, v in answers.items() if k not in SCORE_PATHS} == {
        k: v for k, v in golden.items() if k not in SCORE_PATHS
    }
