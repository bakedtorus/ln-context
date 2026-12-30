"""대체의 쓰기 한 벌 — 대체 간선 · 승격 · 자식 이행 · 색인 철거 · 사슬 되세우기.

부르는 문이 둘이다. 이미 선 잎을 후계로 물리는 대체 문(:mod:`~lncontext.body.supersede_op`)과,
초안이 밝힌 대체를 reflection 근거로 같은 트랜잭션에서 물리는 확정(:mod:`~lncontext.body.
register_op`)이다. 같은 관계를 두 문이 다른 쓰기로 눕히지 않도록 쓰기는
이 한 자리에 둔다. 판정은 여기 없다 — 부르는 쪽이 이미 검증을 지났다.

모듈 경계: 함수 하나가 BodyContext와 색인 seam과 번호들을 명시 인자로 받는다. 트랜잭션의
시작·끝(폼 확정·롤백)은 부르는 op이 진다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Sequence

from lncontext.body.body_context import BodyContext
from lncontext.body.corpus_seam import CorpusIndexer
from lncontext.body.write_thresholds import MIGRATION_NOTICE_THRESHOLD
from lncontext.interface_text import PARALLEL_SUPERSEDES

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SupersessionWrite:
    """대체 쓰기 한 벌의 결과 — 옮긴 자식 수와, 대상 아래 남긴 근거 가지.

    *kept_child_no* 는 대상의 현행 자식 가운데 근거 node의 조상이거나 근거 자신인
    것이다. 그 가지는 «왜 물러났는가»의 기록이라 후계로 옮기지 않고 대상
    아래 남는다. 근거가 대상 아래에 없으면(가벼운 길·옛 기록) ``None`` 이다.
    """

    migrated_children: int
    kept_child_no: Optional[int] = None


def kept_child_of(
    children: Sequence[int], knot_no: int, knot_ancestors: Sequence[int]
) -> Optional[int]:
    """대상의 현행 자식 가운데 근거 가지의 뿌리 — 근거 자신이거나 근거의 조상.

    순수 함수다. 현재 축은 나무이므로 근거에서 올라가는 조상 사슬은 대상의 자식을
    많아야 하나 지난다. 둘 이상이 잡히면 저장 위배라 loud 로그를 남기고 첫째를 쓴다.
    """
    lineage = {int(knot_no), *(int(number) for number in knot_ancestors)}
    found = [child for child in children if child in lineage]
    if len(found) > 1:
        logger.error(
            "structural violation — reason node %d has more than one ancestor "
            "among the target's children: %s",
            knot_no,
            found,
        )
    return found[0] if found else None


def write_supersession(
    body_ctx: BodyContext,
    corpus: CorpusIndexer,
    target_no: int,
    successor_no: int,
    knot_no: int,
    now: float,
) -> SupersessionWrite:
    """대상을 후계로 물리는 쓰기 전량 — 옮긴 자식 수와 남긴 가지를 돌려준다.

    색인 철거는 이행과 같은 트랜잭션이다 — 비동기면 후계와 구 노드가 함께 검색되는 창이 생긴다. 사슬은 두 끝을
    되세운다 — 대상은 물러났고 후계는 자식을 받았다.

    근거를 품은 가지(:func:`kept_child_of`)는 옮기지 않는다. 그
    가지는 대상의 이행 기록이고, 그 아래 integration은 리뷰어의 대기로 남아 이행 자체의
    타당성을 리뷰받는다.
    """
    edges = body_ctx.edges()
    # 근거 가지는 재검토 사슬이다 — 모든 chain 이 같은 규칙을 쓴다.
    kept = kept_child_of(
        edges.children_current(target_no),
        knot_no,
        edges.ancestors_current(knot_no),
    )
    edges.add_parallel(
        from_no=successor_no,
        to_no=target_no,
        attr=PARALLEL_SUPERSEDES,
        ground_knot=knot_no,
        at=now,
    )
    migrated = _migrate(body_ctx, target_no, successor_no, now, kept)
    corpus.retract(target_no)
    body_ctx.tree_state().refresh_chains([target_no, successor_no])
    _announce_migration(migrated)
    if kept is not None:
        logger.info(
            "supersession kept the reason branch %d under retired node %d "
            "(reason %d) as the record of the replacement",
            kept,
            target_no,
            knot_no,
        )
    return SupersessionWrite(migrated_children=migrated, kept_child_no=kept)


def _migrate(
    body_ctx: BodyContext,
    target_no: int,
    successor_no: int,
    now: float,
    kept_child_no: Optional[int] = None,
) -> int:
    """대상의 현행 자식을 후계 아래로 — **옮길 자식이 없으면 부르지 않는다**.

    :meth:`~lncontext.body.edge_store.EdgeStore.migrate_children` 은 자식이
    0이어도 무해하지만, 그 호출을 조건 없이 두면 «옮길 것이 없었다»는 사실이
    로그와 사건 열에서 «0건 옮겼다»로 읽힌다. 여기서 갈라 두는 편이 정직하다.
    근거 가지(*kept_child_no*)는 옮기는 대상에서 뺀다.
    """
    edges = body_ctx.edges()
    movable = [
        child
        for child in edges.children_current(target_no)
        if child != kept_child_no
    ]
    if not movable:
        return 0
    return edges.migrate_children(
        old_parent=target_no,
        new_parent=successor_no,
        ground_from=successor_no,
        ground_to=target_no,
        at=now,
        except_nos=() if kept_child_no is None else (kept_child_no,),
    )


def _announce_migration(migrated: int) -> None:
    """고지 문턱(10) 이상의 재배선은 **로그**로 크게 뜬다(마지막).

    응답에는 계수 하나만 실린다 — 문장은 그 계수를 되풀이한
    것이었고, 큰 재배선을 우리가 알아채야 하는 자리는 로그다.
    """
    if migrated < MIGRATION_NOTICE_THRESHOLD:
        return
    logger.warning(
        "supersession migrated %d children — over the notice threshold "
        "of %d, so it is worth checking where the branch landed",
        migrated,
        MIGRATION_NOTICE_THRESHOLD,
    )


__all__ = [
    "SupersessionWrite",
    "kept_child_of",
    "write_supersession",
]
