"""other_project_search — the meaning search of a project read directly.

``retrieve_nodes`` with ``project_text`` on a direct target answers from that project's own index, opened read-only,
and from its verbatim population on the ``mode=ro`` connection the reading already holds. The query is embedded by
**this** process's embedder and cache: the target's ``embed_cache`` is not opened, and nothing is written under its
directory. The index is found by this process's embedding generation, the same name the target's own server gives the
directory when it runs the same embedder; a target indexed by another generation has no such directory and is refused.

Module boundary: :mod:`~lncontextservice.surface.other_project_reads` asks this module for one recall
view per call through :meth:`OtherProjectSearch.recall_on`; this module knows nothing of the doors.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional, Tuple

from contextlib import contextmanager

from lncontext.body.body_context import BodyContext
from lncontext.body.companion import Companion
from lncontext.body.confrontation import CorpusConfrontation
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.recall_view import RecallView
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.search.reranker_client import Reranker
from lncontextservice.confrontation_policy import ConfrontationPolicy
from lncontext.search.text_embedder import TextEmbedder
from lncontext.store.store_qualification import CACHE_FILE_NAME
from lncontextservice.body_limit_policy import read_body_max_chars
from lncontextservice.surface.surface_settings import SurfaceSettings
from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.read_only_region_index import IndexAbsent, IndexUnreadable, ReadOnlyRegionIndex

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OtherProjectSearch:
    """What a direct target's search borrows from this process: its embedder and the generation that names the index."""

    embedder: TextEmbedder
    generation: str
    settings: SurfaceSettings
    # 리랭커 한 벌 — 이 프로세스의 것을 빌린다. 없으면 retrieve가 경고와 함께 후보 차례로 답한다.
    reranker: Optional[Reranker] = None

    def index_layout(self, database_path: Path) -> IndexLayout:
        """The target's index directory for this generation — beside its store, as its own server lays it out."""
        return IndexLayout.beside(str(Path(database_path).parent / CACHE_FILE_NAME), self.generation)

    @contextmanager
    def recall_on(self, database_path: Path, ctx: BodyContext, companion: Companion,
                  levels: ReliabilityLevels) -> Iterator[Tuple[RecallView, ReadOnlyRegionIndex]]:
        """One recall view over the target's read-only index, and that index — whose
        :meth:`~ReadOnlyRegionIndex.changed_while_read` the caller reads before answering;
        :class:`IndexAbsent`·:class:`IndexUnreadable` loudly."""
        layout = self.index_layout(database_path)
        index = ReadOnlyRegionIndex.open(layout, self.settings.routing())
        try:
            # 그 프로젝트의 본문 상한 — 질의 상한과 한 덩어리 판정이 그 저장소의 값을 따른다.
            body_max_chars = read_body_max_chars(str(database_path))
            indexer = ItemCorpusIndexer(self.embedder, index, body_max_chars=body_max_chars)
            # 다른 프로젝트 검색은 retrieve만 하므로 대면의 폭을 쓰지 않는다 — 그 저장소 옆 정책을 둔다.
            confrontation = CorpusConfrontation(ctx, indexer, self.embedder,
                                                lambda: ConfrontationPolicy.beside(str(database_path)).breadth(),
                                                query_chars_cap=self.settings.with_body_max_chars(
                                                    body_max_chars).query_chars_cap(),
                                                reranker=self.reranker)
            yield RecallView(ctx, confrontation, companion, levels), index
        finally:
            index.close()


__all__ = ["IndexAbsent", "IndexUnreadable", "OtherProjectSearch"]
