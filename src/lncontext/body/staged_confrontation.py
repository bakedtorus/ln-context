"""StagedConfrontation — 초안 대면을 쓰는 stage의 성격으로 고르는 seam.

결론 stage(:meth:`~lncontext.body.stage_work.StageWork.conclusion_stages` — 기본
사슬의 integration·reflection)는 트리 대면을, 그 밖의 stage는 유사도 대면을 부른다.
초안을 여는 :class:`~lncontext.body.reserve_op.ReserveOp` 과 확정의 표류 재대면
(:class:`~lncontext.body.register_op.RegisterOp`)이 같은 Confrontation을 지나므로
둘이 같은 갈래를 탄다.

이 seam은 두 대면을 인자로 받기만 하고 어느 쪽의 안도 모른다 — 트리 대면을 빼면
결론 stage도 유사도로 돌던 지금 꼴로 돌아간다(모듈 경계).
"""

from __future__ import annotations

import logging
from functools import partial
from typing import Callable, Iterable, Optional, Protocol

from lncontext.body.closing_mark import RowReader, indexed_chain, marked
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.confrontation_seam import Confrontation
from lncontext.body.layered_confrontation import LayeredConfrontation, ScopedSearch
from lncontext.body.role_table import UNDECLARED, RoleSet

logger = logging.getLogger(__name__)


class SimilarityConfrontation(Confrontation, ScopedSearch, Protocol):
    """유사도 대면 — 전부를 보는 것과 stage 로 좁혀 보는 것."""


class StagedConfrontation:
    """stage가 결론이면 트리 대면, 아니면 유사도 대면."""

    def __init__(
        self,
        similarity: SimilarityConfrontation,
        tree: Confrontation,
        conclusion_stages: Callable[[], Iterable[str]],
        read_row: Optional[RowReader] = None,
        layered: Optional[LayeredConfrontation] = None,
    ) -> None:
        """*read_row* 는 파생 상태 표의 행 조회다 — 있으면 출구에서 히트마다 상태와 닫힘 근거를
        붙이고 parent_chain을 node 인덱스로 바꾼다. 없으면 지금 꼴 그대로다."""
        self._similarity = similarity
        self._tree = tree
        # 결론 stage 는 지금 판의 것이다 — 초안마다 묻는다.
        self._conclusions = conclusion_stages
        self._read_row = read_row
        # 계층 대면 — 계획이 있는 초안 stage만 이리 간다. 없으면 지금 꼴이다.
        self._layered = layered

    def search(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
        roles: RoleSet = UNDECLARED,
    ) -> ConfrontationResult:
        """*roles* 는 초안을 여는 호출자의 역할이다 — 유사도 대면을 그 대면 stage 로 좁힌다."""
        if stage_tag in tuple(self._conclusions()):
            logger.debug("draft confrontation for %r runs inside its tree", stage_tag)
            result = self._tree.search(gist, body, stage_tag, parent_ref)
        elif self._layered is not None and self._layered.covers(stage_tag):
            result = self._layered.search(gist, body, stage_tag, parent_ref, roles)
        elif roles.is_declared():
            result = self._similarity.search_in(
                gist, body, stage_tag, parent_ref, roles.confronts, roles.role_ids
            )
        else:
            result = self._similarity.search(gist, body, stage_tag, parent_ref)
        if self._read_row is None:
            return result
        marked_result = result.with_marked_hits(partial(marked, self._read_row))
        # parent_chain의 번호도 같은 상태로 node 인덱스가 된다.
        return marked_result.with_boundary(
            marked_result.boundary, indexed_chain(self._read_row, marked_result.notices)
        )
