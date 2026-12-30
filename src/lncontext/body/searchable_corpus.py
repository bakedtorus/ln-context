"""SearchableCorpus — «검색 가능 현행» 계산 뷰.

정본 §2.1: **검색 가능 현행 = 현행 ∧ ¬물러남**. 그리고 «물러남은 저장 칸이 아니라
대체 간선의 존재에서 **계산되는 뷰**다 — 축어 창구·벡터 색인·모집단 계수·대면이
이 한 조건으로 정렬된다».

★**왜 이 객체가 따로 서는가**(괄호): 낱말(BM25) 몫은 벡터 색인 **밖**의 글에서도
답한다. 그래서 색인 철거만으로는 물러남 배제가 완성되지 않는다 —
이 뷰가 그 나머지 절반이다. 색인이 아직 안 찬 콜드 상태에서도, 낱말 몫이 창을
메울 때 물러난 몸체를 정본으로 내밀지 않는 것이 이 한 자리에 걸려 있다.

★**저장 표식을 만들지 않는다**(«저장은 사건, 상태는 계산»). probe 03-13은 저장
칸(«검색 가능» 열)을 추천했지만 검수에서 **계산 뷰로 닫혔다**(05) — 표식을
저장하면 재판단을 막는다. 그 대가로 검색의 모집단 계수가 매번 후계 간선을
조회한다(probe가 예고한 비용). 병목은 **실측된 뒤에** 다룬다.

★**모집단에 프로젝트 루트는 없다**(«표면에서는 숨긴다») — 열거를 루트의
현재-축 후손으로 시작하므로 루트 자신이 구조적으로 빠지고, :meth:`is_searchable`
도 같은 답을 준다(세 창구의 답이 갈리지 않게).

★**커밋하지 않는다·쓰지 않는다** — 조회만 한다. sqlite는 thread-affine이라 이
뷰는 자기를 만든 연결의 스레드에서만 돈다(대면용 한 벌 ⊥ 읽기용 한 벌 — 배선은
2c-3의 몫).
"""

from __future__ import annotations

import logging
from typing import Dict, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.item_revision import ItemRevision
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.scope_filter import ScopeFilter

logger = logging.getLogger(__name__)


class SearchableCorpus:
    """검색 창구 셋(축어·벡터·계수)이 공유하는 한 모집단."""

    def __init__(self, ctx: BodyContext) -> None:
        self._items = ctx.items()
        self._edges = ctx.edges()
        self._projection = ctx.projection()

    # ------------------------------------------------------------------ 조회

    def rows(
        self, scope: Optional[ScopeFilter] = None
    ) -> Dict[int, ItemRevision]:
        """번호 → 현행 판(요지·본문이 그 판에 실려 있다) — 검색 가능한 것만.

        *scope* 가 있으면 **prefilter**로 적용된다 — 폭 정책의 «문턱 통과
        수»가 이 사전에 든 것만 세도록.

        열거는 **간선 조회**다: 프로젝트 루트의 현재-축 후손 전량이 곧 실재하는
        항목 전량이다(등록은 언제나 파생 간선을 함께 눕히므로). 번호 구간을
        훑지 않는 이유는 — 번호는 무의미한 단조 정체성이고 취소·만료가 구멍을
        낸다.
        """
        allowed = self._chain_scope(scope)
        found: Dict[int, ItemRevision] = {}
        for item_no in self._edges.descendants_current(ROOT_ITEM_NO):
            if allowed is not None and item_no not in allowed:
                continue
            current = self._items.current(item_no)
            if current is None:  # 삭제됨 — 현행 창구에 없다.
                continue
            if self._projection.successor_of(item_no) is not None:
                continue  # 물러남 — 후계가 그 자리의 정본이다.
            if scope is not None and not scope.admits_time(
                current.captured_at
            ):
                continue
            if scope is not None and not scope.admits_tag(
                self._projection.stage_tag_of(item_no)
            ):
                continue
            found[item_no] = current
        return found

    def population(self, scope: Optional[ScopeFilter] = None) -> int:
        """모집단 계수 P — «볼 것이 몇이었나»(경계의 진술의 첫 재료).

        P=0(볼 것이 0)과 «P건 훑고 0»(본 것이 0)의 구별이 이 수에 걸려 있다.
        """
        return len(self.rows(scope))

    def numbers(self, scope: Optional[ScopeFilter] = None) -> Tuple[int, ...]:
        """검색 가능 현행의 번호들(번호순) — 색인 채우기·제외 집합의 재료."""
        return tuple(sorted(self.rows(scope)))

    def is_searchable(self, item_no: int) -> bool:
        """그 번호가 검색 가능 현행인가 — 현행 ∧ ¬물러남 ∧ ¬루트.

        루트를 빼는 것은 술어의 예외가 아니라 **모집단 정의**다(표면에서
        숨긴다) — :meth:`rows` 의 열거와 같은 답이어야 세 창구가 갈리지 않는다.
        """
        if item_no == ROOT_ITEM_NO:
            return False
        if self._items.current(item_no) is None:
            return False
        return self._projection.successor_of(item_no) is None

    def row(self, item_no: int) -> Optional[ItemRevision]:
        """그 번호의 현행 판 — 검색 가능 현행이 아니면 ``None``. :meth:`rows` 의 한 칸이고 모집단을 훑지 않는다."""
        return self._items.current(item_no) if self.is_searchable(item_no) else None

    def withdrawn_of(self, item_no: int) -> Optional[int]:
        """물러났다면 그 후계 번호 — 경계의 진술·표면 표식이 읽는 자리.

        :meth:`is_searchable` 이 거짓일 때 «왜»를 말하려면 삭제와 물러남을
        구별해야 한다 — 뭉치면 «검색되지 않음»이 «없음»으로 읽힌다(의 목적).
        """
        return self._projection.successor_of(item_no)

    # ------------------------------------------------------------------ 내부

    def _chain_scope(
        self, scope: Optional[ScopeFilter]
    ) -> Optional[frozenset[int]]:
        """사슬 축(«N 아래»)을 현재-부모 축 서브트리로 푼다 — 간선 조회."""
        if scope is None or scope.under() is None:
            return None
        origin = scope.under()
        assert origin is not None
        subtree = frozenset(self._edges.descendants_current(origin))
        logger.debug(
            "chain scope — root %d has %d nodes under it",
            origin,
            len(subtree),
        )
        return subtree
