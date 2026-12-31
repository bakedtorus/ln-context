"""CorpusReading — 검색 한 번의 결과와 **경계의 진술** (6~7항).

대면과 질의 recall이 같은 한 벌을 쓰므로(Confrontation) 그 한 벌이
돌려주는 것도 하나다. :class:`~lncontext.body.confrontation_result.
ConfrontationResult` 는 **쓰기 층이 보는 얼굴**(제시 집합이 그대로 사건이 된다)
이고, 이 객체는 그 위에 읽기 층이 필요로 하는 **계수와 강등 라벨**을 더한 얼굴이다
— :meth:`as_result` 로 언제든 쓰기 층의 얼굴이 된다.

★**0건은 거절이 아니라 경계의 진술이다**. 진술의 재료는 검색 중에만 나오는
계수들이다: 모집단 **P** · 문턱 위 **A** · 색인 경계 **N**. 축어 몫은 걷혔다.
retrieve의 한 판은 후보 수 · 낱말 섞음 · 리랭크 여부를 더 싣는다. 그리고 **P=0(볼 것이 0)과 «P건 훑고 0»(본 것이 0)을
구별**하고 모집단 정의를 공개한다 — «물러난 항목은 이 창에 없다».

문장 골격 셋(무엇이 0인가 · 어디까지 봤나 · 전부가 아니다)은 계승 A9
(``management_finding`` 의 경계 진술)의 뼈대 그대로다.

★**강등 넷은 뭉치지 않는다**: 색인이 비었으면 ``unindexed`` · 차는 중이면
``indexing`` · 임베더가 죽었으면 ``embedder_down`` · 임베딩 서버가
인증을 거절했으면 ``embedder_auth_failed``. 라벨은 **색인 몫으로 좁혀**
말한다 — 임베더가 답하지 못하거나 색인이 차는 동안은 낱말(BM25)이 답한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.notice import Notice
from lncontext.body.search_scope import Scope
from lncontext.interface_text import (
    INCOMPLETE_INDEX_BEHIND_NEWEST,
    INCOMPLETE_SCOPE,
)

# 강등 어휘 넷 — 서버의 장애(embedder_down)와 인증 거절(embedder_auth_failed)은 고칠 자리가 다르다.
UNINDEXED = "unindexed"
INDEXING = "indexing"
EMBEDDER_DOWN = "embedder_down"
EMBEDDER_AUTH_FAILED = "embedder_auth_failed"
DEGRADATIONS: Tuple[str, ...] = (UNINDEXED, INDEXING, EMBEDDER_DOWN, EMBEDDER_AUTH_FAILED)


@dataclass(frozen=True)
class CorpusReading:
    """히트 + «어디까지 봐서 얻었는가»의 계수들 + 강등 라벨."""

    hits: Tuple[ConfrontationHit, ...]
    scope: Scope = field(default_factory=Scope)
    population: int = 0
    above_threshold: int = 0
    indexed_boundary: int = 0
    newest_number: int = 0
    degradation: Optional[str] = None
    notices: Tuple[Notice, ...] = field(default_factory=tuple)
    # retrieve의 한 판만 싣는다 — 대면의 한 판은 None이라 경계에 칸이 서지 않는다.
    # candidate_count는 문턱 뒤 후보 수, rerank_ms는 리랭크했을 때만 선다.
    candidate_count: Optional[int] = None
    lexical_fused: bool = False
    reranked: bool = False
    rerank_ms: Optional[int] = None

    def __post_init__(self) -> None:
        degraded = self.degradation
        if degraded is not None and degraded not in DEGRADATIONS:
            raise ValueError(
                "degradation outside the vocabulary: "
                f"{self.degradation!r} — allowed: {DEGRADATIONS}. "
                "Folding the reasons into one label loses "
                "which one it was."
            )

    def numbers(self) -> Tuple[int, ...]:
        """제시 번호 집합 — 순서 보존·중복 접기(저장 필수분)."""
        seen: list[int] = []
        for hit in self.hits:
            if hit.item_no not in seen:
                seen.append(hit.item_no)
        return tuple(seen)

    def boundary(self) -> Dict[str, Any]:
        """경계의 **값들** — 무엇이 0인가 · 어디까지 봤나 · 전부가 아니다.

        ★**문장이 아니라 칸이다**: 옛 진술은 이 값들을 라벨과
        구분자로 이어 붙인 한 줄이었고, 받는 쪽이 모집단이나 색인 경계를
        되읽으려면 그 줄을 파싱해야 했다. 계수의 뜻(«모집단이란 무엇인가» ·
        «축어 통과란 무엇인가»)은 부를 때마다 같은 말이라 도구 설명이 나른다.

        ★**히트 건수를 세지 않는다**: 목록의 길이와 제시 번호의 길이가 이미
        두 번 답한다. 0건일 때의 두 사유(볼 것이 0 ⊥ 훑었는데 0)는
        ``population`` 이 갈라 준다 — 그것이 이 칸이 존재하는 이유다.
        """
        incomplete = self.incomplete_parts()
        boundary: Dict[str, Any] = {
            "population": self.population,
            "above_threshold_count": self.above_threshold,
            "index_reach_no": self.indexed_boundary,
            "newest_no": self.newest_number,
            "is_everything_flag": not incomplete,
            "incomplete_parts": list(incomplete),
        }
        if self.candidate_count is not None:
            boundary["candidate_count"] = self.candidate_count
            boundary["lexical_fused_flag"] = self.lexical_fused
            boundary["reranked_flag"] = self.reranked
            if self.rerank_ms is not None:
                boundary["rerank_ms"] = self.rerank_ms
        scope = self.scope.as_dict()
        if scope:
            boundary["scope"] = scope
        if self.degradation is not None:
            boundary["degradation"] = self.degradation
        return boundary

    def incomplete_parts(self) -> Tuple[str, ...]:
        """«전부가 아니다»의 사유들 — **이번에만 참인 것**만 든다.

        언제나 참인 두 줄(물러난 항목·삭제된 잎은 이 창에 없다)은 도구 설명이
        나르므로, 여기 남는 것은 스코프가 실제로 걸렸을 때와 색인이 최신까지 안
        찼을 때뿐이다.
        """
        parts: list[str] = []
        if not self.scope.is_open():
            parts.append(INCOMPLETE_SCOPE)
        if self.indexed_boundary < self.newest_number:
            parts.append(INCOMPLETE_INDEX_BEHIND_NEWEST)
        return tuple(parts)

    def as_result(self) -> ConfrontationResult:
        """쓰기 층(예약·등록)이 보는 얼굴 — 제시 집합이 그대로 사건이 된다."""
        return ConfrontationResult(
            hits=self.hits,
            scope=self.scope,
            above_threshold=self.above_threshold,
            boundary=self.boundary(),
            notices=self.notices,
        )
