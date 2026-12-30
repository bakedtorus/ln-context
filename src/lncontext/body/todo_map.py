"""TodoMap — «열린 것만» 경로.

계층구조와 **같은 원장**(파생 상태 표) 위의 다른 추림이다. 여기서 하는 일은
넷뿐이다: 행 고르기(표의 열린 잎 중 **제 층 태그가 처분 층에 도달할 수 있고 기점
아래인 것**) · 문맥 붙이기(조상 경로 요지) · 예산 안에 절로 담기 · 걸러 낸 것을
경계의 진술로 말하기.

- **행이 되는 것은 열린 잎뿐**(첫 항). 그루핑으로 열린 조상은 문맥으로만
  동행한다 — 압박의 단위는 열린 사슬이지 열린 노드가 아니다. **미상 행은 이
  경로에서 생기지 않는다**: 상태는 표에서 오고 표에는 잘림이
  없으므로, 깊이·예산이 상태를 오염시키던 자리가 없어졌다.
- **전수 걷기가 없다**: 트리를 훑는 대신 표에서 열린 잎 행을
  고르고, 행마다 현재 부모 축을 조상 쪽으로 걸어 기점에 닿는지 본다. 그 한 번의
  걷기가 문맥(조상 요지)의 재료이기도 하다 — 같은 사슬을 두 번 걷지 않는다.
- **기점 인자가 없으면 최근 쓰기에서 선다**(열린 세대 가운데 가장
  나중 것을 기본 기점으로 삼던 설계의 규칙을 대체한다). 재료는 부르는 쪽이 준
  ``recent_written_nos``(세션이 쓴 차례) 이고, 비었으면 저장소의 판 기록
  (:meth:`~lncontext.body.item_store.ItemStore.recent_birth_nos`)이다. 그 재료를
  최근순으로 훑어 표가 열림이라 말하는 현행 node 를 :data:`~lncontext.body.
  recent_routes.MAP_RECENT_WRITE_COUNT` 개까지 고르고, 고른 node 마다 세대까지의
  경로를 싣는다. 고르기·경로·담기의 계산은 :mod:`~lncontext.body.recent_routes`
  가 명시 인자로 하고, 이 클래스는 그 재료(표·간선·판 기록)를 넘기는 얇은 seam
  하나(:meth:`TodoMap._recent`)로만 부른다.
- **닫힘이 표현되지 않는 갈래의 잎은 행이 아니다**(창고 갈래). 미결은 «닫힐 수
  있는데 안 닫힘»이라, 표를 따라 반성에 닿지 못하는 태그의 잎은 압박의 대상이
  아니다(:meth:`~lncontext.body.process_definition.ProcessDefinition.
  can_reach_disposition` 가 그 눈금 — 지도가 갈래를 따로 알지 않는다). **이
  걸러냄이 기점 판정보다 먼저다**: 애초에 행이 아닌 것을 «기점 밖»으로 세면 두
  계수가 서로의 뜻을 흐린다.
- **층 절의 구분·순서는 ProcessDefinition에서 읽는다** — 지도가 어휘를 복제하면
  SSOT가 둘이 된다.
- **예산 = 절마다 fitting + 최상위 하나만 headed**(잠정). 지도 전체가
  통째로 비면 «열린 일이 없다»는 거짓말이 되므로 첫 절만 첫 줄을 보장받고,
  나머지 절은 자기 몫을 절대 안 넘긴다(:class:`~lncontext.render.bounded_lines.
  BoundedLines` 의 두 정직 — 계승 부품 그대로 쓴다).

★**행은 작업 축의 열린 잎이고, 호출자가 쥔 역할의 TODO stage 가 그것을 거른다**:
기점 없는 판도 기점 있는 판처럼 열린 node 가 아니라 열린 잎
(:attr:`~lncontext.body.tree_state_row.TreeStateRow.is_open_leaf`)을 고른다. 역할을 선언하지
않은 호출자의 행은 작업 축 stage 전부이고, 구분 없는 chain(idea·probe)의 잎은 행이 아니라 계수다.
역할을 선언했으면 그 TODO stage 의 잎만 행이고(그 안에 있으면 idea 도 행이다), 밖의 것은
수로도 싣지 않는다. 행마다 그 잎 아래 설 수 있는 stage(``next_stage_tags``)를 싣는다.

★**걸러 낸 것은 전부 계수로 남는다**: 갈래로 뺀 것·기점 밖·깊이 밖·노드 상한
초과가 각자 제 이름으로 경계의 진술에 선다. 이 지도에서 조용히 사라지는 것은
기능 손실이 아니라 규율 손실이다 — 매듭 회피의 교정 기제가 이 압박뿐이므로.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.number_ranges import folded
from lncontext.body.node_absence import node_absence_refusal
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.recent_routes import (
    MAP_RECENT_WRITE_COUNT,
    Route,
    chosen_from_store,
    chosen_recent,
    packed_routes,
    route_of,
    without_ancestors,
)
from lncontext.body.role_table import UNDECLARED, RoleSet
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.stage_work import StageWork
from lncontext.body.todo_entry import CONTEXT_JOINT, TodoEntry
from lncontext.body.todo_report import TodoReport
from lncontext.body.tree_state_gate import TreeStateGate
from lncontext.body.tree_state_row import TreeStateRow
from lncontext.body.tree_state_reading import TreeStateReading
from lncontext.body.tree_status import OPEN
from lncontext.render.bounded_lines import BoundedLines
from lncontext.body.notice import Notice
from lncontext.interface_text import (
    MAP_BASIS_GIVEN_ORIGIN,
    MAP_BASIS_SESSION_WRITES,
    MAP_BASIS_STORE_WRITES,
    NOTICE_SECTION_ROWS_DROPPED,
    TOOL_GET_UNRESOLVED_LEAVES,
    text,
)

logger = logging.getLogger(__name__)

SURFACE = TOOL_GET_UNRESOLVED_LEAVES

# 거절이 가리키는 «고칠 자리» — 기점을 나르는 인자의 이름(계층구조와 한 이름).
ORIGIN_ARGUMENT = "subtree_root_no"
SECTION_MARK = "■"


@dataclass
class _Tally:
    """행이 되지 못한 잎들의 계수 — 사유마다 제 이름으로 센다.

    한 계수로 뭉치면 «왜 안 보이나»의 답이 셋 중 어느 것인지 알 수 없다:
    작업의 chain 이 아니어서(idea·probe) ⊥ 기점 밖이라서(다른 세대) ⊥ 깊이 밖이라서.
    경계의 진술이 이 셋을 그대로 옮긴다.
    """

    unreachable: int = 0
    outside: int = 0
    too_deep: int = 0


class TodoMap:
    """표의 열린 잎을 기점 아래로 좁혀 층 절로 담는다. 상태 계산은 표의 몫."""

    def __init__(self, ctx: BodyContext) -> None:
        self._items = ctx.items()
        self._edges = ctx.edges()
        self._projection = ctx.projection()
        self._process = ctx.process_definition()
        self._gate = TreeStateGate(ctx)

    def build(
        self,
        max_chars: int,
        origin: Optional[int] = None,
        max_depth: Optional[int] = None,
        node_budget: Optional[int] = None,
        recent_written_nos: Optional[Sequence[int]] = None,
        roles: RoleSet = UNDECLARED,
    ) -> TodoReport:
        """지도 한 판 — 기점이 있으면 그 아래의 열린 잎, 없으면 최근 쓰기의 경로들.

        *max_chars* 는 지도 전체의 예산이다(의 «각 표면 예산 상한»은
        소비 정책의 자리표라 이 층이 값을 지어내지 않는다 — 부르는 쪽이 준다).

        *origin* 이 있으면 그 아래의 열린 잎을 층 절로 싣는다(``given_origin``).
        없으면 *recent_written_nos*(세션이 쓴 차례 — 맨 뒤가 가장 최근)를, 그것이
        비었거나 ``None`` 이면 저장소의 판 기록을 최근순으로 훑어 열린 node 의
        경로를 싣는다. *max_depth* 는 기점에서 센 행의 깊이 상한(기점
        없는 판에서는 경로의 node 수 상한)이고 *node_budget* 은 고른 행(경로) 수의
        상한이다 — 둘 다 상태를 흐리지 않고 넘친 수를 경계의 진술에 싣는다.

        *roles* 는 부른 호출자가 쥔 역할들의 합이다 — 미선언이면 작업 축
        stage 전부가 행이고, 선언했으면 그 TODO stage 만이다.
        """
        if max_chars < 1:
            raise ValueError(
                f"max_chars has to be 1 or more: {max_chars}"
            )
        if max_depth is not None and max_depth < 1:
            raise ValueError(
                f"max_depth has to be 1 or more: {max_depth} — pass None "
                "for no depth limit"
            )
        if node_budget is not None and node_budget < 1:
            raise ValueError(
                f"node_budget has to be 1 or more: {node_budget} — pass "
                "None for no node limit"
            )
        reading = self._gate.reading(SURFACE)
        if origin is None:
            return self._recent(
                reading, max_chars, max_depth, node_budget, recent_written_nos,
                roles,
            )
        anchor = self._anchor(origin)
        leaves = reading.open_leaf_rows()
        entries, tally = self._entries(leaves, anchor, max_depth, roles)
        entries, overflow = self._within_budget(entries, node_budget)
        blocks, notices = self._packed(entries, max_chars)
        logger.debug(
            "unresolved leaves — origin %d, open leaf rows %d, rows %d, "
            "sections %d, notices %d, unreachable %d, outside origin %d, "
            "beyond depth %d, over node limit %d, fallback ledger %s",
            anchor,
            len(leaves),
            len(entries),
            len(blocks),
            len(notices),
            tally.unreachable,
            tally.outside,
            tally.too_deep,
            overflow,
            reading.is_fallback(),
        )
        return TodoReport(
            entries=entries,
            blocks=blocks,
            boundary_statement=self._boundary(
                anchor=anchor,
                surveyed=len(leaves),
                entries=entries,
                tally=tally,
                overflow=overflow,
                fallback=reading.is_fallback(),
                roles=roles,
            ),
            notices=notices,
            surveyed=len(leaves),
            origin_no=anchor,
            extras=self._extras(tally, overflow),
            derived_state_table_repaired=not reading.is_fallback(),
            map_basis=MAP_BASIS_GIVEN_ORIGIN,
            role_ids=roles.role_ids,
        )

    # ------------------------------------------------------------ stage 거름

    def _role_part(self, roles: RoleSet) -> List[str]:
        """경계의 글이 적는 역할과 그 TODO stage — 이름이다."""
        if not roles.is_declared():
            return []
        table = self._process.roles()
        return [text(
            "hook.map_extra_roles",
            roles=", ".join(table.name_of(one) for one in roles.role_ids),
            stages=", ".join(self._process.name_of(tag) for tag in roles.todo) or "-",
        )]

    @property
    def _work(self) -> StageWork:
        """지금 판의 stage 작업 — 부를 때마다 새로 선다."""
        return StageWork(self._process)

    def _row_stages(self, roles: RoleSet) -> Tuple[str, ...]:
        """행이 될 수 있는 stage — 선언한 역할의 TODO stage, 미선언이면 작업 축 전부."""
        return roles.todo if roles.is_declared() else self._work.work_stages()

    def _next_stages(self, tag: str) -> Tuple[str, ...]:
        """그 잎 아래 설 수 있는 stage — 작업 축이면 작업 축 stage, 제 chain 의 잎이면 그 chain 의 자식."""
        if not self._is_storehouse(tag):
            return self._work.next_stages(tag)
        return self._process.allowed_from(tag)

    def _is_storehouse(self, tag: Optional[str]) -> bool:
        """할 일의 축에 서지 않는 stage 인가 — 구분 없는 chain 의 stage 와 닫음에 닿지 못하는 stage 다.

        어휘 밖 태그는 거르지 않는다(조용히 안 사라지게).
        """
        return (
            tag is not None and self._process.is_known(tag)
            and tag != self._process.root_tag()
            and not self._process.stands_on_work_axis(tag)
        )

    # ------------------------------------------------------------------ 기점

    def _anchor(self, origin: int) -> int:
        """준 기점 — 두 병(부재 ⊥ 삭제)은 계층구조와 **같은 거절**로 답한다.

        같은 문의 두 갈래이므로 코드가 갈리면 부르는 쪽이 둘을 다르게 다뤄야 한다.
        기점이 없을 때의 기본 기점(열린 세대 중 가장 나중 것)은 설계
         대체했다 — 그 판은 :meth:`_recent` 가 짓는다.
        """
        refusal = node_absence_refusal(self._items, origin, ORIGIN_ARGUMENT)
        if refusal is not None:
            raise ReadRejection(SURFACE, refusal)
        return origin

    # ------------------------------------------------------------ 최근 쓰기

    def _recent(
        self,
        reading: TreeStateReading,
        max_chars: int,
        max_depth: Optional[int],
        node_budget: Optional[int],
        recent_written_nos: Optional[Sequence[int]],
        roles: RoleSet = UNDECLARED,
    ) -> TodoReport:
        """기점 없는 판 — 고르기·경로·담기는 :mod:`~lncontext.body.recent_routes` 가 한다.

        이 자리는 그 모듈에 재료(표의 열린 잎 판정·현재 부모 축·세대 판정·판 기록)를
        넘기고 결과를 응답의 값과 경계의 진술로 옮긴다. 고르는 것은 작업 축의 열린
        잎이고 역할을 선언했으면 그 TODO stage 의 잎이다.
        """
        row_stages = set(self._row_stages(roles))

        def qualifies(item_no: int) -> bool:
            return self._open_current(reading, item_no) and (
                self._projection.stage_tag_of(item_no) in row_stages
            )

        written = tuple(recent_written_nos or ())
        if written:
            basis = MAP_BASIS_SESSION_WRITES
            chosen, scanned = chosen_recent(
                reversed(written), qualifies, MAP_RECENT_WRITE_COUNT
            )
        else:
            basis = MAP_BASIS_STORE_WRITES
            chosen, scanned = chosen_from_store(
                self._items.recent_birth_nos, qualifies, MAP_RECENT_WRITE_COUNT
            )
        chosen = without_ancestors(chosen, self._edges.ancestors_current)
        overflow = 0
        if node_budget is not None and len(chosen) > node_budget:
            overflow = len(chosen) - node_budget
            logger.error(
                "unresolved leaves — node limit %d dropped %d recent routes",
                node_budget,
                overflow,
            )
            chosen = chosen[:node_budget]
        generations = set(self._process.generation_tags())
        routes: List[Route] = []
        too_deep = 0
        for item_no in chosen:
            route = route_of(
                item_no,
                self._edges.ancestors_current,
                lambda one: self._projection.stage_tag_of(one) in generations,
                ROOT_ITEM_NO,
            )
            if max_depth is not None and len(route.nodes) > max_depth:
                too_deep += 1
                continue
            routes.append(route)
        entries = tuple(
            entry
            for entry in (self._route_entry(reading, route) for route in routes)
            if entry is not None
        )
        shown, forest = packed_routes(routes, self._forest_line, max_chars)
        not_shown = len(routes) - len(shown)
        if not_shown:
            logger.error(
                "unresolved leaves — %d recent routes did not fit %d characters: %s",
                not_shown,
                max_chars,
                [route.chosen_no() for route in routes[len(shown):]],
            )
        on_routes = {item_no for route in shown for item_no in route.nodes}
        outside = 0
        tally = _Tally()
        for row in reading.open_leaf_rows():
            if row.item_no == ROOT_ITEM_NO or row.item_no in on_routes:
                continue
            tag = self._projection.stage_tag_of(row.item_no)
            if self._is_storehouse(tag) and tag not in row_stages:
                # 선언한 역할의 TODO 밖은 수로도 싣지 않는다.
                tally.unreachable += 0 if roles.is_declared() else 1
            elif tag in row_stages or not (tag is not None and self._process.is_known(tag)):
                outside += 1
        extras: Dict[str, int] = {}
        if tally.unreachable:
            extras["on_other_chains"] = tally.unreachable
        if outside:
            extras["outside_origin"] = outside
        if too_deep:
            extras["beyond_depth_max"] = too_deep
        if overflow:
            extras["dropped_at_node_max"] = overflow
        logger.debug(
            "unresolved leaves — recent map from %s: written %d, scanned %d, "
            "chosen %d, routes %d, shown %d, open leaves outside %d, beyond "
            "depth %d, over node limit %d, fallback ledger %s",
            basis,
            len(written),
            scanned,
            len(chosen),
            len(routes),
            len(shown),
            outside,
            too_deep,
            overflow,
            reading.is_fallback(),
        )
        return TodoReport(
            entries=entries,
            blocks=(forest,) if forest else (),
            boundary_statement=self._recent_boundary(
                basis=basis,
                surveyed=scanned,
                routes=len(routes),
                shown=len(shown),
                extras=extras,
                not_shown=not_shown,
                fallback=reading.is_fallback(),
                roles=roles,
            ),
            surveyed=scanned,
            extras=extras,
            derived_state_table_repaired=not reading.is_fallback(),
            map_basis=basis,
            routes_not_shown=not_shown,
            role_ids=roles.role_ids,
        )

    def _open_current(self, reading: TreeStateReading, item_no: int) -> bool:
        """표가 열린 잎이라 말하는 현행 node 인가 — 닫힌·물러난·삭제된 것과 자식 있는 node 는 아니다."""
        if item_no == ROOT_ITEM_NO or self._items.current(item_no) is None:
            return False
        row = reading.row_of(item_no)
        if row is None:
            logger.error(
                "structural violation — current node %d has no row in the "
                "derived state table: not picked for the recent map",
                item_no,
            )
            return False
        return row.state == OPEN and row.is_open_leaf

    def _route_entry(
        self, reading: TreeStateReading, route: Route
    ) -> Optional[TodoEntry]:
        """경로 하나 → 고른 node 의 행 — 문맥은 세대부터 그 부모까지의 요지다."""
        item_no = route.chosen_no()
        current = self._items.current(item_no)
        tag = self._projection.stage_tag_of(item_no)
        row = reading.row_of(item_no)
        if current is None or tag is None or row is None:
            logger.error(
                "structural violation — chosen node %d lost its current "
                "revision (%r), stage tag (%r) or row (%r)",
                item_no,
                current,
                tag,
                row,
            )
            return None
        ancestors = route.chain()[:-1]
        return TodoEntry(
            item_no=item_no,
            gist=current.gist,
            stage_tag=tag,
            state=row.state,
            ancestor_gists=self._gists(item_no, tuple(reversed(ancestors))),
            has_migrated=self._has_migrated(item_no),
            next_stage_tags=self._next_stages(tag),
        )

    def _forest_line(self, item_no: int) -> str:
        """숲의 한 줄 — 번호·요지와 이행 표식. 경로가 문맥을 나르므로 문맥 칸은 없다."""
        current = self._items.current(item_no)
        if current is None:
            logger.error(
                "structural violation — node %d on a recent route is not current",
                item_no,
            )
            return text("hook.map_row", item_no=item_no, gist="")
        return TodoEntry(
            item_no=item_no,
            gist=current.gist,
            stage_tag=self._projection.stage_tag_of(item_no) or "",
            state=OPEN,
            ancestor_gists=(),
            has_migrated=self._has_migrated(item_no),
        ).line()

    def _recent_boundary(
        self,
        basis: str,
        surveyed: int,
        routes: int,
        shown: int,
        extras: Mapping[str, int],
        not_shown: int,
        fallback: bool,
        roles: RoleSet = UNDECLARED,
    ) -> str:
        """기점 없는 판의 경계의 진술 — 재료·담은 경로·못 담은 경로·경로 밖 열린 잎."""
        parts: List[str] = self._role_part(roles)
        if extras.get("on_other_chains"):
            parts.append(text(
                "hook.map_extra_unreachable", count=extras["on_other_chains"],
            ))
        if not_shown:
            parts.append(text("hook.map_extra_routes_not_shown", count=not_shown))
        if extras.get("outside_origin"):
            parts.append(
                text("hook.map_extra_outside_routes", count=extras["outside_origin"])
            )
        if extras.get("beyond_depth_max"):
            parts.append(
                text("hook.map_extra_too_deep", count=extras["beyond_depth_max"])
            )
        if extras.get("dropped_at_node_max"):
            parts.append(
                text(
                    "hook.map_extra_over_node_max",
                    count=extras["dropped_at_node_max"],
                )
            )
        if fallback:
            parts.append(text("hook.map_extra_fallback"))
        values: Dict[str, Any] = {
            "shown": shown,
            "routes": routes,
            "basis": text(
                "hook.map_basis_session_writes"
                if basis == MAP_BASIS_SESSION_WRITES
                else "hook.map_basis_store_writes"
            ),
            "surveyed": surveyed,
            "count": MAP_RECENT_WRITE_COUNT,
        }
        if not parts:
            return text("hook.map_recent_boundary", **values)
        return text(
            "hook.map_recent_boundary_with_extras",
            extra=" · ".join(parts),
            **values,
        )

    # ------------------------------------------------------------------ 행

    def _entries(
        self,
        leaves: Sequence[TreeStateRow],
        anchor: int,
        max_depth: Optional[int],
        roles: RoleSet = UNDECLARED,
    ) -> Tuple[Tuple[TodoEntry, ...], _Tally]:
        """표의 열린 잎 → 기점 아래로 좁힌 행들(층 절 순서 · 절 안 최근순).

        차례가 셋이다(위 도크): 갈래로 걸러 내고 → 기점에 닿는지 보고 → 깊이를
        본다. 걸러낸 수는 각자 제 이름으로 :class:`_Tally` 에 쌓여 경계의
        진술이 된다.
        """
        built: List[TodoEntry] = []
        tally = _Tally()
        row_stages = set(self._row_stages(roles))
        for row in leaves:
            if row.item_no == ROOT_ITEM_NO:
                continue  # 루트 행은 내지 않는다.
            current = self._items.current(row.item_no)
            tag = self._projection.stage_tag_of(row.item_no)
            if current is None or tag is None:
                logger.error(
                    "structural violation — row %d has no current revision "
                    "(%r) or stage tag (%r)",
                    row.item_no,
                    current,
                    tag,
                )
                continue
            # 어휘 밖 태그는 걸러내지 않는다 — 판정할 표가 없는 것을 «할 일이 아니다»로
            # 접으면 지도에서 조용히 사라진다(정렬도 같은 자리에서 꼬리로만 민다). 선언한
            # 역할의 TODO 밖은 수로도 싣지 않는다.
            known_outside = self._process.is_known(tag) and tag not in row_stages
            if known_outside and (roles.is_declared() or self._is_storehouse(tag)):
                tally.unreachable += 0 if roles.is_declared() else 1
                continue
            chain = self._chain_to(row.item_no, anchor)
            if chain is None:
                tally.outside += 1
                continue
            # 작업 축 밖(뿌리·세대)의 잎은 행이 아니다. 어휘 밖 태그는 여기서도 거르지 않는다.
            if known_outside:
                continue
            if max_depth is not None and len(chain) > max_depth:
                tally.too_deep += 1
                continue
            built.append(
                TodoEntry(
                    item_no=row.item_no,
                    gist=current.gist,
                    stage_tag=tag,
                    state=row.state,
                    ancestor_gists=self._gists(row.item_no, chain),
                    has_migrated=self._has_migrated(row.item_no),
                    next_stage_tags=self._next_stages(tag),
                )
            )
        order = self._process.chain_order()
        built.sort(
            key=lambda entry: (
                order.index(entry.stage_tag)
                if entry.stage_tag in order
                else len(order),
                -entry.item_no,
            )
        )
        return tuple(built), tally

    def _chain_to(self, item_no: int, anchor: int) -> Optional[Tuple[int, ...]]:
        """기점까지의 조상 사슬(가까운 순·기점 포함) — 기점 밖이면 ``None``.

        한 번의 걷기가 두 물음에 답한다: «기점 아래인가»와 «문맥이 무엇인가».
        사슬의 길이가 곧 기점에서 센 이 행의 깊이다.
        """
        chain: List[int] = []
        for ancestor in self._edges.ancestors_current(item_no):
            chain.append(ancestor)
            if ancestor == anchor:
                return tuple(chain)
        return None

    def _gists(
        self, item_no: int, chain: Sequence[int]
    ) -> Tuple[str, ...]:
        """조상 경로의 요지들(위 → 아래) — 루트는 문맥에도 안 나온다.

        물러난 조상은 후계 번호와 함께 보인다 — 물러난 node 아래
        남은 근거 가지의 integration이 리뷰어의 대기로 설 때, 그 경로가 지나는 X가
        이미 대체된 것임을 읽는 쪽이 알아야 한다.
        """
        gists: List[str] = []
        for ancestor in reversed(tuple(chain)):
            if ancestor == ROOT_ITEM_NO:
                continue
            current = self._items.current(ancestor)
            if current is None:  # 조상이 삭제된 트리는 쓰기가 막았어야 한다.
                logger.error(
                    "structural violation — node %d has an ancestor %d "
                    "that is not current",
                    item_no,
                    ancestor,
                )
                continue
            successor = self._projection.successor_of(ancestor)
            if successor is None:
                gists.append(current.gist)
            else:
                gists.append(
                    text(
                        "hook.map_ancestor_superseded",
                        gist=current.gist,
                        successor_no=successor,
                    )
                )
        return tuple(gists)

    def _has_migrated(self, item_no: int) -> bool:
        """«문맥이 과거와 달라졌다»의 신호 — (생성·현재) 부모 쌍의 불일치."""
        pair = self._edges.derivation_of(item_no)
        return pair is not None and pair.has_migrated()

    @staticmethod
    def _within_budget(
        entries: Tuple[TodoEntry, ...], node_budget: Optional[int]
    ) -> Tuple[Tuple[TodoEntry, ...], int]:
        """노드 상한은 **고른 행의 수에만** 걸린다.

        폭주 방지 밸브로 남되 상태를 흐리지 않는다 — 넘친 수는 경계의 진술이
        말하고, 자르는 자리는 지도의 차례 뒤쪽(층 절이 늦고 번호가 오래된 것)이다.
        """
        if node_budget is None or len(entries) <= node_budget:
            return entries, 0
        overflow = len(entries) - node_budget
        logger.error(
            "unresolved leaves — node limit %d dropped %d rows",
            node_budget,
            overflow,
        )
        return entries[:node_budget], overflow

    # ------------------------------------------------------------------ 예산

    def _packed(
        self, entries: Tuple[TodoEntry, ...], max_chars: int
    ) -> Tuple[Tuple[str, ...], Tuple[Notice, ...]]:
        """절마다 담기 — 최상위 하나만 headed·나머지는 fitting.

        ★**고지는 계수만이 아니라 못 실은 항목의 번호를 동반한다**: 계수뿐인
        고지는 «무언가 빠졌다»까지만 말해서 받는 쪽이 무엇을 더 물어야 하는지
        모른다(unknown-unknown). 번호가 붙으면 지목해 다시 부를 수 있다 —
        표기는 대면 봉투의 접힌 범위와 **같은 한 벌**(:func:`~lncontext.body.
        number_ranges.folded`)이라 읽는 규칙이 표면마다 갈리지 않는다.

        번호 꼬리는 예산에 세지 않는다 — 고지는 애초에 블록 예산 밖의 진술이고
        (봉투의 ``notices``·훅의 ``notes``로 따로 나간다), 잘린 것을 말하는 말이
        잘리는 예산에 매이면 규율이 저를 문다.
        """
        grouped: Dict[str, List[TodoEntry]] = {}
        for entry in entries:
            grouped.setdefault(entry.stage_tag, []).append(entry)
        blocks: List[str] = []
        notices: List[Notice] = []
        remaining = max_chars
        for tag in self._process.chain_order():
            section = grouped.get(tag)
            if not section:
                continue
            header = text(
                "hook.map_section_header",
                mark=SECTION_MARK,
                stage_tag=self._process.name_of(tag),
                count=len(section),
            )
            block = self._section_block(header, section, remaining, not blocks)
            if block.is_empty():
                missed = self._numbers(section)
                notices.append(
                    Notice(
                        kind=NOTICE_SECTION_ROWS_DROPPED,
                        values={
                            "stage_tag": tag,
                            "dropped_count": len(section),
                            "dropped_nos": missed,
                            "remaining_chars": remaining,
                        },
                    )
                )
                logger.error(
                    "unresolved leaves — section %s (%d rows) did not fit "
                    "the remaining %d characters: %s",
                    tag,
                    len(section),
                    remaining,
                    missed,
                )
                continue
            blocks.append(block.text())
            # 담긴 줄의 첫 자리는 절 머리다(headed의 선두 · fitting의 첫 줄) —
            # 나머지가 앞에서부터 담긴 행이므로 못 실은 것은 그 뒤 꼬리다.
            carried = len(block.each()) - 1
            if carried < len(section):
                missed = self._numbers(section[carried:])
                notices.append(
                    Notice(
                        kind=NOTICE_SECTION_ROWS_DROPPED,
                        values={
                            "stage_tag": tag,
                            "dropped_count": len(section) - carried,
                            "dropped_nos": missed,
                        },
                    )
                )
                logger.error(
                    "unresolved leaves — section %s dropped %d rows over "
                    "the budget: %s",
                    tag,
                    len(section) - carried,
                    missed,
                )
            remaining = block.spare()
        return tuple(blocks), tuple(notices)

    @staticmethod
    def _section_block(
        header: str, section: Sequence[TodoEntry], budget: int, headed: bool
    ) -> BoundedLines:
        """공통 조상은 절 머리에 한 번. 행 수가 줄거나 길어지면 원형을 쓴다.

        머리는 여전히 한 줄이라 번호 고지의 행 셈은 달라지지 않는다.
        원본 entries와 핀포인트 응답의 조상 경로는 건드리지 않는다.
        """
        def packed(lead: str, shared: int) -> BoundedLines:
            lines = [entry.line(shared) for entry in section]
            return (
                BoundedLines.headed(lead, lines, budget) if headed
                else BoundedLines.fitting([lead, *lines], budget)
            )

        original = packed(header, 0)
        if len(section) < 2:
            return original
        common = list(section[0].ancestor_gists)
        for entry in section[1:]:
            common = common[:next(
                (i for i, pair in enumerate(zip(common, entry.ancestor_gists))
                 if pair[0] != pair[1]),
                min(len(common), len(entry.ancestor_gists)),
            )]
        if not common:
            return original
        compact = packed(
            header + text("hook.map_shared_context", ancestors=CONTEXT_JOINT.join(common)),
            len(common),
        )
        chosen = min(
            (original, compact), key=lambda block: (-len(block.each()), len(block.text()))
        )
        if chosen is compact:
            logger.debug(
                "map shared context — ancestors %d, rows %d -> %d, chars %d -> %d",
                len(common), len(original.each()) - 1, len(compact.each()) - 1,
                len(original.text()), len(compact.text()),
            )
        return chosen

    @staticmethod
    def _numbers(missed: Sequence[TodoEntry]) -> str:
        """못 실은 행들 → 접힌 번호 범위 한 줄(«352,362,395-397»).

        ★**여기서만 접힌 꼴이 값이다**: 번호 목록이 지도의 예산을 먹지 않도록
        범위로 접는 표기이고, 접는 규칙은 대면 봉투의 그 칸과 한 벌이다
        (:func:`~lncontext.body.number_ranges.folded`).
        """
        return folded(entry.item_no for entry in missed)

    @staticmethod
    def _extras(tally: "_Tally", overflow: int) -> Dict[str, int]:
        """행이 되지 못한 잎들의 계수 — **사유마다 제 칸**으로.

        한 계수로 뭉치면 «왜 안 보이나»의 답이 넷 중 어느 것인지 알 수 없다.
        0인 사유는 칸을 안 세운다 — 없는 갈래를 매번 해명하면 그 자리가 잡음이
        된다.
        """
        extras: Dict[str, int] = {}
        if tally.unreachable:
            extras["on_other_chains"] = tally.unreachable
        if tally.outside:
            extras["outside_origin"] = tally.outside
        if tally.too_deep:
            extras["beyond_depth_max"] = tally.too_deep
        if overflow:
            extras["dropped_at_node_max"] = overflow
        return extras

    def _boundary(
        self,
        anchor: int,
        surveyed: int,
        entries: Tuple[TodoEntry, ...],
        tally: _Tally,
        overflow: int,
        fallback: bool,
        roles: RoleSet = UNDECLARED,
    ) -> str:
        """경계의 진술 — 0건이어도(특히 0건이면) 말한다(마지막).

        걸러 낸 것이 없으면 문면은 예전 그대로다 — 없는 갈래·없는 밖을 매번
        해명하면 진술이 잡음이 된다.

        조각도 뼈대도 카탈로그가 짓는다(``notice.todo_*``): 여기서 만드는 것은
        **걸러낸 사유들의 목록**뿐이고, 그 목록이 비었나 아닌가가 뼈대의 키를
        고른다(문면을 f-string으로 잇지 않는다).
        """
        where = (
            text("hook.map_origin_root")
            if anchor == ROOT_ITEM_NO
            else text("hook.map_origin_node", anchor=anchor)
        )
        extras: List[str] = self._role_part(roles)
        if tally.unreachable:
            extras.append(
                text(
                    "hook.map_extra_unreachable",
                    count=tally.unreachable,
                )
            )
        if tally.outside:
            extras.append(
                text("hook.map_extra_outside", count=tally.outside)
            )
        if tally.too_deep:
            extras.append(
                text("hook.map_extra_too_deep", count=tally.too_deep)
            )
        if overflow:
            extras.append(
                text("hook.map_extra_over_node_max", count=overflow)
            )
        if fallback:
            extras.append(text("hook.map_extra_fallback"))
        if not extras:
            return text(
                "hook.map_boundary",
                shown=len(entries),
                where=where,
                surveyed=surveyed,
            )
        return text(
            "hook.map_boundary_with_extras",
            shown=len(entries),
            where=where,
            surveyed=surveyed,
            extra=" · ".join(extras),
        )
