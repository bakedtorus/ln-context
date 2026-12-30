"""The fixed scenario the vector-index equivalence test runs.

lncontext's disk index stands in lnsealedrecord and has to answer as it did before the move. This
module builds one index from seeded vectors and asks it the same questions on every path the index has: the exact
path before routing stands, the routed path after training, a prefiltered population, a retracted item and a
rebuilt matrix. It takes the index classes as arguments, so the same run was taken on the classes at their old place
(``vector_index_golden.json``) and is taken again on the classes at the new place.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping

import numpy as np

GENERATION = "equivalence-embedder|index"
DIMENSION = 32
ITEMS = 360
CHUNKS_EACH = 4
SEED = 20261108


def _vectors(rng: np.random.Generator, centers: np.ndarray, count: int) -> List[List[float]]:
    center = centers[rng.integers(len(centers))]
    drawn = center + 0.2 * rng.normal(size=(count, DIMENSION))
    drawn = drawn / np.linalg.norm(drawn, axis=1, keepdims=True)
    return [[float(value) for value in row] for row in drawn]


def _answers(matches: List[Any]) -> List[List[Any]]:
    return [
        [match.path(), match.region(), match.content_hash(), round(match.score(), 5), match.is_below_floor()]
        for match in matches
    ]


def run(root: Path, classes: Mapping[str, Any]) -> Dict[str, Any]:
    """Build the index under *root* with *classes* and answer every question; the answers are plain data."""
    policy = classes["RoutingPolicy"](
        bucket_target=40,
        routing_threshold=600,
        retrain_ratio=0.3,
        rebuild_ratio=0.1,
        budget_share=0.2,
        budget_floor=120,
        budget_ceiling=20_000,
    )
    layout = classes["IndexLayout"].beside(str(root / "embed_cache.sqlite3"), GENERATION)
    index = classes["DiskRegionIndex"](layout, policy)
    chunk = classes["DocumentChunk"]
    breadth = classes["ResultBreadth"](floor=0.5, least=3, cap=12)
    rng = np.random.default_rng(SEED)
    centers = rng.normal(size=(24, DIMENSION))
    centers = centers / np.linalg.norm(centers, axis=1, keepdims=True)
    for item_no in range(1, ITEMS + 1):
        pieces = [chunk(f"§{order}", f"item {item_no} chunk {order}") for order in range(CHUNKS_EACH)]
        index.admit(item_no, pieces, _vectors(rng, centers, CHUNKS_EACH))
    queries = [_vectors(rng, centers, 1)[0] for _ in range(6)]
    allowed = set(range(1, ITEMS + 1, 3))
    answers: Dict[str, Any] = {"exact": [_answers(index.search(query, breadth)) for query in queries]}
    answers["trained"] = index.train()
    answers["epoch"] = index.epoch_number()
    answers["routed"] = [_answers(index.search(query, breadth)) for query in queries]
    answers["allowed"] = [_answers(index.search(query, breadth, allowed)) for query in queries]
    for item_no in range(1, ITEMS + 1, 2):
        index.retract(item_no)
    answers["retracted"] = [_answers(index.search(query, breadth)) for query in queries]
    answers["rebuilt"] = index.rebuild()
    answers["after_rebuild"] = [_answers(index.search(query, breadth)) for query in queries]
    answers["row_totals"] = list(index.row_totals())
    answers["live_items"] = sorted(index.live_items())[:10]
    index.close()
    return answers
