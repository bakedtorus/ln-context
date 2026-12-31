"""CorpusConfrontation — 검색 한 벌 (2~7항).

:class:`~lncontext.body.confrontation_seam.Confrontation` 의 실구현. 정본의 배역:
«벡터 유사 + 사슬. 예약 대면과 질의 recall이 **공유**. 표류 계량도 이 자리(임베더·캐시 한 벌)».

1. **벡터 몫** — :class:`~lncontext.body.corpus_indexer.ItemCorpusIndexer` 의 코사인.
   폭은 :class:`~lnsealedrecord.result_breadth.ResultBreadth`(문턱 ∧ 최소 ∧ 상한
   — top-k가 아니다). 문턱을 못 넘고 최소 보장으로 실린 줄은 **버리지 않고 표시**
   한다.
2. **사슬** — 상위 후보의 사슬 위치(조상 열)와 히트의 이웃(현재 부모).
3. **낱말 받침** — 임베더가 죽었으면 BM25 상위가 답하고, 색인이 차는 동안은 색인이 덮지 못한 번호의 BM25 상위를 더한다.
   축어 몫은 걷혔다.

retrieve(:meth:`CorpusConfrontation.retrieve`)는 같은 모집단에서 임베더 후보와 낱말 후보를 RRF로 합쳐 코사인 문턱으로
거르고 리랭커로 다시 매긴다.

★**형제를 따로 싣는 몫은 없다**: 형제도 위 세 몫의 같은 눈금
으로 경쟁한다 — 대면의 보증은 «전문 전달»이 아니라 «도달»이라, 안 걸린 형제의
존재는 :class:`~lncontext.body.reserve_op.ReserveOp` 이 경계의 진술에 얹는 계수
(«형제 N»)가 알리고 전수 조망은 계층구조가 진다.

★**모집단은 검색 가능 현행 하나다** — 벡터 몫도 낱말 몫도
:class:`~lncontext.body.searchable_corpus.SearchableCorpus` 를 지나므로, 색인이
아직 안 찬 콜드 상태에서도 물러난 몸체가 정본으로 제시되지 않는다.

★**임베더·캐시는 한 벌이다**: 이 객체와 색인이 **같은** 임베더 객체를 받아야 벡터
공간과 캐시 세대가 갈라지지 않는다(계승 A1의 «조립 유일 자리» 규율) —
:mod:`~lncontext.body.corpus_assembly` 가 그 한 자리다.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import AbstractSet, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple

import numpy as np
import numpy.typing as npt

from lncontext.body.body_context import BodyContext
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.corpus_reading import (
    EMBEDDER_AUTH_FAILED,
    EMBEDDER_DOWN,
    INDEXING,
    UNINDEXED,
    CorpusReading,
)
from lncontext.body.item_revision import ItemRevision
from lncontext.body.scope_filter import ScopeFilter
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.search.embedding_prompts import document_embedding_text
from lncontext.search.lexical_index import LexicalIndex, applies_to
from lncontext.search.region_embedder import EmbeddingAuthError, EmbeddingError
from lncontext.search.reranker_client import (
    Reranker,
    RerankerAuthError,
    RerankerFault,
    RerankerNotConfigured,
    RerankerUnreachable,
)
from lncontext.search.retrieve_ranking import floor_passing, rerank_order, rrf_fuse
from lnsealedrecord.result_breadth import ResultBreadth
from lncontext.search.text_embedder import TextEmbedder
from lncontext.body.notice import Notice
from lncontext.body.search_scope import Scope
from lncontext.interface_text import (
    NOTICE_INDEX_FILL_HALTED,
    NOTICE_LEXICAL_FALLBACK,
    NOTICE_PARENT_CHAIN,
    NOTICE_QUERY_CAPPED,
    NOTICE_RERANKER_UNAVAILABLE,
    TOOL_CREATE_DRAFT,
    ORIGIN_LEXICAL,
    ORIGIN_VECTOR,
    ORIGIN_VECTOR_BELOW_THRESHOLD,
    text,
)

logger = logging.getLogger(__name__)

# 출처 표식(«점수 노출 = 출처 표식만») — 점수를 싣지 않는다. 낱말 몫(BM25)과
# 코사인은 축이 달라, 점수를 노출하면 표면이 «비교 불가한 두 축»을 나란히 놓게 된다.
# ★**어휘가 닫혀 있으므로 두세 글자로 싣는다**: 이 값은 히트마다
# 붙어 형제 수만큼 곱해지고, 풀어 쓴 뜻(«문턱 아래 — 최소 보장으로 실림» 등)은
# 매번 같은 문장이라 도구 설명이 한 번 나른다.
# 토큰의 정본은 카탈로그다(:mod:`lncontext.interface_text`).
LEXICAL_GROUND = ORIGIN_LEXICAL
VECTOR_GROUND = ORIGIN_VECTOR
VECTOR_BELOW_FLOOR_GROUND = ORIGIN_VECTOR_BELOW_THRESHOLD

# 확정: 표류 계량 = **청크별 max** · 창 900자 · 겹침 180자 · 양방향 최적
# 대응. 값의 짝은 ``write_thresholds.REGISTRATION_DRIFT_THRESHOLD``(0.21)이고,
# 둘은 **함께** 재측정된다(임베딩 모델의 함수). ★계승 DocumentChunking을 쓰지 않는다: 그쪽은
# heading 경계로 먼저 가르므로 조각 경계가 달라져 문턱 보정이 재현되지 않는다
# (측정 무대 `chunk_drift.py` 의 고정창 슬라이서와 같은 셈이어야 한다).
DRIFT_WINDOW = 900
DRIFT_OVERLAP = 180
_DRIFT_STEP = DRIFT_WINDOW - DRIFT_OVERLAP

_Vector = npt.NDArray[np.float64]


def confrontation_query(gist: str, body: str) -> str:
    """초안 대면의 질의 = 요지 + 본문 — 색인 텍스트와 같은 짜임이다.

    짜임은 이 한 자리다. 질의 창은 요지 상한 + 1 + 본문 상한으로 계산되므로 이 글은 잘리지 않는다.
    """
    return f"{gist}\n{body}" if gist else body


# 리랭커 없이 답한 사유 — 접속처가 없다 ⊥ 닿지 못했다 ⊥ 인증이 서지 않았다 ⊥ 답이 어긋났다.
RERANKER_NOT_CONFIGURED = "reranker_not_configured"
RERANKER_UNREACHABLE = "reranker_unreachable"
RERANKER_AUTH_FAILED = "reranker_auth_failed"
RERANKER_FAULT = "reranker_fault"
SEVERITY_WARNING = "warning"


@dataclass(frozen=True)
class EmbedderFailure:
    """벡터 몫이 빠진 까닭 — 강등 라벨과, 고지가 싣는 원인 글(인증 거절만 싣는다)."""

    label: str
    detail: str = ""

    @classmethod
    def of(cls, failure: Exception) -> "EmbedderFailure":
        if isinstance(failure, EmbeddingAuthError):
            return cls(EMBEDDER_AUTH_FAILED, str(failure))
        return cls(EMBEDDER_DOWN)


@dataclass(frozen=True)
class RetrieveCounts:
    """retrieve 한 번의 수 셋 — 출력 수, 리랭크 후보 수, 후보 코사인 문턱. 값의 검사는 표면 형식층의 몫이다."""

    output: int
    candidates: int
    cosine_floor: float


class CorpusConfrontation:
    """대면과 recall이 공유하는 검색 한 벌 + 표류 계량."""

    def __init__(
        self,
        ctx: BodyContext,
        indexer: ItemCorpusIndexer,
        embedder: TextEmbedder,
        breadth: Callable[[], ResultBreadth],
        query_chars_cap: int,
        reranker: Optional[Reranker] = None,
    ) -> None:
        """*breadth*·*query_chars_cap* 은 **인자다** — 기본값을 지어내지 않는다.

        *breadth* 는 대면의 폭을 내는 함수다 — 대면 한 번마다 불러, 사람이 바꾼 정책이 재기동 없이 다음
        대면에 나간다. 그 함수의 실패(깨진 정책 파일)는 이 객체가 삼키지 않고 그대로 올린다. retrieve는 이 폭을 쓰지 않는다.

        *reranker* 가 없으면 retrieve는 리랭커 없이 후보 차례로 답하고 경고를 싣는다: 접속처가
        설정되지 않은 무대의 정상 형태이고, 대면(:meth:`search`)은 리랭커를 쓰지 않는다.
        """
        self._corpus = SearchableCorpus(ctx)
        self._process = ctx.process_definition()
        self._edges = ctx.edges()
        self._projection = ctx.projection()
        self._indexer = indexer
        self._embedder = embedder
        self._breadth = breadth
        self._query_cap = query_chars_cap
        self._reranker = reranker

    # ------------------------------------------------- Confrontation seam

    def search(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
    ) -> ConfrontationResult:
        """예약 대면 — 질의 = 요지+본문.

        사슬 몫은 고지로 실린다: 상위 후보의 조상 열(사슬 위치) — 히트의 이웃은
        각 히트의 ``current_parent`` 칸이 나른다.
        """
        reading = self.confront(self._joined(gist, body), scope=None)
        notices = (*reading.notices, *self._chain_notice(parent_ref))
        seen = ConfrontationResult(
            hits=reading.hits,
            above_threshold=reading.above_threshold,
            scope=reading.scope,
            boundary=reading.boundary(),
            notices=notices,
        )
        logger.debug(
            "confrontation — stage %r · parent %r · %d shown",
            stage_tag,
            parent_ref,
            len(seen.numbers()),
        )
        return seen

    def search_in(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
        stage_tags: Sequence[str],
        role_ids: Sequence[str] = (),
    ) -> ConfrontationResult:
        """:meth:`search` 와 같되 모집단을 *stage_tags* 로 좁힌다(계층 대면).

        폭(문턱·최소·상한)은 그대로이고, 범위는 경계 값의 ``scope`` 가 말한다. *role_ids* 는 그 범위를 정한 역할이다.
        """
        scope = ScopeFilter(self._process, TOOL_CREATE_DRAFT, stage_tags=stage_tags, role_ids=role_ids)
        reading = self.confront(self._joined(gist, body), scope=scope)
        return ConfrontationResult(
            hits=reading.hits,
            above_threshold=reading.above_threshold,
            scope=reading.scope,
            boundary=reading.boundary(),
            notices=(*reading.notices, *self._chain_notice(parent_ref)),
        )

    def confront(
        self,
        query: str,
        scope: Optional[ScopeFilter] = None,
    ) -> CorpusReading:
        """질의 하나 → 히트 + 경계의 진술(2~7항) — 대면이 쓰는 한 판.

        임베더가 죽었거나 인증을 거절했으면 같은 모집단의 BM25 상위 상한만큼이 답하고(코사인 문턱은 걸지 않는다), 색인이 차는 동안은
        색인이 덮지 못한 번호의 BM25 상위를 벡터 히트 뒤에 상한까지 더한다. 두 경우 모두 lexical_fallback 경고가
        notices 맨 앞에 선다.
        """
        notices: List[Notice] = []
        asked = self._capped(query, notices)
        rows = self._corpus.rows(scope)
        breadth = self._breadth()
        vector, above, failed = self._vector(asked, rows, breadth)
        self._fill_halt_notice(notices)
        newest = max(rows, default=0)
        degradation = self._degradation(len(rows), newest, failed)
        hits = list(self._vector_hits(vector, rows))
        cap = breadth.cap_count()
        if failed is not None:
            lexical = self._lexical().top(asked, set(rows), cap if cap is not None else len(rows))
            hits = [self._hit(no, rows, LEXICAL_GROUND) for no, _ in lexical]
            notices.insert(0, self._embedder_failure_notice(failed))
        elif degradation in (INDEXING, UNINDEXED):
            uncovered = self._uncovered(rows)
            room = (cap if cap is not None else len(rows)) - len(hits)
            if uncovered and room > 0:
                taken = {hit.item_no for hit in hits}
                extra = [no for no, _ in self._lexical().top(asked, uncovered, room) if no not in taken]
                hits.extend(self._hit(no, rows, LEXICAL_GROUND) for no in extra)
            # 저하가 서면 섞인 것이 있든 없든 경고를 단다.
            notices.insert(0, self._lexical_fallback_notice(INDEXING))
        reading = CorpusReading(
            hits=tuple(hits),
            scope=Scope() if scope is None else scope.scope(),
            population=len(rows),
            above_threshold=above,
            indexed_boundary=self._indexer.covered_through(),
            newest_number=newest,
            degradation=degradation,
            notices=tuple(notices),
        )
        logger.debug(
            "search — population %d · above threshold %d · hits %d · degradation %r",
            reading.population,
            reading.above_threshold,
            len(reading.hits),
            reading.degradation,
        )
        return reading

    def retrieve(
        self,
        query: str,
        scope: Optional[ScopeFilter],
        counts: RetrieveCounts,
    ) -> CorpusReading:
        """retrieve 한 판 — 후보를 모으고, 거르고, 다시 매겨 출력 수만큼 낸다.

        후보: 임베더 코사인 상위 N(N = 리랭크 후보 수)과, 글자 규칙이 서면 BM25 상위 N을 RRF로 합치고, 색인이 차는
        동안은 색인이 덮지 못한 번호의 BM25 상위 N도 늘 섞는다. 합친 차례에서 코사인이 문턱 아래인 번호를 빼고 앞에서
        N개를 둔다. 순위: 후보가 출력 수보다 많으면 리랭커 점수 순, 요청한 두 수가 같으면 리랭크 없이 후보 차례와
        안내 고지, 리랭커가 없거나 실패하면 후보 차례와 경고 고지. 임베더가 죽었으면 BM25 상위 출력 수와 경고 고지다.
        """
        notices: List[Notice] = []
        warnings: List[Notice] = []
        asked = self._capped(query, notices)
        rows = self._corpus.rows(scope)
        allowed = set(rows)
        newest = max(rows, default=0)
        try:
            matches = self._indexer.search(asked, ResultBreadth.top(counts.candidates), allowed)
        except (EmbeddingError, OSError) as failure:
            failed = EmbedderFailure.of(failure)
            self._fill_halt_notice(notices)
            logger.error("%s — retrieve answers from word matching (BM25) only: %s", failed.label, failure)
            picked = [no for no, _ in self._lexical().top(asked, allowed, counts.output)]
            warnings.append(self._embedder_failure_notice(failed))
            return self._retrieve_reading(
                [self._hit(no, rows, LEXICAL_GROUND) for no in picked], rows, scope, newest, failed.label,
                (*warnings, *notices), candidate_count=len(picked), lexical_fused=True, reranked=False, rerank_ms=None,
            )
        # 색인 보강의 멈춤(손상 감지 포함)은 검색이 드러내므로 검색 뒤에 고지로 싣는다.
        self._fill_halt_notice(notices)
        degradation = self._degradation(len(rows), newest, None)
        cosine: Dict[int, float] = {}
        embedder_top: List[int] = []
        for match in matches:
            item_no = ItemCorpusIndexer.item_number_of(match)
            if item_no in rows and item_no not in cosine:
                cosine[item_no] = match.score()
                embedder_top.append(item_no)
        lexical_lists: List[List[int]] = []
        fused = applies_to(asked)
        if fused:
            lexical_lists.append([no for no, _ in self._lexical().top(asked, allowed, counts.candidates)])
        if degradation in (INDEXING, UNINDEXED):
            uncovered = self._uncovered(rows)
            if uncovered:
                lexical_lists.append([no for no, _ in self._lexical().top(asked, uncovered, counts.candidates)])
            # 저하가 서면 섞인 것이 있든 없든 경고를 단다.
            warnings.append(self._lexical_fallback_notice(INDEXING))
        ordered = rrf_fuse(embedder_top, *lexical_lists) if lexical_lists else embedder_top
        self._fill_cosines(asked, ordered, cosine, rows)
        candidates = floor_passing(ordered, cosine, counts.cosine_floor, counts.candidates)
        picked, reranked, rerank_ms = self._ranked(asked, candidates, rows, counts, notices, warnings)
        hits = [
            self._hit(no, rows, VECTOR_GROUND if no in cosine else LEXICAL_GROUND)
            for no in picked
        ]
        return self._retrieve_reading(
            hits, rows, scope, newest, degradation, (*warnings, *notices), candidate_count=len(candidates),
            lexical_fused=bool(lexical_lists), reranked=reranked, rerank_ms=rerank_ms,
            above=sum(1 for no in picked if no in cosine),
        )

    def warm_hits(
        self, query: str, stage_tags: AbstractSet[str], *, cosine_floor: float, candidates: int,
    ) -> Iterator[ConfrontationHit]:
        """모집단을 훑지 않는 검색 — 후보를 먼저 뽑고, 번호마다 검색 가능 현행과 stage를 본다.

        :meth:`retrieve` 는 모집단 전량을 읽고 리랭커를 부르므로 큰 저장소에서 초 단위다. 이 문은 사람의 턴 앞에서
        도는 회상의 것이라 벡터 색인의 상위 *candidates* 와, 낱말 색인이 이미 서 있으면 BM25 상위 *candidates* 를
        RRF로 합친 차례로 답한다. 코사인이 *cosine_floor* 이상으로 확인된 번호만 낸다 — 색인이 아직 덮지 못해 코사인을
        모르는 번호는 내지 않는다. 임베더의 실패는 그대로 올린다.
        """
        asked = self._capped(query, [])
        cosine: Dict[int, float] = {}
        for match in self._indexer.search(asked, ResultBreadth.top(candidates)):
            cosine.setdefault(ItemCorpusIndexer.item_number_of(match), match.score())
        ordered = list(cosine)
        lexical = self._indexer.standing_lexical_index() if applies_to(asked) else None
        if lexical is not None:
            ordered = rrf_fuse(ordered, [no for no, _ in lexical.top(asked, None, candidates)])
            missing = {no for no in ordered if no not in cosine}
            if missing:
                for match in self._indexer.search(asked, ResultBreadth.top(len(missing)), missing):
                    cosine.setdefault(ItemCorpusIndexer.item_number_of(match), match.score())
        logger.debug("warm search — %d candidates · word index %s", len(ordered), lexical is not None)
        for item_no in ordered:
            if item_no not in cosine or cosine[item_no] < cosine_floor:
                continue
            if self._projection.stage_tag_of(item_no) not in stage_tags:
                continue
            current = self._corpus.row(item_no)
            if current is not None:
                yield self._hit(item_no, {item_no: current}, VECTOR_GROUND)

    # ------------------------------------------------------------ 표류 계량

    def drift(self, old_body: str, new_body: str) -> float:
        """옛↔새 본문의 표류 — **청크별 max·양방향 최적 대응**(확정).

        ``drift = max( max_i [1 - max_j cos(new_i, old_j)],
                       max_j [1 - max_i cos(new_i, old_j)] )``

        각 조각이 반대쪽에서 **가장 가까운 짝**을 하나 고르고(전역 할당 문제가
        아니다 — 최근접 하나씩), 두 방향의 최댓값이 답이다. 방향이 둘인 이유는
        추가와 삭제를 **함께** 잡기 위해서다. 전문 1회 계량은 인코더 실효 창
        (≈900자) 밖의 변경을 아예 못 읽어 실측 쌍의 23%가 측정 불가였다.

        비용은 캐시 위에서 사실상 0이다(같은 조각은 내용-주소 캐시가 답한다) —
        그래서 등록 표류와 재색인이 같은 벡터를 두 번 만들지 않는다.

        **순수 함수다**: 표면(큐 밖)에서 계량해 op에 실어 보낸다 — 원격 임베더
        HTTP가 단일 라이터를 통째로 막지 않게(«표면 사전 계산»).

        한쪽이 비어 조각이 0개면 대응할 짝이 없다 — 그 자리는 **1.0**(전면 개작)
        이고 loud 로그를 남긴다(측정 무대는 그런 쌍을 표본에서 뺐으므로 계량의
        정의가 없다 · 국소 결정 — 재론 조건: 빈 본문이 실제로 관측되면).
        """
        old_chunks = self._drift_chunks(old_body)
        new_chunks = self._drift_chunks(new_body)
        if not old_chunks and not new_chunks:
            return 0.0
        if not old_chunks or not new_chunks:
            logger.warning(
                "drift — one body is empty so it has 0 chunks "
                "(old %d · new %d) -> 1.0",
                len(old_chunks),
                len(new_chunks),
            )
            return 1.0
        vectors = self._unit_vectors([*old_chunks, *new_chunks])
        old_vectors = vectors[: len(old_chunks)]
        new_vectors = vectors[len(old_chunks) :]
        forward = max(
            1.0 - max(float(np.dot(new, old)) for old in old_vectors)
            for new in new_vectors
        )
        backward = max(
            1.0 - max(float(np.dot(new, old)) for new in new_vectors)
            for old in old_vectors
        )
        measured = max(forward, backward)
        logger.debug(
            "drift %.4f — chunks old %d · new %d "
            "(forward %.4f · backward %.4f)",
            measured,
            len(old_chunks),
            len(new_chunks),
            forward,
            backward,
        )
        return measured

    # ------------------------------------------------------------ 내부 — 검색

    @staticmethod
    def _joined(gist: str, body: str) -> str:
        """대면의 질의 = 요지 + 본문 — 짜임은 :func:`confrontation_query` 한 자리다."""
        return confrontation_query(gist, body)

    def _capped(self, query: str, notices: List[Notice]) -> str:
        if len(query) <= self._query_cap:
            return query
        logger.warning(
            "query capped — limit %d characters, received %d",
            self._query_cap,
            len(query),
        )
        notices.append(
            Notice(
                kind=NOTICE_QUERY_CAPPED,
                values={
                    "query_limit": self._query_cap,
                    "query_received_chars": len(query),
                },
            )
        )
        return query[: self._query_cap]

    def _fill_halt_notice(self, notices: List[Notice]) -> None:
        """색인 보강이 완주 못 했으면 **왜**를 고지로 싣는다(의 나머지 반).

        강등 라벨은 어휘 셋으로 닫혀 있어(``indexing``) «차는 중»과 «차다가
        멈췄다»를 구별하지 못한다 — 그 차이는 고지가 나른다. 라벨만 두면 아무도
        안 채우는 색인을 부르는 쪽이 «곧 차겠지»로 읽는다.
        """
        halted = self._indexer.fill_halt()
        if halted is None:
            return
        values: Dict[str, object] = {
            "fill_stop_reason_tag": halted,
            "boundary_no": self._indexer.covered_through(),
        }
        detail = self._indexer.fill_halt_detail()
        if detail:
            values["detail"] = detail
        notices.append(
            Notice(kind=NOTICE_INDEX_FILL_HALTED, values=values)
        )

    def _vector(
        self, query: str, rows: Dict[int, ItemRevision], breadth: ResultBreadth
    ) -> Tuple[Tuple[Tuple[int, bool], ...], int, Optional[EmbedderFailure]]:
        """벡터 몫 — (번호, 문턱아래) 열 · 문턱 위 건수 · 임베더가 답하지 못한 까닭(답했으면 ``None``).

        임베더의 죽음은 **삼키지 않는다**: 크게 로그하고 사실을 돌려주어 부르는
        쪽이 ``embedder_down`` 으로, 인증 거절이면 ``embedder_auth_failed`` 로 라벨한다. 잡는 것은 임베딩 실패와
        전송 실패뿐이고(``OSError`` 에 ``URLError`` 가 든다) 프로그래밍 오류는
        그대로 올린다 — 넓게 잡으면 버그가 «임베더 사망»으로 위장된다.
        """
        try:
            matches = self._indexer.search(query, breadth, set(rows))
        except (EmbeddingError, OSError) as failure:
            failed = EmbedderFailure.of(failure)
            logger.error(
                "%s — the whole vector share drops out "
                "(word matching answers instead): %s",
                failed.label,
                failure,
            )
            return (), 0, failed
        picked = tuple(
            (ItemCorpusIndexer.item_number_of(match), match.is_below_floor())
            for match in matches
        )
        above = sum(1 for _, below in picked if not below)
        return picked, above, None

    def _vector_hits(
        self,
        vector: Sequence[Tuple[int, bool]],
        rows: Dict[int, ItemRevision],
    ) -> Tuple[ConfrontationHit, ...]:
        """벡터 몫의 히트 — 번호 dedup, 모집단 밖 번호는 크게 로그하고 넘긴다."""
        hits: List[ConfrontationHit] = []
        taken: Set[int] = set()
        for item_no, below in vector:
            if item_no in taken:
                continue
            if item_no not in rows:
                # 색인이 모집단보다 넓다 — 철거가 안 돈 자리라 조용히 넘기지
                # 않는다(«읽기는 쓰기의 성공을 가정하지 않는다»).
                logger.error(
                    "index hit %d is not a searchable current node — "
                    "the index teardown did not run",
                    item_no,
                )
                continue
            hits.append(
                self._hit(
                    item_no,
                    rows,
                    VECTOR_BELOW_FLOOR_GROUND if below else VECTOR_GROUND,
                )
            )
            taken.add(item_no)
        return tuple(hits)

    # ------------------------------------------------------- 내부 — 낱말과 순위

    def _lexical(self) -> LexicalIndex:
        """낱말 색인 — 처음 부를 때 검색 가능 현행 전량으로 선다."""
        return self._indexer.lexical_index(
            lambda: {no: (row.gist, row.body) for no, row in self._corpus.rows(None).items()}
        )

    def _uncovered(self, rows: Dict[int, ItemRevision]) -> Set[int]:
        """모집단 가운데 벡터 색인에 아직 없는 번호들."""
        return set(rows) - self._indexer.indexed_items()

    @classmethod
    def _embedder_failure_notice(cls, failed: EmbedderFailure) -> Notice:
        if failed.label == EMBEDDER_AUTH_FAILED:
            return cls._lexical_fallback_notice(failed.label, detail=failed.detail)
        return cls._lexical_fallback_notice(failed.label)

    @staticmethod
    def _lexical_fallback_notice(reason: str, **said: str) -> Notice:
        return Notice(
            kind=NOTICE_LEXICAL_FALLBACK,
            values={
                "reason_tag": reason,
                # 사유마다 제 문면 — indexing은 임베더가 살아 있고 덮지 못한 번호만 낱말로 찾는다.
                "notice_text": text(f"notice.lexical_fallback.{reason}", **said),
                "severity_tag": SEVERITY_WARNING,
            },
        )

    def _fill_cosines(
        self, query: str, ordered: Sequence[int], cosine: Dict[int, float], rows: Dict[int, ItemRevision]
    ) -> None:
        """낱말 목록에서만 온 번호의 코사인을 같은 질의로 그 번호들에 한정해 얻는다."""
        missing = {no for no in ordered if no not in cosine}
        if not missing:
            return
        for match in self._indexer.search(query, ResultBreadth.top(len(missing)), missing):
            item_no = ItemCorpusIndexer.item_number_of(match)
            if item_no in rows and item_no not in cosine:
                cosine[item_no] = match.score()

    def _ranked(
        self,
        query: str,
        candidates: Sequence[int],
        rows: Dict[int, ItemRevision],
        counts: RetrieveCounts,
        notices: List[Notice],
        warnings: List[Notice],
    ) -> Tuple[List[int], bool, Optional[int]]:
        """순위의 갈래 — (낼 번호들, 리랭크했나, 리랭크 ms). 수가 고정이라 같은 수의 안내 갈래는 없다."""
        if len(candidates) <= 1:
            # 매길 것이 없다 — 후보가 출력 이하여도 둘 이상이면 리랭커가 차례를 정한다.
            return list(candidates), False, None
        reranker = self._reranker
        if reranker is None:
            reason, cause, host = RERANKER_NOT_CONFIGURED, "no reranker was given to this store", ""
        else:
            started = time.monotonic()
            try:
                scores = reranker.rerank(query, [confrontation_query(rows[no].gist, rows[no].body) for no in candidates])
            except RerankerNotConfigured as failure:
                reason, cause = RERANKER_NOT_CONFIGURED, str(failure)
            except RerankerUnreachable as failure:
                reason, cause = RERANKER_UNREACHABLE, str(failure)
            except RerankerAuthError as failure:
                reason, cause = RERANKER_AUTH_FAILED, str(failure)
            except RerankerFault as failure:
                reason, cause = RERANKER_FAULT, str(failure)
            else:
                elapsed = int((time.monotonic() - started) * 1000)
                return rerank_order(candidates, scores)[: counts.output], True, elapsed
        if reranker is not None:
            host = reranker.host()
        logger.error("retrieve ranked without the reranker (%s) — host %r: %s", reason, host, cause)
        said = text("notice.reranker_unavailable", reason_tag=reason)
        if reason == RERANKER_AUTH_FAILED:
            # 고칠 자리가 설정이다 — 원인 글이 그 자리와 키를 말한다(API 키의 값은 싣지 않는다).
            said = f"{said} {cause}"
        warnings.append(
            Notice(
                kind=NOTICE_RERANKER_UNAVAILABLE,
                values={
                    "reason_tag": reason,
                    "notice_text": said,
                    "severity_tag": SEVERITY_WARNING,
                },
            )
        )
        return list(candidates[: counts.output]), False, None

    def _retrieve_reading(
        self,
        hits: Sequence[ConfrontationHit],
        rows: Dict[int, ItemRevision],
        scope: Optional[ScopeFilter],
        newest: int,
        degradation: Optional[str],
        notices: Sequence[Notice],
        *,
        candidate_count: int,
        lexical_fused: bool,
        reranked: bool,
        rerank_ms: Optional[int],
        above: int = 0,
    ) -> CorpusReading:
        reading = CorpusReading(
            hits=tuple(hits),
            scope=Scope() if scope is None else scope.scope(),
            population=len(rows),
            above_threshold=above,
            indexed_boundary=self._indexer.covered_through(),
            newest_number=newest,
            degradation=degradation,
            notices=tuple(notices),
            candidate_count=candidate_count,
            lexical_fused=lexical_fused,
            reranked=reranked,
            rerank_ms=rerank_ms,
        )
        logger.info(
            "retrieve — population %d · candidates %d · lexical fused %s · reranked %s%s · hits %d · degradation %r",
            reading.population,
            candidate_count,
            lexical_fused,
            reranked,
            f" in {rerank_ms} ms" if rerank_ms is not None else "",
            len(hits),
            degradation,
        )
        return reading

    def _hit(
        self, item_no: int, rows: Dict[int, ItemRevision], ground: str
    ) -> ConfrontationHit:
        current = rows[item_no]
        return ConfrontationHit(
            item_no=item_no,
            gist=current.gist,
            # 발췌 상한은 §13.1의 잔여 자리표라 여기서 자르지 않는다 — 절단은
            # 금지이고 예산은 표면(Companion)의 몫이다.
            excerpt=current.body,
            stage_tag=self._projection.stage_tag_of(item_no),
            current_parent=self._projection.current_parent_of(item_no),
            similarity_ground=ground,
        )

    def _degradation(
        self, population: int, newest: int, failed: Optional[EmbedderFailure]
    ) -> Optional[str]:
        """강등 넷 — 뭉치지 않는다. 라벨은 **색인 몫**으로 좁혀 말한다.

        «차는 중»의 판정 축은 둘이고 **어느 하나라도 참이면** 라벨한다: 번호 축
        (경계 N이 최신 M에 못 미친다 — probe의 N/M 비교)과 건수 축(든 것이
        모집단보다 적다). 경계는 넘치는 쪽에서만 신뢰되므로, 덜 찼는데 «다 찼다»로
        말하는 쪽으로는 틀리지 않게 한다.
        """
        if failed is not None:
            return failed.label
        if population == 0:
            return None  # 색인할 것이 애초에 없다 — 강등이 아니다.
        if self._indexer.covered() == 0:
            return UNINDEXED
        if (
            self._indexer.covered_through() < newest
            or self._indexer.covered() < population
        ):
            return INDEXING
        return None

    def _chain_notice(
        self, parent_ref: Optional[int]
    ) -> Tuple[Notice, ...]:
        """상위 후보의 사슬 위치(«사슬») — 조상 열은 간선 조회다.

        ★**걸음을 문자열로 잇지 않는다**: 옛 고지는 «12 > 40 > 91»
        한 줄이었고 받는 쪽이 그것을 다시 쪼개야 했다. 여기 서는 것은 뿌리에서
        그 부모까지의 번호 열 그대로다.
        """
        if parent_ref is None:
            return ()
        chain = self._edges.ancestors_current(parent_ref)
        walk = [*reversed(chain), parent_ref]
        return (
            Notice(
                kind=NOTICE_PARENT_CHAIN, values={"parent_chain": walk}
            ),
        )

    # ------------------------------------------------------------ 내부 — 표류

    @staticmethod
    def _drift_chunks(body: str) -> List[str]:
        """고정창 슬라이서 — 측정 무대(`chunk_drift.py`)와 **같은 셈**.

        마지막 창은 끝에 닿으면 거기서 멈추므로 겹침이 180자보다 커질 수 있다 —
        그것까지 같아야 문턱 0.20이 재현된다.
        """
        if len(body) <= DRIFT_WINDOW:
            return [body] if body else []
        pieces: List[str] = []
        start = 0
        while start < len(body):
            pieces.append(body[start : start + DRIFT_WINDOW])
            if start + DRIFT_WINDOW >= len(body):
                break
            start += _DRIFT_STEP
        return pieces

    def _unit_vectors(self, texts: List[str]) -> List[_Vector]:
        """임베드 → L2 정규화. 코사인이 내적 하나가 되게(계승 스토어와 같은 셈)."""
        # 표류의 두 쪽은 같은 문서 프롬프트로 싼다 — 같은 꼴끼리 재야 문턱이 뜻을 가진다.
        vectors = self._embedder.embed([document_embedding_text("", text) for text in texts])
        if len(vectors) != len(texts):
            raise EmbeddingError(
                f"drift: {len(texts)} chunks were sent and "
                f"{len(vectors)} vectors came back"
            )
        units: List[np.typing.NDArray[np.float64]] = []
        for vector in vectors:
            array = np.asarray(vector, dtype=np.float64)
            norm = float(np.linalg.norm(array))
            if norm == 0.0:
                raise EmbeddingError(
                    "drift: a zero vector (collapsed embedding)"
                )
            units.append(array / norm)
        return units
