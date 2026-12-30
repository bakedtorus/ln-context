"""세션별 재주입 — 선택·접기·계보·요청의 계약.

훅도 서버도 없이 부품만 본다: 관측 파일 하나·계보 파일 하나·선택기 하나. 두 실행 모드가
같은 부품으로 같은 답을 내야 하므로 여기가 계약의 자리다.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import List

from lncontextservice.hooks.observed_path import OP_READ, OP_READ_CANDIDATE, OP_WRITE, ObservedPath
from lncontextservice.hooks.observed_paths_file import (
    SNAPSHOT_ABSENT,
    SNAPSHOT_OK,
    ObservedPathsFile,
    fold_per_scope,
)
from lncontextservice.hooks.recent_selection import RECENT_PATH_LIMIT, select_recent
from lncontextservice.hooks.session_lineage import (
    LINEAGE_IDEMPOTENT,
    LINEAGE_RECORDED,
    LINEAGE_REFUSED,
    SessionLineageFile,
)
from lncontextservice.hooks.session_supply_notice import SessionSupplyNotice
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
    SupplyMaterial,
)
from lncontextservice.hooks.supply_request import LOCAL_SOURCE, SupplyRequest, SupplyScope
from lncontextservice.surface.session_state import SessionKey

A = SupplyScope(LOCAL_SOURCE, "claude", "A")
B = SupplyScope(LOCAL_SOURCE, "claude", "B")
A_CODEX = SupplyScope(LOCAL_SOURCE, "codex", "A")
A_SERVED = SupplyScope("principal-1", "claude", "A")


def _row(scope: SupplyScope | None, path: str, op: str, at: float, **fields: object) -> ObservedPath:
    if scope is None:
        return ObservedPath(path, op, at, **fields)  # type: ignore[arg-type]
    return ObservedPath(
        path, op, at, session_id=scope.session_id, host=scope.host,
        source_namespace=scope.source_namespace, **fields,  # type: ignore[arg-type]
    )


def _file(tmp_path: Path) -> ObservedPathsFile:
    (tmp_path / ".ln_context").mkdir(exist_ok=True)
    return ObservedPathsFile.beside(str(tmp_path / ".ln_context" / "store.sqlite3"))


def _paths(material_or_sections, kind: str) -> List[str]:  # type: ignore[no-untyped-def]
    sections = material_or_sections.sections if isinstance(material_or_sections, SupplyMaterial) else material_or_sections
    return [one.path for section in sections if section.kind == kind for one in section.observed()]


# ------------------------------------------------------------------ 요청·범위


def test_the_request_carries_reason_and_key_and_the_scope_is_resolved_by_the_site() -> None:
    request = SupplyRequest.for_session("compact", SessionKey("claude", "A"), boundary_event_id="e1")
    assert request.is_scoped()
    assert request.scope(LOCAL_SOURCE) == A
    assert request.scope("principal-1") == A_SERVED
    assert request.as_dict() == {
        "schema_version": 1, "reason": "compact", "host": "claude", "session_id": "A",
        "boundary_event_id": "e1",
    }
    assert SupplyRequest.from_dict(request.as_dict()) == request
    assert SupplyRequest.from_dict({}) is None  # 옛 클라이언트의 빈 요청
    assert not SupplyRequest.for_session("startup", SessionKey("claude", "")).is_scoped()
    assert not SupplyRequest.for_session("resume", SessionKey("claude", "A")).is_scoped()


def test_the_same_session_id_under_another_host_or_principal_is_another_scope(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    sink.append(_row(A, "/a.py", OP_READ, 1.0))
    sink.append(_row(A_CODEX, "/codex.py", OP_READ, 2.0))
    sink.append(_row(A_SERVED, "/served.py", OP_READ, 3.0))

    sections = select_recent(sink.snapshot(), A)

    assert _paths(sections, SECTION_CURRENT) == ["/a.py"]
    assert sorted(_paths(sections, SECTION_OTHER)) == ["/codex.py", "/served.py"]


# ------------------------------------------------------------------ 선택


def test_a_and_b_keep_their_own_operations_on_the_same_path(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    sink.append(_row(A, "/shared.py", OP_WRITE, 1.0))
    sink.append(_row(B, "/shared.py", OP_READ, 2.0))

    for_a = select_recent(sink.snapshot(), A)
    for_b = select_recent(sink.snapshot(), B)

    assert [(one.op) for one in for_a[0].observed()] == [OP_WRITE]
    assert [(one.op) for one in for_a[2].observed()] == [OP_READ]  # B 의 읽기는 참고 구획
    assert [(one.op) for one in for_b[0].observed()] == [OP_READ]
    assert [(one.op) for one in for_b[2].observed()] == [OP_WRITE]


def test_b_flooding_the_log_does_not_push_a_out_of_its_own_section(tmp_path: Path) -> None:
    """전역 최근 20 을 먼저 고른 뒤 거르면 A 가 사라진다 — 범위를 먼저 가른다."""
    sink = _file(tmp_path)
    sink.append(_row(A, "/a-write.py", OP_WRITE, 1.0))
    sink.append(_row(A, "/a-read.py", OP_READ, 2.0))
    for index in range(RECENT_PATH_LIMIT * 2):
        sink.append(_row(B, f"/b-{index}.py", OP_READ, 10.0 + index))

    sections = select_recent(sink.snapshot(), A)

    assert _paths(sections, SECTION_CURRENT) == ["/a-read.py", "/a-write.py"]
    other = sections[2]
    assert other.status == STATUS_PARTIAL and other.selected == RECENT_PATH_LIMIT - 2
    assert other.omitted == RECENT_PATH_LIMIT * 2 - (RECENT_PATH_LIMIT - 2)


def test_a_later_read_does_not_erase_the_last_successful_write(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    sink.append(_row(A, "/x.py", OP_WRITE, 1.0))
    sink.append(_row(A, "/x.py", OP_READ_CANDIDATE, 2.0, outcome="unknown"))

    current = select_recent(sink.snapshot(), A)[0]
    assert {one.op for one in current.observed()} == {OP_WRITE, OP_READ_CANDIDATE}


def test_selection_follows_append_order_not_the_clock(tmp_path: Path) -> None:
    """시계 역행 — 나중에 적힌 줄이 최신이다."""
    sink = _file(tmp_path)
    sink.append(_row(A, "/first.py", OP_READ, 100.0))
    sink.append(_row(A, "/second.py", OP_READ, 1.0))  # 시계가 뒤로 갔다

    current = select_recent(sink.snapshot(), A)[0]
    assert [one.path for one in current.observed()] == ["/second.py", "/first.py"]


def test_version_one_and_two_rows_are_legacy_and_never_the_current_session(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    sink.append(ObservedPath("/v1.py", OP_READ, 1.0))
    sink.append(ObservedPath("/v2.py", OP_READ, 2.0, session_id="A", tool_use_id="t1"))
    sink.append(_row(A, "/v3.py", OP_READ, 3.0))

    sections = select_recent(sink.snapshot(), A)

    assert _paths(sections, SECTION_CURRENT) == ["/v3.py"]
    legacy = sections[3]
    assert sorted(_paths(sections, SECTION_LEGACY)) == ["/v1.py", "/v2.py"]
    assert {group.session_label for group in legacy.groups} == {"", "A"}


def test_an_unscoped_request_supplies_no_recent_accesses(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    sink.append(_row(A, "/a.py", OP_READ, 1.0))
    sections = select_recent(sink.snapshot(), None)
    assert sections[0].status == STATUS_UNSCOPED and not any(s.has_observations() for s in sections)


def test_an_absent_log_is_empty_not_unavailable_and_an_unreadable_one_is_loud(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    assert sink.snapshot().status == SNAPSHOT_ABSENT
    sections = select_recent(sink.snapshot(), A)
    assert sections[0].status == STATUS_EMPTY
    sink.append(_row(A, "/a.py", OP_READ, 1.0))
    assert sink.snapshot().status == SNAPSHOT_OK
    (tmp_path / ".ln_context" / "observed_paths.jsonl").write_text("{broken\n", encoding="utf-8")
    snapshot = sink.snapshot()
    assert snapshot.damaged == 1 and snapshot.status == SNAPSHOT_OK  # 깨진 줄은 세고 계속 간다
    unreadable = select_recent(
        type(snapshot)((), 0, "unreadable", "permission denied"), A
    )
    assert unreadable[0].status == STATUS_UNAVAILABLE and unreadable[0].detail == "permission denied"


# ------------------------------------------------------------------ 접기


def test_folding_keeps_every_session_and_the_last_write_per_path(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    sink.append(_row(A, "/a.py", OP_WRITE, 1.0))
    sink.append(_row(A, "/a.py", OP_READ, 2.0))
    for index in range(3000):
        sink.append(_row(B, f"/b-{index % 1500}.py", OP_READ, 10.0 + index))
    sink.append(ObservedPath("/legacy.py", OP_READ, 5000.0, session_id="v2"))

    assert sink.compact_if_large(threshold=100) is not None

    entries = sink.snapshot().entries
    a_rows = [one for one in entries if one.session_id == "A"]
    assert {one.op for one in a_rows} == {OP_WRITE, OP_READ}  # A 는 그대로다
    assert len({one.path for one in entries if one.session_id == "B"}) == 1000  # B 는 제 한도로
    assert [one.path for one in entries if one.is_legacy()] == ["/legacy.py"]
    assert [one.at for one in entries] == sorted(one.at for one in entries)  # append 차례 보존


def test_folding_does_not_repeat_until_the_threshold_of_new_lines_accumulates(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    for index in range(50):
        sink.append(_row(A, f"/a-{index}.py", OP_READ, float(index)))
    assert sink.compact_if_large(keep=10, threshold=20) is not None
    assert sink.line_count() == 10
    for index in range(15):
        sink.append(_row(A, f"/late-{index}.py", OP_READ, 100.0 + index))
    assert sink.compact_if_large(keep=10, threshold=20) is None  # 문턱만큼 더 쌓이지 않았다
    for index in range(10):
        sink.append(_row(A, f"/later-{index}.py", OP_READ, 200.0 + index))
    assert sink.compact_if_large(keep=10, threshold=20) is not None


def test_fold_per_scope_is_pure_and_keeps_append_order() -> None:
    rows = (
        _row(A, "/a.py", OP_READ, 1.0), _row(B, "/b.py", OP_READ, 2.0),
        _row(A, "/a.py", OP_READ, 3.0), _row(A, "/c.py", OP_WRITE, 4.0),
    )
    kept = fold_per_scope(rows, keep=1)
    assert [(one.session_id, one.path, one.at) for one in kept] == [("B", "/b.py", 2.0), ("A", "/c.py", 4.0)]


def test_concurrent_appends_and_folds_lose_no_last_observation(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    failures: List[BaseException] = []

    def appender(scope: SupplyScope) -> None:
        try:
            for index in range(60):
                assert sink.append(_row(scope, f"/{scope.session_id}-{index}.py", OP_READ, float(index))) is None
        except BaseException as failed:  # noqa: BLE001
            failures.append(failed)

    def folder() -> None:
        try:
            for _ in range(20):
                sink.compact_if_large(keep=30, threshold=10)
        except BaseException as failed:  # noqa: BLE001
            failures.append(failed)

    workers = [threading.Thread(target=appender, args=(A,)), threading.Thread(target=appender, args=(B,)),
               threading.Thread(target=folder)]
    for one in workers:
        one.start()
    for one in workers:
        one.join()

    assert failures == []
    entries = sink.snapshot().entries
    for scope in (A, B):
        latest = max(one.at for one in entries if one.session_id == scope.session_id)
        assert latest == 59.0  # 각 세션의 마지막 관측이 남아 있다


# ------------------------------------------------------------------ 계보


def _lineage(tmp_path: Path) -> SessionLineageFile:
    (tmp_path / ".ln_context").mkdir(exist_ok=True)
    found = SessionLineageFile.beside(str(tmp_path / ".ln_context" / "store.sqlite3"))
    assert found is not None
    return found


def test_a_verified_rotation_is_followed_and_unverified_ones_are_not(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    old = SupplyScope(LOCAL_SOURCE, "hermes", "old")
    new = SupplyScope(LOCAL_SOURCE, "hermes", "new")
    stranger = SupplyScope(LOCAL_SOURCE, "hermes", "stranger")
    sink.append(_row(old, "/old-write.py", OP_WRITE, 1.0))
    sink.append(_row(old, "/shared.py", OP_READ, 2.0))
    sink.append(_row(stranger, "/stranger.py", OP_READ, 3.0))
    sink.append(_row(new, "/shared.py", OP_WRITE, 4.0))
    lineage = _lineage(tmp_path)
    assert lineage.record(old, new, "evt-1", "compact").kind == LINEAGE_RECORDED
    assert lineage.record(old, new, "evt-1", "compact").kind == LINEAGE_IDEMPOTENT

    sections = select_recent(sink.snapshot(), new, lineage.lineage_of(new))

    assert _paths(sections, SECTION_CURRENT) == ["/shared.py"]
    # 선행 세션에서는 현재 구획에 없는 경로만 — 원출처와 함께.
    assert _paths(sections, SECTION_PREDECESSOR) == ["/old-write.py"]
    assert sections[1].groups[0].scope == old
    assert _paths(sections, SECTION_OTHER) == ["/stranger.py"]  # 인계 없는 세션은 참고일 뿐


def test_lineage_refuses_self_cycles_conflicts_and_unknown_keys(tmp_path: Path) -> None:
    lineage = _lineage(tmp_path)
    one = SupplyScope(LOCAL_SOURCE, "hermes", "1")
    two = SupplyScope(LOCAL_SOURCE, "hermes", "2")
    three = SupplyScope(LOCAL_SOURCE, "hermes", "3")
    assert lineage.record(one, one, "e", "compact").kind == LINEAGE_REFUSED
    assert lineage.record(one, two, "", "compact").kind == LINEAGE_REFUSED
    assert lineage.record(SupplyScope("", "hermes", "x"), two, "e", "compact").kind == LINEAGE_REFUSED
    assert lineage.record(one, two, "e1", "compact").kind == LINEAGE_RECORDED
    assert lineage.record(two, three, "e2", "compact").kind == LINEAGE_RECORDED
    assert lineage.record(three, one, "e3", "compact").kind == LINEAGE_REFUSED  # 순환
    assert lineage.record(three, two, "e4", "compact").kind == LINEAGE_REFUSED  # 다른 선행이 이미 있다
    assert lineage.record(
        SupplyScope("other-principal", "hermes", "9"), three, "e5", "compact"
    ).kind == LINEAGE_REFUSED  # 출처가 다르다
    walked = lineage.lineage_of(three)
    assert [one.session_id for one in walked.predecessors] == ["2", "1"] and not walked.truncated
    assert lineage.lineage_of(three, hops=1).truncated is True


# ------------------------------------------------------------------ 출력


def test_notes_only_material_is_not_silent() -> None:
    text = SessionSupplyNotice(SupplyMaterial(notes=("The map could not be read: boom",))).text()
    assert "The map could not be read: boom" in text


def test_the_status_of_an_unscoped_supply_is_spoken() -> None:
    from lncontextservice.hooks.supply_material import RecentSection

    text = SessionSupplyNotice(
        SupplyMaterial(sections=(RecentSection(SECTION_CURRENT, STATUS_UNSCOPED),))
    ).text()
    assert "scope unconfirmed" in text


def test_the_wire_form_round_trips_sections_and_scope(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    sink.append(_row(A, "/a.py", OP_WRITE, 1.0))
    sink.append(_row(B, "/b.py", OP_READ, 2.0))
    sections = select_recent(sink.snapshot(), A)
    material = SupplyMaterial(open_work="map", sections=sections, reason="compact", applied_scope=A)

    parsed = SupplyMaterial.from_wire(json.loads(json.dumps(material.as_wire())))

    assert parsed.applied_scope == A and parsed.reason == "compact"
    assert _paths(parsed, SECTION_CURRENT) == ["/a.py"] and _paths(parsed, SECTION_OTHER) == ["/b.py"]
    assert parsed.sections[0].status == STATUS_OK


# ------------------------------------------------------------------ 검토 보완


def test_a_predecessors_last_write_is_supplemented_even_when_the_path_is_current(tmp_path: Path) -> None:
    """같은 파일을 새 세션이 읽었어도 선행 세션의 마지막 성공 쓰기는 원출처와 함께 실린다."""
    sink = _file(tmp_path)
    old = SupplyScope(LOCAL_SOURCE, "hermes", "old")
    older = SupplyScope(LOCAL_SOURCE, "hermes", "older")
    new = SupplyScope(LOCAL_SOURCE, "hermes", "new")
    sink.append(_row(older, "/same.py", OP_WRITE, 0.5))
    sink.append(_row(old, "/same.py", OP_WRITE, 1.0))
    sink.append(_row(old, "/same.py", OP_READ, 1.5))
    sink.append(_row(new, "/same.py", OP_READ, 2.0))
    lineage = _lineage(tmp_path)
    assert lineage.record(older, old, "e0", "compact").kind == LINEAGE_RECORDED
    assert lineage.record(old, new, "e1", "compact").kind == LINEAGE_RECORDED

    sections = select_recent(sink.snapshot(), new, lineage.lineage_of(new))

    assert [(one.op) for one in sections[0].observed()] == [OP_READ]
    predecessor = sections[1]
    assert [(g.scope, [o.op for o in g.observed]) for g in predecessor.groups] == [(old, [OP_WRITE])]
    assert predecessor.selected == 0  # 보충은 경로 슬롯을 쓰지 않는다
    assert predecessor.status == STATUS_OK


def test_the_write_supplement_does_not_need_a_free_path_slot(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    old = SupplyScope(LOCAL_SOURCE, "hermes", "old")
    new = SupplyScope(LOCAL_SOURCE, "hermes", "new")
    sink.append(_row(old, "/w.py", OP_WRITE, 1.0))
    for index in range(RECENT_PATH_LIMIT):
        sink.append(_row(new, f"/n-{index}.py", OP_READ, 10.0 + index))
    sink.append(_row(new, "/w.py", OP_READ, 50.0))
    lineage = _lineage(tmp_path)
    lineage.record(old, new, "e1", "compact")

    sections = select_recent(sink.snapshot(), new, lineage.lineage_of(new))

    assert sections[0].status == STATUS_PARTIAL and sections[0].omitted == 1  # 21 경로 중 1 빠짐
    assert _paths(sections, SECTION_PREDECESSOR) == ["/w.py"]
    assert sections[1].observed()[0].op == OP_WRITE


def test_omitted_paths_make_the_section_partial_and_the_text_says_so(tmp_path: Path) -> None:
    """경로 상한으로 빠진 수는 문면에서 사라지지 않는다."""
    sink = _file(tmp_path)
    for index in range(RECENT_PATH_LIMIT + 1):
        sink.append(_row(A, f"/a-{index}.py", OP_READ, float(index)))
    sections = select_recent(sink.snapshot(), A)
    assert sections[0].status == STATUS_PARTIAL and sections[0].omitted == 1

    text = SessionSupplyNotice(SupplyMaterial(sections=sections, applied_scope=A)).text()
    assert "this session: 1 path(s) not shown (path limit)" in text


def test_predecessor_partial_distinguishes_path_limit_from_lineage_hops(tmp_path: Path) -> None:
    sink = _file(tmp_path)
    old = SupplyScope(LOCAL_SOURCE, "hermes", "old")
    new = SupplyScope(LOCAL_SOURCE, "hermes", "new")
    for index in range(RECENT_PATH_LIMIT):
        sink.append(_row(new, f"/n-{index}.py", OP_READ, 10.0 + index))
    sink.append(_row(old, "/left-out.py", OP_READ, 1.0))
    lineage = _lineage(tmp_path)
    lineage.record(old, new, "e1", "compact")

    sections = select_recent(sink.snapshot(), new, lineage.lineage_of(new))
    assert sections[1].status == STATUS_PARTIAL and sections[1].omitted == 1
    assert sections[1].detail == "path limit"

    truncated = select_recent(sink.snapshot(), new, lineage.lineage_of(new, hops=0))
    assert truncated[1].status == STATUS_PARTIAL and "lineage hop limit" in truncated[1].detail


def test_status_lines_stay_inside_the_character_budget(monkeypatch) -> None:
    """상태 줄도 예산 안이다 — 넘치면 줄이고, 그마저 안 되면 떨어뜨린 수를 남긴다."""
    from lncontextservice.hooks import session_supply_notice
    from lncontextservice.hooks.supply_material import RecentSection

    long_detail = "x" * 400
    sections = tuple(
        RecentSection(kind, STATUS_UNAVAILABLE, detail=long_detail)
        for kind in (SECTION_CURRENT, SECTION_PREDECESSOR, SECTION_OTHER, SECTION_LEGACY)
    )
    material = SupplyMaterial(sections=sections, applied_scope=A)
    for budget in (100, 200, 400, 1000):
        monkeypatch.setattr(session_supply_notice, "RECENT_ACCESS_MAX_CHARS", budget)
        block = SessionSupplyNotice(material)._recent_block()
        assert len(block) <= budget, (budget, len(block))
        assert "x" * 200 not in block  # 상세는 잘린다 — 원문은 일지의 것이다
    monkeypatch.setattr(session_supply_notice, "RECENT_ACCESS_MAX_CHARS", 100)
    assert "Dropped" in SessionSupplyNotice(material)._recent_block()


def test_lineage_edges_are_never_evicted_by_the_cap(tmp_path: Path, monkeypatch) -> None:
    """상한을 넘어도 사용 중인 인계가 조용히 사라지지 않는다."""
    from lncontextservice.hooks import session_lineage

    monkeypatch.setattr(session_lineage, "MAX_EDGES", 3)
    lineage = _lineage(tmp_path)
    a = SupplyScope(LOCAL_SOURCE, "hermes", "A")
    b = SupplyScope(LOCAL_SOURCE, "hermes", "B")
    assert lineage.record(a, b, "e0", "compact").kind == LINEAGE_RECORDED
    for index in range(5):
        lineage.record(
            SupplyScope(LOCAL_SOURCE, "hermes", f"p{index}"),
            SupplyScope(LOCAL_SOURCE, "hermes", f"c{index}"), f"e{index + 1}", "compact",
        )
    walked = lineage.lineage_of(b)
    assert [one.session_id for one in walked.predecessors] == ["A"] and not walked.truncated


def test_a_lineage_hop_limit_alone_is_spoken_in_the_text(tmp_path: Path) -> None:
    """경로 생략 0 이어도 홉 상한의 partial 은 문면에 선다 — 단독·동시 둘 다."""
    sink = _file(tmp_path)
    lineage = _lineage(tmp_path)
    chain = [SupplyScope(LOCAL_SOURCE, "hermes", f"s{index}") for index in range(4)]
    for older, newer in zip(chain, chain[1:]):
        assert lineage.record(older, newer, f"e-{newer.session_id}", "compact").kind == LINEAGE_RECORDED
    sink.append(_row(chain[0], "/old.py", OP_READ, 1.0))
    current = chain[-1]

    alone = select_recent(sink.snapshot(), current, lineage.lineage_of(current, hops=1))
    assert alone[1].status == STATUS_PARTIAL and alone[1].omitted == 0
    text = SessionSupplyNotice(SupplyMaterial(sections=alone, applied_scope=current)).text()
    assert "predecessor sessions: not followed to the end (lineage hop limit)" in text

    for index in range(RECENT_PATH_LIMIT + 1):
        sink.append(_row(chain[2], f"/p-{index}.py", OP_READ, 10.0 + index))
    both = select_recent(sink.snapshot(), current, lineage.lineage_of(current, hops=1))
    assert both[1].status == STATUS_PARTIAL and both[1].omitted == 1
    text = SessionSupplyNotice(SupplyMaterial(sections=both, applied_scope=current)).text()
    assert "predecessor sessions: 1 path(s) not shown (path limit; lineage hop limit)" in text
