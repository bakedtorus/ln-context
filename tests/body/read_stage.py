"""읽기 넷 시험의 무대 — 실 sqlite·실 색인·결정적 임베더.

:mod:`write_stage` 위에 **읽기 층을 실제로 조립**한다. 바꾸는 것은 하나뿐이다:
쓰기 무대의 색인 대역(``RecordingIndexer``)을 **실 색인**(:class:`ItemCorpusIndexer`)
으로 갈아끼워, 등록·대체·삭제가 정말로 색인을 채우고 비우게 한다 — 그래야
«철거만으로는 물러남 배제가 완성되지 않는다»를 시험이 실제로 볼 수 있다.

색인은 **실물**이다 — 디스크 색인(:class:`~lnsealedrecord.disk_region_index.
DiskRegionIndex`)이 무대마다 제 임시 디렉터리를 갖는다. 라우팅 문턱은
제품 값 그대로라 이 규모의 무대는 **전수 경로**로 돈다 — 라우팅이 과녁인 시험은
그 문턱을 스스로 낮춘다.

임베더는 **결정적 fake**다(:class:`WindowedFakeEmbedder`) — 그러나 아무 벡터나
주지 않는다: 인코더의 **실효 창(≈900자)**을 흉내내어, 창 밖 변경이 전문 1회
계량에서 사라지는 실측(«전문 1회는 쌍의 23%가 측정 불가»)을 시험이 재현할
수 있게 한다. 낱말 가방이라 «닮은 글이 더 가깝다»도 성립한다.

수치는 전부 **인자**다(잔여 자리표) — 무대가 값을 지어내면 그 값이 정본의
자리를 말없이 차지한다. 여기 적힌 숫자는 «시험이 고른 값»이지 설계값이 아니다.
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

# 프롬프트 틀을 걷는 도우미는 표면 무대 곁 한 자리에 산다(tests/surface/fake_embedding_text.py).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "surface"))
from fake_embedding_text import content_of_embedding_text  # noqa: E402
from write_stage import WriteStage

from lncontext.search.reranker_client import Reranker
from lncontext.body.companion import Companion
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.confrontation import CorpusConfrontation, RetrieveCounts
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.history_view import HistoryView
from lncontext.body.pinpoint_view import PinpointView
from lncontext.body.recall_view import RecallView
from lncontext.body.recency_view import RecencyView
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.search.region_embedder import EmbeddingError
from lnsealedrecord.result_breadth import ResultBreadth
from lnsealedrecord.routing_policy import RoutingPolicy
from lncontext.search.text_embedder import TextEmbedder
from lncontext.verbatim.quotation_budget import QuotationBudget

# 인코더 실효 창(«창은 인코더의 함수») — fake도 이 창을 지켜야 창 밖
# 변경이 «전문 1회면 0»으로 재현된다.
FAKE_WINDOW = 900
FAKE_DIMENSION = 32

# 시험 임베더의 세대 이름 — 색인 디렉터리의 이름이 된다. 실 배선의 세대와 갈려야
# 두 벡터 공간이 한 디렉터리에서 안 섞인다.
FAKE_GENERATION = "fake-embedder|test"


def fake_routing_policy(
    bucket_target: int = 720,
    routing_threshold: int = 20_000,
    retrain_ratio: float = 0.3,
    rebuild_ratio: float = 0.3,
    budget_share: float = 0.2,
    budget_floor: int = 4_000,
    budget_ceiling: int = 20_000,
) -> RoutingPolicy:
    """시험이 고른 라우팅 값 한 벌 — 기본은 **제품과 같은 수**다.

    여기 적힌 숫자는 «시험이 고른 값»이지 설계값이 아니다(값의 SSOT는
    :mod:`~lncontextservice.surface.surface_settings`). 기본을 제품과 같게 두는 것은
    무대의 규모(항목 몇 개)가 문턱 아래라 **전수 경로**로 돌게 하기 위함이고,
    라우팅이 과녁인 시험만 문턱을 낮춘다.
    """
    return RoutingPolicy(
        bucket_target=bucket_target,
        routing_threshold=routing_threshold,
        retrain_ratio=retrain_ratio,
        rebuild_ratio=rebuild_ratio,
        budget_share=budget_share,
        budget_floor=budget_floor,
        budget_ceiling=budget_ceiling,
    )


def fake_indexer(
    root: Path,
    embedder: Optional[TextEmbedder] = None,
    name: str = "one",
    policy: Optional[RoutingPolicy] = None,
) -> ItemCorpusIndexer:
    """색인 한 벌 — *root* 아래 *name* 자리에 **제 디렉터리**를 갖는다.

    두 색인을 견주는 시험은 *name* 을 갈라 서로의 장부를 안 물게 한다(같은
    자리를 열면 둘이 같은 파일에 쓰므로 «둘»이 아니다).
    """
    return ItemCorpusIndexer.beside(
        embedder if embedder is not None else WindowedFakeEmbedder(),
        str(root / name / "embed_cache.sqlite3"),
        FAKE_GENERATION,
        policy if policy is not None else fake_routing_policy(),
    )


class WindowedFakeEmbedder:
    """낱말 가방 임베더 — 앞 900자만 본다(인코더의 창을 흉내낸다).

    ``fails`` 를 세우면 임베딩이 죽는다 — «임베더 사망»(``embedder_down``)
    의 무대다. 죽는 방식은 실 부품과 같은 예외(:class:`EmbeddingError`)라, 시험이
    잡는 것이 실제로 잡히는 것과 같다.
    """

    def __init__(self) -> None:
        self.fails = False
        self.calls = 0

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.calls += 1
        if self.fails:
            raise EmbeddingError("시험용 임베더 사망")
        return [self._vector(text) for text in texts]

    @staticmethod
    def _vector(text: str) -> List[float]:
        vector = [0.0] * FAKE_DIMENSION
        for word in content_of_embedding_text(text)[:FAKE_WINDOW].split():
            digest = hashlib.sha256(word.encode("utf-8")).hexdigest()[:8]
            vector[int(digest, 16) % FAKE_DIMENSION] += 1.0
        if not any(vector):  # 빈 텍스트 — 영벡터는 계승 규율상 금지다.
            vector[0] = 1.0
        return vector


class CountedRecall:
    """시험이 수 셋을 따로 주지 않으면 무대의 수 셋으로 retrieve를 부르는 얇은 자리."""

    def __init__(self, view: RecallView, counts: RetrieveCounts) -> None:
        self.view = view
        self.counts = counts

    def build(self, *args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("counts", self.counts)
        return self.view.build(*args, **kwargs)


class ReadStage:
    """쓰기 무대 + 실 색인 + 읽기 창구 넷(recall·핀포인트·이력열람·최근활동)."""

    def __init__(
        self,
        floor: float = 0.30,
        least: int = 0,
        cap: Optional[int] = 10,
        query_chars_cap: int = 900,
        citation_cap: int = 3,
        bundle_cap: int = 9,
        index_root: Optional[Path] = None,
        reranker: Optional[Reranker] = None,
    ) -> None:
        self.write = WriteStage()
        self.embedder = WindowedFakeEmbedder()
        # 색인은 디스크에 사므로 무대도 자리가 필요하다. 안 주면 제 임시
        # 디렉터리를 소유하고 :meth:`close` 가(또는 GC가) 그것을 걷는다.
        self._workspace = (
            None if index_root is not None else tempfile.TemporaryDirectory()
        )
        root = (
            Path(index_root)
            if index_root is not None
            else Path(self._workspace.name)
        )
        self.indexer = fake_indexer(root, self.embedder)
        # 쓰기 경로가 **실 색인**을 부르게 한다(등록 편입·대체/삭제 철거).
        self.write.corpus = self.indexer  # type: ignore[assignment]
        self.corpus = SearchableCorpus(self.write.ctx)
        self.confrontation = CorpusConfrontation(
            self.write.ctx,
            self.indexer,
            self.embedder,
            lambda: ResultBreadth(floor=floor, least=least, cap=cap),
            query_chars_cap=query_chars_cap,
            reranker=reranker,
        )
        self.levels = ReliabilityLevels(self.write.ctx)
        self.companion = Companion(
            self.write.ctx, citation_cap=citation_cap, levels=self.levels
        )
        # retrieve의 수 셋 — 무대는 출력 수를 옛 폭 상한에, 후보 수를 그 다섯 배에, 문턱을 폭 문턱에 맞춘다.
        output = cap if cap is not None else 10
        self.counts = RetrieveCounts(output=output, candidates=output * 5, cosine_floor=floor)
        self.recall = CountedRecall(
            RecallView(self.write.ctx, self.confrontation, self.companion, self.levels), self.counts
        )
        self.pinpoint = PinpointView(
            self.write.ctx, self.companion, bundle_cap=bundle_cap
        )
        self.history = HistoryView(self.write.ctx)
        self.recency = RecencyView(self.write.ctx)

    # -------------------------------------------------------- 재료 세우기

    def plant(
        self,
        gist: str,
        stage_tag: str,
        parent: Optional[int] = None,
        body: Optional[str] = None,
        disposition: Optional[str] = None,
    ) -> int:
        """2스텝을 실제로 지나 항목 하나 — 색인 편입까지 진짜로 돈다."""
        return self.write.plant(
            gist, stage_tag, parent, disposition=disposition, body=body
        )

    def ladder(
        self, parent: int, prefix: str = "칸"
    ) -> Tuple[int, ...]:
        return self.write.ladder(parent, prefix=prefix)

    def knot_under(
        self, target: int, prefix: str = "매듭길", disposition: str = "done"
    ) -> int:
        return self.write.knot_under(
            target, disposition=disposition, prefix=prefix
        )

    # ------------------------------------------------------------ 예산·질의

    @staticmethod
    def budget(per_quote: int = 4_000, total: int = 40_000) -> QuotationBudget:
        """넉넉한 예산 한 벌 — 예산이 과녁인 시험만 이 값을 좁힌다."""
        return QuotationBudget(per_quote=per_quote, total=total)

    def close(self) -> None:
        """색인 자원과 임시 디렉터리를 반납한다 — 무대가 소유한 것만."""
        self.indexer.close()
        if self._workspace is not None:
            self._workspace.cleanup()
            self._workspace = None

    def strip_index(self, keep: Sequence[int] = ()) -> None:
        """색인을 비운다(*keep* 만 남긴다) — 콜드·차는 중 무대."""
        for item_no in self.corpus.numbers():
            if item_no not in keep:
                self.indexer.retract(item_no)
