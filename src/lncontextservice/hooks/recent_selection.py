"""recent_selection — 관측 스냅샷에서 **세션 우선**으로 최근 접근을 고른다.

범위를 먼저 가르고 각 범위 안에서 append 차례의 역순으로 최신 경로를 고른다.
전역 최근 N 을 먼저 고른 뒤 세션으로 거르는 방식은 쓰지 않는다 — 그러면 B 의
활동이 A 의 몫을 밀어낸다. 차례는 current → predecessor → other → legacy 이고
경로 상한(:data:`RECENT_PATH_LIMIT`)은 current 와 predecessor 가 합쳐 쓰며 other 와
legacy 는 남는 슬롯만 받는다. 공급은 관측을 더하지도, 파일의 존재·내용을 다시
보지도 않는다.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Set, Tuple

from lncontextservice.hooks.observed_path import OP_WRITE, ObservedPath
from lncontextservice.hooks.observed_paths_file import (
    SNAPSHOT_UNREADABLE,
    ObservationSnapshot,
    latest_per_path_and_op,
    scope_key,
)
from lncontextservice.hooks.session_lineage import Lineage
from lncontextservice.hooks.supply_material import (
    SECTION_CURRENT,
    SECTION_LEGACY,
    SECTION_OTHER,
    SECTION_PREDECESSOR,
    STATUS_EMPTY,
    STATUS_OK,
    STATUS_PARTIAL,
    STATUS_UNAVAILABLE,
    STATUS_UNSCOPED,
    RecentSection,
    ScopedObservations,
)
from lncontextservice.hooks.supply_request import SupplyScope

# 최근 파일 접근 목록의 건수 — **경로별 최신**이라 이 수는 «파일 가짓수»다.
# 20이면 한 작업 구간에서 만진 파일이 대개 다 들어가고, 주입의 꼬리가 지도를
# 밀어낼 만큼 길어지지도 않는다.
RECENT_PATH_LIMIT = 20


def select_recent(
    snapshot: ObservationSnapshot,
    scope: Optional[SupplyScope],
    lineage: Optional[Lineage] = None,
    limit: int = RECENT_PATH_LIMIT,
) -> Tuple[RecentSection, ...]:
    """스냅샷 하나 → 구획 넷. *scope* 가 없으면 current 는 unscoped 이고 나머지는 비운다."""
    if snapshot.status == SNAPSHOT_UNREADABLE:
        return (
            RecentSection(SECTION_CURRENT, STATUS_UNAVAILABLE, detail=snapshot.detail),
            RecentSection(SECTION_PREDECESSOR, STATUS_UNAVAILABLE),
            RecentSection(SECTION_OTHER, STATUS_UNAVAILABLE),
            RecentSection(SECTION_LEGACY, STATUS_UNAVAILABLE),
        )
    if scope is None or not scope.is_known():
        return (
            RecentSection(SECTION_CURRENT, STATUS_UNSCOPED),
            RecentSection(SECTION_PREDECESSOR, STATUS_EMPTY),
            RecentSection(SECTION_OTHER, STATUS_EMPTY),
            RecentSection(SECTION_LEGACY, STATUS_EMPTY),
        )
    grouped = _grouped(snapshot.entries)
    used_paths: Set[str] = set()

    current_rows = grouped.pop(_key(scope), ())
    current = latest_per_path_and_op(current_rows, limit) if current_rows else ()
    used_paths.update(one.path for one in current)
    current_omitted = len({one.path for one in current_rows}) - len({one.path for one in current})
    current_section = RecentSection(
        SECTION_CURRENT,
        _status(bool(current), current_omitted),
        (ScopedObservations(scope, scope.text(), current),) if current else (),
        selected=len({one.path for one in current}),
        omitted=current_omitted,
        detail=PATH_LIMIT_DETAIL if current_omitted else "",
    )

    # 경로 슬롯과 쓰기 보충은 다른 것이다: 이미 실린 경로는 슬롯을 다시
    # 차지하지 않되, 그 경로의 마지막 성공 쓰기가 현재·앞선 구획에 없으면 가장 가까운
    # 선행 세션의 것을 슬롯 없이 원출처와 함께 싣는다.
    written: Set[str] = {one.path for one in current if one.op == OP_WRITE}
    predecessor_groups: List[ScopedObservations] = []
    predecessor_omitted = 0
    predecessor_selected = 0  # 슬롯을 쓴 경로만 — 쓰기 보충은 세지 않는다
    for previous in (lineage.predecessors if lineage is not None else ()):
        rows = grouped.pop(_key(previous), ())
        if not rows:
            continue
        picked, new_paths, omitted = _predecessor_pick(
            rows, limit - len(used_paths), used_paths, written,
        )
        predecessor_omitted += omitted
        predecessor_selected += len(new_paths)
        if picked:
            predecessor_groups.append(ScopedObservations(previous, previous.text(), picked))
            used_paths.update(new_paths)
            written.update(one.path for one in picked if one.op == OP_WRITE)
    predecessor_status = _status(bool(predecessor_groups), predecessor_omitted)
    predecessor_detail = PATH_LIMIT_DETAIL if predecessor_omitted else ""
    if lineage is not None and lineage.truncated:
        predecessor_status = STATUS_PARTIAL
        predecessor_detail = (predecessor_detail + "; " if predecessor_detail else "") + LINEAGE_HOPS_DETAIL
    predecessor_section = RecentSection(
        SECTION_PREDECESSOR, predecessor_status, tuple(predecessor_groups),
        selected=predecessor_selected,
        omitted=predecessor_omitted,
        detail=predecessor_detail,
    )

    other_keys = [key for key in grouped if key[0] and key[1]]
    legacy_keys = [key for key in grouped if not (key[0] and key[1])]
    other_section = _fill(
        SECTION_OTHER, [(key, grouped[key]) for key in other_keys], snapshot.entries,
        limit - len(used_paths),
    )
    taken = sum(len({one.path for one in group.observed}) for group in other_section.groups)
    legacy_section = _fill(
        SECTION_LEGACY, [(key, grouped[key]) for key in legacy_keys], snapshot.entries,
        limit - len(used_paths) - taken,
    )
    return current_section, predecessor_section, other_section, legacy_section


# 구획의 부분 상태가 말하는 사유 — 경로 상한과 계보 홉 상한은 다른 단위다.
PATH_LIMIT_DETAIL = "path limit"
LINEAGE_HOPS_DETAIL = "lineage hop limit"


def _status(has_rows: bool, omitted: int) -> str:
    """선택 단계에서 경로가 빠졌으면 partial 이다 — ok 뒤에 숨기지 않는다."""
    if omitted > 0:
        return STATUS_PARTIAL
    return STATUS_OK if has_rows else STATUS_EMPTY


def _predecessor_pick(
    rows: Sequence[ObservedPath], remaining: int, used_paths: Set[str], written: Set[str],
) -> Tuple[Tuple[ObservedPath, ...], Set[str], int]:
    """선행 세션 한 범위 — (고른 관측, 새로 슬롯을 쓴 경로, 슬롯 부족으로 빠진 경로 수).

    새 경로는 남는 슬롯 안에서 행위별 마지막 관측을 전부 싣고, 이미 실린 경로는 그
    경로의 성공 쓰기가 아직 없을 때만 마지막 쓰기 하나를 슬롯 없이 보충한다.
    """
    picked: List[ObservedPath] = []
    new_paths: Set[str] = set()
    seen: Set[Tuple[str, str]] = set()
    supplemented: Set[str] = set()
    skipped_paths: Set[str] = set()
    for one in reversed(rows):
        if one.path in used_paths:
            if one.op == OP_WRITE and one.path not in written and one.path not in supplemented:
                picked.append(one)
                supplemented.add(one.path)
            continue
        if one.path not in new_paths:
            if len(new_paths) >= max(0, remaining):
                skipped_paths.add(one.path)
                continue
            new_paths.add(one.path)
        key = (one.path, one.op)
        if key in seen:
            continue
        seen.add(key)
        picked.append(one)
    return tuple(picked), new_paths, len(skipped_paths)


def _key(scope: SupplyScope) -> Tuple[str, str, str]:
    return (scope.source_namespace, scope.host, scope.session_id)


def _grouped(
    entries: Sequence[ObservedPath],
) -> Dict[Tuple[str, str, str], Tuple[ObservedPath, ...]]:
    buckets: Dict[Tuple[str, str, str], List[ObservedPath]] = {}
    for one in entries:
        buckets.setdefault(scope_key(one), []).append(one)
    return {key: tuple(rows) for key, rows in buckets.items()}


def _fill(
    kind: str,
    groups: Sequence[Tuple[Tuple[str, str, str], Tuple[ObservedPath, ...]]],
    entries: Sequence[ObservedPath],
    remaining: int,
) -> RecentSection:
    """남는 슬롯에 다른 범위들의 최신을 — 범위·경로·행위별로 접고 최신 경로부터 채운다."""
    members = {key for key, _ in groups}
    if not members:
        return RecentSection(kind, STATUS_EMPTY)
    total_paths = len({(scope_key(one), one.path) for one in entries if scope_key(one) in members})
    if remaining <= 0:
        return RecentSection(kind, STATUS_PARTIAL, omitted=total_paths, detail="no path slots left")
    slots: Set[Tuple[Tuple[str, str, str], str]] = set()
    seen: Set[Tuple[Tuple[str, str, str], str, str]] = set()
    picked: Dict[Tuple[str, str, str], List[ObservedPath]] = {}
    for one in reversed(entries):
        key = scope_key(one)
        if key not in members:
            continue
        slot = (key, one.path)
        if slot not in slots:
            if len(slots) >= remaining:
                continue
            slots.add(slot)
        marker = (key, one.path, one.op)
        if marker in seen:
            continue
        seen.add(marker)
        picked.setdefault(key, []).append(one)
    built: List[ScopedObservations] = []
    for key, rows in picked.items():
        scope = SupplyScope(*key) if key[0] and key[1] else None
        label = scope.text() if scope is not None else key[2]
        built.append(ScopedObservations(scope, label, tuple(rows)))
    omitted = total_paths - len(slots)
    status = STATUS_OK if omitted == 0 else STATUS_PARTIAL
    return RecentSection(
        kind, status, tuple(built), selected=len(slots), omitted=omitted,
        detail=PATH_LIMIT_DETAIL if omitted else "",
    )


__all__ = ["RECENT_PATH_LIMIT", "select_recent"]
