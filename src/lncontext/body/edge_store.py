"""EdgeStore — 간선 세 종류·related 연결과 대체 이행.

파생·인용·병립이 여기 살고, 대면의 related 답이 남긴 연결도 제 표에서
여기로 읽고 쓴다. 인용을 읽는 메서드(:meth:`citations_from`·:meth:`citations_to`)는 근거
인용만 내고, related 연결은 :meth:`related_of`·:meth:`related_links_of` 가 방향 없이 낸다.
 대체 이행(자식 자동 재배선)도 여기서 돈다 — 이행은
간선 하나를 고치는 일이 아니라 «구 부모의 현재-자식 전부 + 자식마다의 사건»이라
한 자리에 두지 않으면 반쪽만 도는 벌이 생긴다.

★**번호로 구조를 추론하지 않는다**. 대체 이행은 현재-부모 축에서 «부모 번호 <
자식 번호»를 실제로 깨므로, 조상·후손은 언제나 간선 조회이고 재귀의 종료는 번호
대소가 아니라 **방문 집합**이 준다(아래 두 CTE — 후손은 ``UNION`` 의 중복 제거,
조상은 경로 멤버십). 그리고 읽기는 쓰기 검증의 성공을 가정하지 않으므로,
현재-축 순환을 만나면 조용히 건너뛰지 않고 loud error 로그를 남기고 관측된
그대로 돌려준다.

★**커밋하지 않는다** — 트랜잭션 경계는 op(2b)의 몫이다(«같은 트랜잭션에서»).
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Any, Dict, Optional, Sequence, Set, Tuple

from lncontext.body.citation_edge import CitationEdge
from lncontext.body.derivation_pair import DerivationPair
from lncontext.body.link_neighbours import LinkNeighbours
from lncontext.body.migration_event import (
    CAUSE_RELOCATION,
    CAUSE_SUPERSESSION,
    MigrationEvent,
)
from lncontext.body.parallel_edge import ParallelEdge
from lncontext.body.related_link import RelatedLink
from lncontext.body.related_link_split import RELATED_LINK_TABLE
from lncontext.body.period_clause import period_clause
from lncontext.body.schema import PARALLEL_ATTRIBUTES
from lncontext.interface_text import (
    PARALLEL_COMPLEMENTS,
    PARALLEL_SUPERSEDES,
)

logger = logging.getLogger(__name__)

_PARALLEL_COLUMNS = "from_no, to_no, attr, ground_knot, at"
_CITATION_COLUMNS = "from_no, to_no, target_ordinal, at"
_MIGRATION_COLUMNS = (
    "seq, child_no, old_parent, new_parent, cause, ground_from, ground_to,"
    " reason, at"
)

_DESCENDANTS_SQL = """
WITH RECURSIVE descendant(item_no) AS (
    SELECT item_no FROM derivation WHERE current_parent = ?
    UNION
    SELECT d.item_no FROM derivation d
      JOIN descendant s ON d.current_parent = s.item_no
)
SELECT item_no FROM descendant ORDER BY item_no
"""

_ANCESTORS_SQL = """
WITH RECURSIVE ancestor(item_no, depth, path) AS (
    SELECT current_parent, 1, ',' || current_parent || ','
      FROM derivation WHERE item_no = ?
    UNION ALL
    SELECT d.current_parent, a.depth + 1, a.path || d.current_parent || ','
      FROM derivation d JOIN ancestor a ON d.item_no = a.item_no
     WHERE instr(a.path, ',' || d.current_parent || ',') = 0
)
SELECT item_no FROM ancestor ORDER BY depth
"""


class EdgeStore:
    """간선의 append·조회와 대체 이행. 성립 조건 판정은 WriteValidator의 몫."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    # ------------------------------------------------------------------ 쓰기

    def add_derivation(self, child: int, parent: int) -> DerivationPair:
        """파생 간선 — 등록 순간엔 **생성 = 현재**다(마지막 문단).

        항목당 최대 1은 PK가 진다(둘째 시도는 IntegrityError로 loud). 이후
        현재 부모만 :meth:`migrate_children` 이 갱신하고 생성 부모는 불변이다.
        """
        if child == parent:
            raise ValueError(
                f"a node cannot be its own derivation parent: {child}"
            )
        self._connection.execute(
            "INSERT INTO derivation (item_no, born_parent, current_parent)"
            " VALUES (?, ?, ?)",
            (child, parent, parent),
        )
        logger.debug(
            "derivation edge — %d under %d (born parent = current parent)",
            parent,
            child,
        )
        return DerivationPair(
            item_no=child, born_parent=parent, current_parent=parent
        )

    def add_citation(
        self, from_no: int, to_no: int, target_ordinal: int, at: float
    ) -> CitationEdge:
        """인용 간선 — 대상의 **그때-판 서수**를 스탬프해 눕는다."""
        self._connection.execute(
            f"INSERT INTO citation ({_CITATION_COLUMNS}) VALUES (?, ?, ?, ?)",
            (from_no, to_no, target_ordinal, at),
        )
        logger.debug(
            "citation edge — %d -> %d (revision as it stood %d)",
            from_no,
            to_no,
            target_ordinal,
        )
        return CitationEdge(
            from_no=from_no,
            to_no=to_no,
            target_ordinal=target_ordinal,
            at=at,
        )

    def add_related(
        self, from_no: int, to_no: int, target_ordinal: int, at: float
    ) -> RelatedLink:
        """related 연결 — 답한 초안 → 대상, 대상의 그때-판 서수를 스탬프해 눕는다."""
        self._connection.execute(
            f"INSERT INTO {RELATED_LINK_TABLE} ({_CITATION_COLUMNS})"
            " VALUES (?, ?, ?, ?)",
            (from_no, to_no, target_ordinal, at),
        )
        logger.debug(
            "related link — %d answered %d related (revision as it stood %d)",
            from_no,
            to_no,
            target_ordinal,
        )
        return RelatedLink(
            from_no=from_no, to_no=to_no, target_ordinal=target_ordinal, at=at
        )

    def add_parallel(
        self,
        from_no: int,
        to_no: int,
        attr: str,
        ground_knot: Optional[int],
        at: float,
    ) -> ParallelEdge:
        """병립 간선 — 신 → 구 · 대체는 근거 매듭 필수.

        어휘 밖 속성은 loud raise. 근거 매듭의 결손도 여기서 막지만(저장 형태의
        CHECK가 이중으로 진다) *어느 node가 근거인가*의 적격 판정(처분 층의
        현행 node · 후계보다 앞선 번호)은 대체 검증의 몫이다.
        """
        if attr not in PARALLEL_ATTRIBUTES:
            raise ValueError(
                f"parallel attribute outside the vocabulary: {attr!r} — "
                f"allowed attributes {tuple(PARALLEL_ATTRIBUTES)}"
            )
        if attr == PARALLEL_SUPERSEDES and ground_knot is None:
            raise ValueError(
                "a supersession edge is only written with a reason node — "
                f"none was given ({from_no} -> {to_no})"
            )
        if from_no == to_no:
            raise ValueError(
                f"a node cannot be parallel to itself: {from_no}"
            )
        self._connection.execute(
            f"INSERT INTO parallel ({_PARALLEL_COLUMNS}) VALUES (?, ?, ?, ?, ?)",
            (from_no, to_no, attr, ground_knot, at),
        )
        logger.debug(
            "parallel edge — %d -> %d · %s · reason node %r",
            from_no,
            to_no,
            attr,
            ground_knot,
        )
        return ParallelEdge(
            from_no=from_no,
            to_no=to_no,
            attr=attr,
            ground_knot=ground_knot,
            at=at,
        )

    def migrate_children(
        self,
        old_parent: int,
        new_parent: int,
        ground_from: int,
        ground_to: int,
        at: float,
        except_nos: Sequence[int] = (),
    ) -> int:
        """구 부모의 현재-자식을 새 부모 아래로 옮기고 그 수를 준다.

        2항: 자식마다 이행 사건이 남고 **생성 부모는 불변**이다. 행위자의
        재부모화 동사는 없으므로, 돌려주는 수가 «시스템이 말없이 재배선했음»을
        행위자에게 보이는 유일한 표면의 재료다(마지막).

        *ground_from*·*ground_to* = 근거가 된 대체 간선의 두 끝점. 성립 조건
        (후계에 자식 없음·후계가 더 나중·근거 매듭의 자격)의 판정은 여기 없다 —
        그건 WriteValidator가 이 호출 **전에** 같은 트랜잭션 안에서 진다.

        *except_nos* 는 옮기지 않고 구 부모 아래 남기는 자식들이다(근거를 품은 재검토 가지는 물러난 node 아래 이행의 기록으로 남는다). 비어
        있으면 종전처럼 전부 옮긴다. 어느 쪽을 남길지의 판정은 부르는 쪽이 진다.
        """
        if old_parent == new_parent:
            raise ValueError(
                f"both ends of the migration are the same node: "
                f"{old_parent} — that is not a supersession migration"
            )
        kept = frozenset(int(number) for number in except_nos)
        children = tuple(
            child
            for child in self.children_current(old_parent)
            if child not in kept
        )
        for child in children:
            self._connection.execute(
                f"INSERT INTO derivation_migration ({_MIGRATION_COLUMNS})"
                " VALUES (NULL, ?, ?, ?, ?, ?, ?, NULL, ?)",
                (
                    child,
                    old_parent,
                    new_parent,
                    CAUSE_SUPERSESSION,
                    ground_from,
                    ground_to,
                    at,
                ),
            )
        for child in children:
            self._connection.execute(
                "UPDATE derivation SET current_parent = ? WHERE item_no = ?",
                (new_parent, child),
            )
        logger.debug(
            "supersession migration — %d current children of %d moved "
            "under %d (ground edge %d -> %d · kept %s)",
            len(children),
            old_parent,
            new_parent,
            ground_from,
            ground_to,
            sorted(kept),
        )
        return len(children)

    def relocate(
        self, item_no: int, new_parent: int, reason: str, at: float
    ) -> int:
        """항목 **하나**를 새 부모 아래로 옮기고 구 부모 번호를 돌려준다.

        대체 이행과 둘이 다르다 — 옮기는 대상이 «부모의 현재-자식 전부»가 아니라
        지목된 항목 하나이고, 근거가 대체 간선이 아니라 행위자의 명시 선언이다
        (그래서 사건의 ``cause`` 가 «재배치»이고 근거 두 칸이 NULL이다). 같은
        것은 하나 — **생성 부모는 불변**이고 현재 부모만 갱신된다. 서브트리는
        따라온다(현재-부모 축의 간선을 안 건드리므로 저절로).

        *reason* 은 그 명시 선언의 **사유**다(자유 산문·필수).
        빈 사유를 받지 않는 것은 저장 형태의 CHECK와 같은 규칙을 여기서도 지는
        것이고, 여기 닿은 빈 값은 사용자 입력이 아니라 **배선 사고**라 거절이
        아니라 raise다(표면이 그 병을 문장으로 먼저 거절한다).

        성립 조건(서브트리 매듭 0·전이 표 정합·비순환·자기 아님)의 판정은 여기
        없다 — WriteValidator가 이 호출 **전에** 같은 트랜잭션 안에서 진다.
        """
        if not reason.strip():
            raise ValueError(
                f"the relocation reason for node {item_no} is empty: it is "
                "the only column answering why the node moved, and a "
                "parent-only move writes no revision. Pass a non-empty "
                "reason at the call site."
            )
        pair = self.derivation_of(item_no)
        if pair is None:
            raise ValueError(
                f"node {item_no} to relocate has no derivation row — "
                "validation was bypassed"
            )
        old_parent = pair.current_parent
        if old_parent == new_parent:
            raise ValueError(
                f"both ends of the relocation are the same node: "
                f"{old_parent} — there is nothing to move"
            )
        self._connection.execute(
            f"INSERT INTO derivation_migration ({_MIGRATION_COLUMNS})"
            " VALUES (NULL, ?, ?, ?, ?, NULL, NULL, ?, ?)",
            (item_no, old_parent, new_parent, CAUSE_RELOCATION, reason, at),
        )
        self._connection.execute(
            "UPDATE derivation SET current_parent = ? WHERE item_no = ?",
            (new_parent, item_no),
        )
        logger.debug(
            "relocation — node %d moved from %d under %d (declared by the "
            "actor · no ground edge · reason %r)",
            item_no,
            old_parent,
            new_parent,
            reason,
        )
        return old_parent

    # ------------------------------------------------------------------ 조회

    def derivation_of(self, item_no: int) -> Optional[DerivationPair]:
        """(생성·현재) 부모 쌍 — ``None`` 은 파생 참조 없음 = 루트."""
        row = self._connection.execute(
            "SELECT item_no, born_parent, current_parent FROM derivation"
            " WHERE item_no = ?",
            (item_no,),
        ).fetchone()
        if row is None:
            return None
        return DerivationPair(
            item_no=int(row[0]),
            born_parent=int(row[1]),
            current_parent=int(row[2]),
        )

    def current_parents(self) -> Dict[int, int]:
        """항목마다의 현재 부모 전량 — 한 번에 트리를 보는 계산의 재료."""
        return {
            int(row[0]): int(row[1])
            for row in self._connection.execute(
                "SELECT item_no, current_parent FROM derivation"
            )
        }

    def children_current(self, parent: int) -> Tuple[int, ...]:
        """현재-부모 축의 자식 번호들. 순서는 번호순 — **구조가 아니라 정렬**."""
        rows = self._connection.execute(
            "SELECT item_no FROM derivation WHERE current_parent = ?"
            " ORDER BY item_no",
            (parent,),
        ).fetchall()
        return tuple(int(row[0]) for row in rows)

    def descendants_current(self, item_no: int) -> Tuple[int, ...]:
        """현재 축의 후손 전량(자기 제외) — 덮음 술어·역행 금지의 재료.

        종료는 ``UNION`` 의 방문 집합이 준다(번호 대소에 기대지 않는다).
        자기 자신이 후손에 들면 현재-축 순환이라 loud error — 읽기가 쓰기의
        성공을 가정하지 않는다(마지막).
        """
        rows = self._connection.execute(
            _DESCENDANTS_SQL, (item_no,)
        ).fetchall()
        found = tuple(int(row[0]) for row in rows)
        if item_no in found:
            logger.error(
                "structural violation — node %d is its own descendant on "
                "the current-parent axis (cycle): %s",
                item_no,
                found,
            )
        return found

    def ancestors_current(self, item_no: int) -> Tuple[int, ...]:
        """현재 축의 조상 사슬 — **가까운 순**(부모·조부모…·루트).

        순환이 있으면 경로 멤버십이 두 번째 방문을 막아 종료하고, 자기 자신이
        사슬에 들면 loud error 로그를 남긴다.
        """
        rows = self._connection.execute(_ANCESTORS_SQL, (item_no,)).fetchall()
        chain = tuple(int(row[0]) for row in rows)
        if item_no in chain:
            logger.error(
                "structural violation — node %d is in its own ancestor "
                "chain (cycle): %s",
                item_no,
                chain,
            )
        return chain

    def ever_had_child(self, item_no: int) -> bool:
        """자식을 **가진 적이 있는가** — 엄격 잎 판정의 재료(셋째 검증).

        «지금 자식 0»이 아니라 «가진 적 없음»이라 축이 셋이다: 생성 부모(불변
        이라 이행해 나간 자식도 잡힌다) ∪ 현재 부모 ∪ 이행 이력. 삭제된 자식도
        판 열에 남아 파생 행이 살아 있으므로 함께 잡힌다.
        """
        row = self._connection.execute(
            "SELECT EXISTS(SELECT 1 FROM derivation"
            "               WHERE born_parent = ?1 OR current_parent = ?1)"
            "    OR EXISTS(SELECT 1 FROM derivation_migration"
            "               WHERE old_parent = ?1 OR new_parent = ?1)",
            (item_no,),
        ).fetchone()
        return bool(row[0])

    def superseded_by(self, item_no: int) -> Optional[ParallelEdge]:
        """이 항목을 대체한 후계 간선(후계 번호 + 근거 매듭) — 없으면 ``None``.

        물러남(X) 판정과 «검색에서 빠진 몸체의 도달 문»이 이 한 조회를
        쓴다. 후계가 둘이면 저장이 이미 이상한 것이라 loud error를 남기고 가장
        나중 것을 준다.
        """
        rows = self._connection.execute(
            f"SELECT {_PARALLEL_COLUMNS} FROM parallel"
            f" WHERE to_no = ? AND attr = '{PARALLEL_SUPERSEDES}' ORDER BY seq",
            (item_no,),
        ).fetchall()
        if not rows:
            return None
        if len(rows) > 1:
            logger.error(
                "structural violation — node %d has %d superseding "
                "successors: %s",
                item_no,
                len(rows),
                [int(row[0]) for row in rows],
            )
        return self._parallel(rows[-1])

    def superseded_targets_of(self, successor_no: int) -> Tuple[int, ...]:
        """이 항목이 **후계로 서 있는** 대상들 — 물러남의 반대 방향 조회.

        :meth:`superseded_by` 가 «누가 나를 대신했나»라면 이쪽은 «내가 누구를
        대신하고 있나»다. 삭제가 이 문을 쓴다: 후계가 사라지면
        그 대상들의 물러남이 풀리므로, 삭제된 항목이 대신하던 자리들이 파생 상태
        표에서 함께 되세워져야 한다. 다대일 대체가 정상이라(대체 문의 도크)
        여럿일 수 있다.
        """
        rows = self._connection.execute(
            "SELECT to_no FROM parallel"
            f" WHERE from_no = ? AND attr = '{PARALLEL_SUPERSEDES}' ORDER BY seq",
            (successor_no,),
        ).fetchall()
        return tuple(int(row[0]) for row in rows)

    def complements_of(self, item_no: int) -> Tuple[ParallelEdge, ...]:
        """이 항목에 닿는 보완 간선 전량 — **양 끝 어느 쪽이든**.

        보완은 «같은 부모 아래 형제»의 관계라 읽는 쪽에서 방향이 중요하지 않다
        (핀포인트의 «보완 형제» §8·묶음 렌더). 방향은 돌려주는 간선이
        그대로 나르므로 필요한 소비자가 읽는다.
        """
        rows = self._connection.execute(
            f"SELECT {_PARALLEL_COLUMNS} FROM parallel"
            f" WHERE attr = '{PARALLEL_COMPLEMENTS}' AND (from_no = ?1 OR to_no = ?1)"
            " ORDER BY seq",
            (item_no,),
        ).fetchall()
        return tuple(self._parallel(row) for row in rows)

    def parallels_from(self, item_no: int) -> Tuple[ParallelEdge, ...]:
        """이 항목에서 **나가는** 병립 전량 — 대체(후계 → 대상)든 보완이든.

        복구 병합의 동일 이력 대조가 «이 항목이 무엇을 대체하고 무엇과 보완하는가»를
        원본과 대상에서 같은 꼴로 견주는 자리다.
        """
        rows = self._connection.execute(
            f"SELECT {_PARALLEL_COLUMNS} FROM parallel WHERE from_no = ? ORDER BY seq",
            (item_no,),
        ).fetchall()
        return tuple(self._parallel(row) for row in rows)

    def citations_from(self, item_no: int) -> Tuple[CitationEdge, ...]:
        """이 항목이 단 인용들(인용자 → 원인·배경)."""
        return self._citations("from_no = ?", (item_no,))

    def citations_to(self, item_no: int) -> Tuple[CitationEdge, ...]:
        """이 항목을 가리키는 인용들(피인용)."""
        return self._citations("to_no = ?", (item_no,))

    def related_links_of(self, item_no: int) -> Tuple[RelatedLink, ...]:
        """이 항목이 한 끝인 related 연결 전부 — 어느 쪽 끝이든(누운 차례)."""
        rows = self._connection.execute(
            f"SELECT {_CITATION_COLUMNS} FROM {RELATED_LINK_TABLE}"
            " WHERE from_no = ? OR to_no = ? ORDER BY seq",
            (item_no, item_no),
        ).fetchall()
        return tuple(
            RelatedLink(
                from_no=int(row[0]),
                to_no=int(row[1]),
                target_ordinal=int(row[2]),
                at=float(row[3]),
            )
            for row in rows
        )

    def related_of(self, item_no: int) -> Tuple[int, ...]:
        """이 항목과 related로 이어진 번호들 — 방향 없이, 오름차순·중복 없음·자기 제외."""
        return tuple(
            sorted(
                {
                    link.other_end(item_no)
                    for link in self.related_links_of(item_no)
                }
                - {item_no}
            )
        )

    def link_neighbours_of(
        self, item_nos: Sequence[int]
    ) -> Dict[int, LinkNeighbours]:
        """번호 묶음의 이웃 번호 넷 — 종류마다 질의 **하나**로 묶음 전체를 읽는다.

        핀포인트가 현행 항목마다 싣는 «인용한·인용받은·자식·대체한»
        번호다. 묶음 크기는 핀포인트의 번호 상한이 막으므로 자리 표지 수가 그
        상한을 넘지 않는다. 묶음의 모든 번호가 키로 서고, 이웃이 없으면 빈 값이다.

        방향: 인용 간선은 «인용자(from) → 대상(to)», 대체 간선은 «후계(from) →
        물러난 대상(to)»이다(:meth:`superseded_by` 가 ``to_no`` 로 후계를 찾는 것과
        같은 규약). 삭제는 간선을 지우지 않으므로 삭제된 이웃도 여기 남는다.
        """
        unique = tuple(dict.fromkeys(int(number) for number in item_nos))
        if not unique:
            return {}
        marks = ", ".join("?" for _ in unique)
        cited = self._neighbour_pairs(
            f"SELECT from_no, to_no FROM citation WHERE from_no IN ({marks})",
            unique,
        )
        citing = self._neighbour_pairs(
            f"SELECT to_no, from_no FROM citation WHERE to_no IN ({marks})",
            unique,
        )
        children = self._neighbour_pairs(
            "SELECT current_parent, item_no FROM derivation"
            f" WHERE current_parent IN ({marks})",
            unique,
        )
        # related 연결은 방향이 없다 — 두 방향을 읽어 한 칸에 접는다.
        related = self._neighbour_pairs(
            f"SELECT from_no, to_no FROM {RELATED_LINK_TABLE} WHERE from_no IN ({marks})"
            f" UNION SELECT to_no, from_no FROM {RELATED_LINK_TABLE} WHERE to_no IN ({marks})",
            unique + unique,
        )
        predecessors = self._neighbour_pairs(
            "SELECT from_no, to_no FROM parallel"
            f" WHERE attr = '{PARALLEL_SUPERSEDES}' AND from_no IN ({marks})",
            unique,
        )
        # 이 번호를 근거로 선 대체들 — (물러난 번호, 후계 번호) 쌍, 누운 차례.
        grounds: Dict[int, Tuple[Tuple[int, int], ...]] = {}
        for row in self._connection.execute(
            "SELECT ground_knot, to_no, from_no FROM parallel"
            f" WHERE attr = '{PARALLEL_SUPERSEDES}' AND ground_knot IN ({marks})"
            " ORDER BY seq",
            unique,
        ).fetchall():
            knot = int(row[0])
            grounds[knot] = (*grounds.get(knot, ()), (int(row[1]), int(row[2])))
        found = {
            number: LinkNeighbours(
                cited_nos=cited.get(number, ()),
                citing_nos=citing.get(number, ()),
                related_nos=tuple(
                    one for one in related.get(number, ()) if one != number
                ),
                child_nos=children.get(number, ()),
                predecessor_nos=predecessors.get(number, ()),
                grounds_of=grounds.get(number, ()),
            )
            for number in unique
        }
        logger.debug(
            "link neighbours — %d nodes · cited %d · citing %d · related %d"
            " · children %d · predecessors %d",
            len(unique),
            sum(len(one) for one in cited.values()),
            sum(len(one) for one in citing.values()),
            sum(len(one) for one in related.values()),
            sum(len(one) for one in children.values()),
            sum(len(one) for one in predecessors.values()),
        )
        return found

    def migrations_of(self, item_no: int) -> Tuple[MigrationEvent, ...]:
        """이 항목이 **옮겨진** 사건들 — 이력열람 1단계가 병합하는 시스템 사건."""
        return self._migrations(
            "WHERE child_no = ? ORDER BY seq", (item_no,)
        )

    def recent_migrations(
        self,
        limit: int,
        after: Optional[float] = None,
        before: Optional[float] = None,
    ) -> Tuple[MigrationEvent, ...]:
        """저장소 **전체**에서 가장 최근 이행 *limit* 건(시각 역순) — 최근활동의 재료.

        항목 축이 없다 — «어느 항목이 옮겨졌나»가 아니라 «마지막에 무엇이
        움직였나»를 묻는 자리라, 판 열의 최근과 같은 축으로 병합된다. 같은 시각의
        차례는 ``seq`` 가 가른다(append 순서).

        *after*·*before* 는 그 시각 창을 **질의에** 싣는다(``[after, before)`` 반개구간 · 안 주면 그쪽이 열려 무한) — 판 열의 같은
        인자와 한 벌이다(:func:`~lncontext.body.period_clause.period_clause`).
        """
        clause, bounds = period_clause("at", after, before)
        return self._migrations(
            f"{clause.strip()} ORDER BY at DESC, seq DESC LIMIT ?".strip(),
            (*bounds, limit),
        )

    def migration_total(self) -> int:
        """저장소가 든 이행 사건의 총수 — 최근활동의 경계의 진술이 싣는 계수."""
        row = self._connection.execute(
            "SELECT COUNT(*) FROM derivation_migration"
        ).fetchone()
        return 0 if row is None else int(row[0])

    # ------------------------------------------------------------------ 내부

    def _migrations(
        self, tail: str, params: Sequence[Any]
    ) -> Tuple[MigrationEvent, ...]:
        rows = self._connection.execute(
            f"SELECT {_MIGRATION_COLUMNS} FROM derivation_migration {tail}",
            tuple(params),
        ).fetchall()
        return tuple(
            MigrationEvent(
                seq=int(row[0]),
                child_no=int(row[1]),
                old_parent=int(row[2]),
                new_parent=int(row[3]),
                cause=str(row[4]),
                ground_from=None if row[5] is None else int(row[5]),
                ground_to=None if row[6] is None else int(row[6]),
                reason=None if row[7] is None else str(row[7]),
                at=float(row[8]),
            )
            for row in rows
        )

    def _citations(
        self, where: str, params: Sequence[Any]
    ) -> Tuple[CitationEdge, ...]:
        rows = self._connection.execute(
            f"SELECT {_CITATION_COLUMNS} FROM citation WHERE {where}"
            " ORDER BY seq",
            tuple(params),
        ).fetchall()
        return tuple(
            CitationEdge(
                from_no=int(row[0]),
                to_no=int(row[1]),
                target_ordinal=int(row[2]),
                at=float(row[3]),
            )
            for row in rows
        )

    def _neighbour_pairs(
        self, sql: str, params: Sequence[int]
    ) -> Dict[int, Tuple[int, ...]]:
        """(이 항목, 이웃) 행들 → 항목별 이웃 번호 — 오름차순·중복 없음."""
        grouped: Dict[int, Set[int]] = {}
        for row in self._connection.execute(sql, tuple(params)).fetchall():
            grouped.setdefault(int(row[0]), set()).add(int(row[1]))
        return {
            number: tuple(sorted(neighbours))
            for number, neighbours in grouped.items()
        }

    def _parallel(self, row: Sequence[Any]) -> ParallelEdge:
        return ParallelEdge(
            from_no=int(row[0]),
            to_no=int(row[1]),
            attr=str(row[2]),
            ground_knot=None if row[3] is None else int(row[3]),
            at=float(row[4]),
        )
