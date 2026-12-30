"""WriterBoundConfrontation — 대면 한 벌을 **라이터 스레드에** 묶는다.

sqlite는 연결이 스레드에 묶인다(thread-affine). 그런데 정본은 두 가지를 함께
요구한다:

- **대면은 op 안에서** 돈다 — 예약·등록은 큐를 지나므로 그 검색은 **라이터
  스레드**의 연결로 가야 한다.
- **임베더·색인은 한 벌**이어야 한다(A1 «조립 유일 자리») — 두 벌이면 벡터 공간과
  캐시 세대가 갈라진다.

:mod:`~lncontext.body.corpus_assembly` 도크가 그 해를 적어 뒀다: «색인은 한 벌·
프로세스 공유이고, ``SearchableCorpus`` 와 ``CorpusConfrontation`` 은 **연결마다
한 벌**이다 — 즉 쓰기 스레드의 대면용 한 벌 ⊥ 읽기 연결의 recall용 한 벌이 같은
색인을 공유한다».

문제는 **쓰기 스레드의 그 한 벌을 누가 만드나**였다. 라이터의 :class:`BodyContext`
는 라이터 스레드 안에서 팩토리가 만들고 밖으로 나오지 않는다(그것이 단일 소유의
뜻이다). 그래서 이 객체가 :class:`~lncontext.body.confrontation_seam.Confrontation`
의 얼굴을 하고 op의 생성자에 실려 들어가되, 실제 한 벌은 **팩토리가 그 스레드에서**
:meth:`bind` 로 채운다. op이 ``search`` 를 부르는 시점은 언제나 ``apply`` 안이므로
(라이터 스레드), 그때는 이미 묶여 있다.

★**안 묶인 채로 불리면 loud**다 — 조립 순서가 깨졌다는 뜻이고, 그때 읽기 연결의
한 벌로 조용히 대신하면 다른 스레드의 연결을 만지게 된다(그 실패는 훨씬 뒤에,
훨씬 이상한 얼굴로 나온다).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from functools import partial
from typing import Callable, Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.confrontation import CorpusConfrontation
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.stage_work import StageWork
from lncontext.body.role_table import UNDECLARED, RoleSet
from lncontext.body.staged_confrontation import StagedConfrontation
from lncontext.body.confrontation_plan import plan_for
from lncontext.body.layered_confrontation import LayeredConfrontation
from lncontext.body.tree_confrontation import TreeConfrontation
from lncontext.body.tree_neighbourhood import TreeNeighbourhood
from lnsealedrecord.result_breadth import ResultBreadth
from lncontext.search.text_embedder import TextEmbedder

logger = logging.getLogger(__name__)


class WriterBoundConfrontation:
    """op에 실려 가는 대면 seam — 실체는 라이터 스레드에서 채워진다."""

    def __init__(
        self,
        indexer: ItemCorpusIndexer,
        embedder: TextEmbedder,
        # The breadth of one confrontation, read each time it is called.
        breadth: Callable[[], ResultBreadth],
        query_chars_cap: int,
    ) -> None:
        self._indexer = indexer
        self._embedder = embedder
        self._breadth = breadth
        self._query_chars_cap = query_chars_cap
        self._lock = threading.Lock()
        self._bound: Optional[StagedConfrontation] = None

    def bind(self, ctx: BodyContext) -> None:
        """라이터 스레드의 컨텍스트로 한 벌을 세운다(팩토리가 부른다)."""
        similarity = CorpusConfrontation(
            ctx,
            self._indexer,
            self._embedder,
            self._breadth,
            query_chars_cap=self._query_chars_cap,
        )
        # 결론 stage는 트리 안 대면이다 — 고르는 seam이 stage로 가른다.
        process = ctx.process_definition()
        read_row = ctx.tree_state().row_of
        staged = StagedConfrontation(
            similarity,
            TreeConfrontation(ctx),
            lambda: StageWork(process).conclusion_stages(),
            # 닫힘 표시 — 라이터 스레드의 파생 상태 표를 읽는다.
            read_row=read_row,
            # 계층 대면 — 계획이 있는 초안 stage의 위·옆·유사도 칸.
            layered=LayeredConfrontation(
                partial(plan_for, process),
                TreeNeighbourhood(ctx),
                similarity,
                read_row,
            ),
        )
        with self._lock:
            self._bound = staged
        logger.debug("the confrontation set is bound to the writer thread")

    def search(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
        roles: RoleSet = UNDECLARED,
    ) -> ConfrontationResult:
        """예약·등록의 대면 — 반드시 라이터 스레드에서 불린다(op의 ``apply``)."""
        with self._lock:
            bound = self._bound
        if bound is None:
            raise RuntimeError(
                "the confrontation set is not bound to the writer thread "
                "yet: the assembly order is broken. Call bind() from the "
                "writer thread before any op searches; substituting the "
                "read connection's set would touch another thread's sqlite "
                "connection"
            )
        return bound.search(gist, body, stage_tag, parent_ref, roles)

    def within(self, roles: RoleSet) -> "RoleScopedConfrontation":
        """한 호출자의 역할로 좁힌 대면 — op은 좁힘을 모르고 같은 seam 으로 부른다."""
        return RoleScopedConfrontation(self, roles)


@dataclass(frozen=True)
class RoleScopedConfrontation:
    """호출 하나가 쥔 역할의 대면 stage 로 좁힌 대면."""

    bound: WriterBoundConfrontation
    roles: RoleSet

    def search(
        self, gist: str, body: str, stage_tag: str, parent_ref: Optional[int],
    ) -> ConfrontationResult:
        return self.bound.search(gist, body, stage_tag, parent_ref, self.roles)
