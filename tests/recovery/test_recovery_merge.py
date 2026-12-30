"""복구 병합의 수용 시험.

무대: 실 저장소 둘. «홈»(원본)에는 겹치는 번호 공간 위에 게임 프로젝트의 세대 하나와
그 아래 — 수정 판·재분류·대체·재배치·과거 판 인용·열린 초안 — 그리고 편입되면 안
되는 타 프로젝트 세대 하나가 산다. «게임»(대상)에는 제 기록이 이미 있고 번호가
원본과 겹친다. 원본을 내보내 대상 옆에 등록하고, 문 다섯을 표면으로 지나며 계획 →
검토 → 적용 → 역대응 검사를 돈다.
"""

from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    GENERATION,
    STRUCTURE,
    FakeEmbedder,
    SurfaceStage,
)

from lncontext.body.schema import (
    INDEX_STATE_VERIFIED,
    PROVENANCE_CORRESPONDED,
    PROVENANCE_IMPORTED,
    RECOVERY_PROVENANCE_TABLE,
    RECOVERY_RECEIPT_TABLE,
)
from lncontext.interface_text import (
    REASON_MAPPING_CONFLICT,
    REASON_STALE_PLAN,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_NOT_RECOVERABLE,
    REFUSAL_USE_OTHER_TOOL,
)
from lncontext.recovery.cli import ADD_SOURCE, LIST_SOURCES, main as recovery_main
from lncontext.recovery.merge_plan import (
    CLASS_DEFERRED,
    CLASS_IDENTICAL,
    CLASS_REVIEW,
    DECISION_ADD_UNDER,
    REASON_EMBEDDING_UNAVAILABLE,
    REASON_SCOPE_DEPENDENCY,
    STATE_NEEDS_REVIEW,
    STATE_READY,
    STATE_VERIFIED,
    RecoveryLedger,
    ReviewBudget,
)
from lncontext.recovery.source_registry import SourceRegistry
from lncontextservice.surface.call_attribution import CallerResolution, attributed_as
from lncontextservice.surface.recovery_surface import RecoverySurface
from lncontext.store.sqlite_database import open_database


# ------------------------------------------------------------------ 무대


@pytest.fixture
def home(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "home" / ".ln_context" / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


@pytest.fixture
def game(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "game" / ".ln_context" / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _rows(database: str, sql: str) -> List[Tuple[Any, ...]]:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


def _revision_rows(database: str) -> List[Tuple[Any, ...]]:
    return _rows(
        database,
        "SELECT item_no, ordinal, verb, stage_id, gist, body, hex(body_digest), knot_ref,"
        " disposition, note, captured_at, actor, caller_key FROM item_revision"
        " ORDER BY item_no, ordinal",
    )


class Home:
    """원본 무대의 좌표 — 시험이 번호를 손으로 세지 않게."""

    def __init__(self, stage: SurfaceStage) -> None:
        self.stage = stage
        # 공용 세대 — 대상에도 같은 글이 서서 «동일 이력»의 상대가 된다.
        self.shared = stage.number_of("공용 세대", GENERATION, body="두 저장소가 같은 글로 시작한다")
        # 게임 세대와 그 아래 — 복구 범위.
        self.game = stage.number_of("게임 세대", GENERATION, body="게임의 기록이 홈에 잘못 눕었다")
        self.concept = stage.number_of("놓기 컨셉", CONCEPT, self.game, body="격자 위에 건물을 놓는다")
        self.design = stage.number_of("놓기 구조", STRUCTURE, self.concept, body="격자 강제 모듈과 자유 배치 모듈")
        # 과거 판 인용의 상대 — 인용 뒤에 수정된다.
        self.cited = stage.number_of("생산 컨셉", CONCEPT, self.game, body="공정이 틱마다 산출한다")
        self.citing = stage.number_of(
            "생산 구조", STRUCTURE, self.cited, body="산출 모듈은 공정 틱 처리와 갈린다",
            responses={self.design: "related"},
        )
        # 수정 판 둘: 대체(리프 대체)와 재분류·재배치.
        # 근거는 후계보다 먼저 선다. 옛 저장의 changed 판으로 세워
        # 복구 병합이 저장 어휘를 그대로 옮기는지도 함께 문다.
        verdict = stage.verdict_under(self.citing, prefix="근거", verdict="changed")
        old = stage.number_of("옛 동작", BEHAVIOUR, self.design, body="옛 동작의 본문 가나다")
        new = stage.number_of("새 동작", BEHAVIOUR, self.design, body="새 동작의 본문 가나다")
        superseded = stage.write.supersede_node_by_newer_leaf(
            {
                "node_no": old, "leaf_no": new,
                "target_expected_body_text": "옛 동작의 본문 가나다",
                "successor_expected_body_text": "새 동작의 본문 가나다",
                "reason_no": verdict, "author_text": "시험",
            }
        )
        assert superseded["ok"], superseded
        self.old, self.new, self.verdict = old, new, verdict
        moved = stage.number_of("잘못 놓인 구조", STRUCTURE, self.cited, body="놓기 아래로 옮겨질 구조")
        relocated = stage.write.move_subtree_if_none_resolved(
            {
                "node_no": moved, "new_parent_no": self.concept,
                "expected_body_text": "놓기 아래로 옮겨질 구조",
                "reason_text": "생산이 아니라 놓기의 것이다", "author_text": "시험",
            }
        )
        assert relocated["ok"], relocated
        self.moved = moved
        # 열린 초안 — 대상에서 활성화되면 안 된다.
        draft = stage.draft("열린 초안", CONCEPT, self.game)
        assert draft["ok"], draft
        self.draft_no = draft["result"]["draft_no"]
        # 타 프로젝트 세대 — 범위 밖. 그 아래 항목 하나가 게임 쪽을 인용한다 — 그
        # 항목을 뿌리로 주면 범위 밖 의존이라 보류다.
        self.other = stage.number_of("다른 프로젝트 세대", GENERATION, body="홈의 다른 프로젝트")
        self.other_concept = stage.number_of("다른 컨셉", CONCEPT, self.other, body="다른 프로젝트의 컨셉")
        self.crossing = stage.number_of(
            "경계를 넘는 컨셉", CONCEPT, self.other, body="게임의 놓기 구조를 인용한다",
            responses={self.design: "related"},
        )
        self.database = stage.assembly.database_path()
        assert self.database is not None

    def export(self) -> Path:
        answered = self.stage.assembly.archive().export({})
        assert answered["ok"], answered
        return Path(answered["result"]["directory"])


def _prepare_game(stage: SurfaceStage) -> Dict[str, int]:
    shared = stage.number_of("공용 세대", GENERATION, body="두 저장소가 같은 글로 시작한다")
    own = stage.number_of("게임 본 세대", GENERATION, body="게임의 제 기록")
    own_concept = stage.number_of("제 컨셉", CONCEPT, own, body="게임 저장소에 원래 있던 컨셉")
    return {"shared": shared, "own": own, "own_concept": own_concept}


def _register(game: SurfaceStage, export: Path, name: str = "home") -> str:
    database = game.assembly.database_path()
    assert database is not None
    sink = io.StringIO()
    code = recovery_main([ADD_SOURCE, str(Path(database).parent), name, str(export)], sink=sink)
    assert code == 0, sink.getvalue()
    return sink.getvalue()


def _recovery(game: SurfaceStage):
    return game.assembly.recovery()


def _planned(home: Home, game: SurfaceStage, roots: List[int]) -> Dict[str, Any]:
    answered = _recovery(game).plan_recovery_merge({"source_name": "home", "scope_root_nos": roots})
    assert answered["ok"], answered
    return answered["result"]


def _decided_ready(home: Home, game: SurfaceStage, coordinates: Dict[str, int]) -> Dict[str, Any]:
    plan = _planned(home, game, [home.game])
    assert plan["state_tag"] == STATE_NEEDS_REVIEW
    review = _recovery(game).get_recovery_merge({"recovery_id": plan["recovery_id"], "section_tag": "review"})
    assert review["ok"], review
    (bundle,) = review["result"]["bundles"]
    assert bundle["top_no"] == home.game
    assert bundle["evidence"]["top_summary_text"] == "게임 세대"
    decided = _recovery(game).decide_recovery_bundle(
        {
            "recovery_id": plan["recovery_id"], "plan_version": plan["plan_version"],
            "bundle_id": bundle["bundle_id"], "decision_tag": DECISION_ADD_UNDER,
            "target_parent_no": 0, "reason_text": "게임 세대는 게임 저장소의 뿌리 아래가 제자리다",
        }
    )
    assert decided["ok"], decided
    assert decided["result"]["state_tag"] == STATE_READY
    assert decided["result"]["applied_flag"] is True
    return decided["result"]


# ------------------------------------------------------------------ 등록


def test_the_console_adds_a_source_and_repeats_only_a_continuous_snapshot(
    home: SurfaceStage, game: SurfaceStage, tmp_path: Path
) -> None:
    layout = Home(home)
    export = layout.export()
    first = _register(game, export)
    assert "added — home as src-" in first
    game_database = game.assembly.database_path()
    assert game_database is not None
    registry = SourceRegistry(Path(game_database).parent)
    record = registry.record("home")
    # 같은 스냅샷을 다시 — 같은 출처, 같은 digest.
    assert _register(game, export).startswith("added — home as " + record.source_id)
    # 원본이 자라도 연속이면 같은 출처다.
    home.number_of("뒤에 더한 컨셉", CONCEPT, layout.game)
    grown = layout.export()
    assert _register(game, grown).startswith("added — home as " + record.source_id)
    assert registry.record("home").previous_digests == (record.snapshot_digest,)
    # 다른 저장소의 내보내기를 같은 이름으로 — 연속성이 깨져 거절이다.
    other = SurfaceStage(str(tmp_path / "other" / ".ln_context" / "store.sqlite3"))
    try:
        other.number_of("전혀 다른 세대", GENERATION)
        foreign = Path(other.assembly.archive().export({})["result"]["directory"])
        sink = io.StringIO()
        code = recovery_main([ADD_SOURCE, str(Path(game_database).parent), "home", str(foreign)], sink=sink)
        assert code == 1 and "refused" in sink.getvalue()
        assert registry.record("home").source_id == record.source_id
    finally:
        other.close()
    sink = io.StringIO()
    assert recovery_main([LIST_SOURCES, str(Path(game_database).parent)], sink=sink) == 0
    assert record.source_id in sink.getvalue()


def test_a_sqlite_file_is_accepted_as_a_source_by_exporting_it_read_only(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    sink = io.StringIO()
    game_database = game.assembly.database_path()
    assert game_database is not None
    code = recovery_main([ADD_SOURCE, str(Path(game_database).parent), "home-db", layout.database], sink=sink)
    assert code == 0, sink.getvalue()
    registry = SourceRegistry(Path(game_database).parent)
    _, snapshot = registry.snapshot("home-db")
    assert layout.game in snapshot.nodes()


# ------------------------------------------------------------------ 계획


def test_planning_classifies_bundles_and_never_declares_independence_before_calibration(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    _prepare_game(game)
    _register(game, layout.export())

    plan = _planned(layout, game, [layout.game, layout.shared, layout.crossing])

    by_top = {row["top_no"]: row for row in plan["bundles"]}
    # 공용 세대: 대상에 같은 이력이 있다 — 동일, 결정 없이 재사용.
    assert by_top[layout.shared]["classification_tag"] == CLASS_IDENTICAL
    # 게임 세대: 관련 후보가 없어도 보정 전이라 검토다.
    assert by_top[layout.game]["classification_tag"] == CLASS_REVIEW
    assert by_top[layout.game]["reason_tag"] in ("independence_unconfirmed", "related_candidates")
    assert by_top[layout.game]["similarity"]["candidates"]
    # 경계 간선은 상위의 생성·현재 부모(뿌리 0) 둘뿐 — 뿌리는 언제나 대응된다.
    assert by_top[layout.game]["boundary_count"] == 2
    # 경계를 넘는 컨셉: 부모(다른 프로젝트 세대)와 인용 대상이 범위 밖이다 — 인용
    # 대상은 게임 묶음이 편입되면 풀리지만 부모는 대응이 없으니 검토다.
    assert by_top[layout.crossing]["classification_tag"] in (CLASS_REVIEW, CLASS_DEFERRED)
    assert plan["state_tag"] == STATE_NEEDS_REVIEW
    assert plan["counts"]["corresponded_node_count"] == 1  # 공용 세대


def test_a_bundle_citing_outside_the_scope_is_deferred_not_imported(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    _prepare_game(game)
    _register(game, layout.export())

    plan = _planned(layout, game, [layout.crossing])

    (bundle,) = plan["bundles"]
    assert bundle["classification_tag"] == CLASS_DEFERRED
    assert bundle["reason_tag"] == REASON_SCOPE_DEPENDENCY
    assert plan["state_tag"] == "deferred"
    applied = _recovery(game).apply_recovery_merge({"recovery_id": plan["recovery_id"], "plan_digest": plan["plan_digest"]})
    assert not applied["ok"]
    assert applied["rejection"]["faults"][0]["code"] == REFUSAL_FIX_ARGUMENT


def test_an_unavailable_embedder_defers_instead_of_declaring_independence(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    _prepare_game(game)
    _register(game, layout.export())
    assert isinstance(game.embedder, FakeEmbedder)
    game.embedder.fails = True
    try:
        plan = _planned(layout, game, [layout.game])
    finally:
        game.embedder.fails = False
    (bundle,) = plan["bundles"]
    assert bundle["classification_tag"] == CLASS_DEFERRED
    assert bundle["reason_tag"] == REASON_EMBEDDING_UNAVAILABLE


def test_unsupported_history_is_refused_with_its_place_and_no_plan_is_written(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    _prepare_game(game)
    export = layout.export()
    # 판 서수에 빈틈을 낸 보관물 — 지원하지 않는 이력.
    rewritten = []
    for line in (export / "item_revision.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record["item_no"] == layout.design:
            record["ordinal"] = 2
        rewritten.append(json.dumps(record, ensure_ascii=False))
    (export / "item_revision.jsonl").write_text("\n".join(rewritten) + "\n", encoding="utf-8")
    _register(game, export, name="broken")

    answered = _recovery(game).plan_recovery_merge({"source_name": "broken", "scope_root_nos": [layout.game]})

    assert not answered["ok"]
    (fault,) = answered["rejection"]["faults"]
    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == "unsupported_history"
    assert fault["node_no"] == layout.design
    game_database = game.assembly.database_path()
    assert game_database is not None
    assert RecoveryLedger(Path(game_database).parent).recovery_ids() == ()


# ------------------------------------------------------------------ 검토·적용


def test_the_whole_flow_keeps_every_revision_edge_and_original_time(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    game_database = game.assembly.database_path()
    assert game_database is not None
    target_before = _revision_rows(game_database)
    source_before = _revision_rows(layout.database)

    ready = _decided_ready(layout, game, coordinates)
    applied = _recovery(game).apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})

    assert applied["ok"], applied
    result = applied["result"]
    assert result["state_tag"] == STATE_VERIFIED
    assert result["receipt"]["index_state_tag"] == INDEX_STATE_VERIFIED
    assert result["already_applied_flag"] is False
    assert result["first_new_no"] > max(row[0] for row in target_before)
    # 대상의 옛 행과 원본은 그대로다.
    assert _revision_rows(game_database)[: len(target_before)] == target_before
    assert _revision_rows(layout.database) == source_before
    # 역대응 검사 — 편입된 모든 판이 원본과 같다(번호·근거만 번역).
    mapping = _recovery(game).get_recovery_merge({"recovery_id": ready["recovery_id"], "section_tag": "mapping"})["result"]["mapping_rows"]
    to_target = {row["source_no"]: row["target_no"] for row in mapping}
    imported = {row["source_no"] for row in mapping if row["kind_tag"] == PROVENANCE_IMPORTED}
    assert layout.game in imported and layout.crossing not in imported  # 범위 밖이다
    assert layout.draft_no not in to_target
    source_by_no: Dict[int, List[Tuple[Any, ...]]] = {}
    for row in source_before:
        source_by_no.setdefault(row[0], []).append(row)
    target_by_no: Dict[int, List[Tuple[Any, ...]]] = {}
    for row in _revision_rows(game_database):
        target_by_no.setdefault(row[0], []).append(row)
    for source_no in imported:
        theirs = target_by_no[to_target[source_no]]
        assert len(theirs) == len(source_by_no[source_no]), source_no
        for mine, translated in zip(source_by_no[source_no], theirs):
            assert translated[1:7] == mine[1:7]  # ordinal · verb · tag · gist · body · digest
            expected_knot = None if mine[7] is None else to_target[mine[7]]
            assert translated[7] == expected_knot
            assert translated[8:] == mine[8:]  # disposition · note · captured_at · actor · caller_key
    # 옛 저장의 changed 판은 저장 어휘라 병합이 그대로 옮긴다.
    assert layout.verdict in imported
    assert target_by_no[to_target[layout.verdict]][0][8] == "changed"
    # 간선: 과거 판 인용의 서수 보존 · 대체 병립과 근거 · 재배치 이행의 사유·시각.
    # related 답은 제 표의 related 연결로 누웠고, 편입이 번호를 번역해 그대로 옮긴다.
    related = _rows(game_database, "SELECT from_no, to_no, target_ordinal FROM related_link")
    assert (to_target[layout.citing], to_target[layout.design], 1) in related
    parallels = _rows(game_database, "SELECT from_no, to_no, attr, ground_knot FROM parallel")
    assert (to_target[layout.new], to_target[layout.old], "supersedes", to_target[layout.verdict]) in parallels
    migrations = _rows(game_database, "SELECT child_no, old_parent, new_parent, cause, reason FROM derivation_migration")
    assert (to_target[layout.moved], to_target[layout.cited], to_target[layout.concept], "relocation", "생산이 아니라 놓기의 것이다") in migrations
    derivation = dict((child, (born, current)) for child, born, current in _rows(game_database, "SELECT item_no, born_parent, current_parent FROM derivation"))
    assert derivation[to_target[layout.moved]] == (to_target[layout.cited], to_target[layout.concept])
    assert derivation[to_target[layout.game]] == (0, 0)
    # 예약 원장은 옮기지 않는다 — 원본의 열린 초안이 대상에서 살아나지 않는다.
    reservations = _rows(game_database, "SELECT res_no FROM reservation_event")
    assert all(row[0] <= max(r[0] for r in target_before) or row[0] < result["first_new_no"] for row in reservations)
    # 출처 역조회.
    origin = _recovery(game).get_recovery_origin({"node_no": to_target[layout.concept]})["result"]
    assert origin["origin_state_tag"] == "imported"
    assert origin["origins"][0]["source_no"] == layout.concept
    assert origin["origins"][0]["source_name"] == "home"
    native = _recovery(game).get_recovery_origin({"node_no": coordinates["own_concept"]})["result"]
    assert native["origin_state_tag"] == "none"
    # 편입된 항목이 보통 문으로 읽히고 검색된다.
    read = game.read.get_nodes({"node_nos": [to_target[layout.concept]]})
    assert read["ok"] and read["result"]["entries"][0]["item"]["summary_text"] == "놓기 컨셉"
    found = game.read.retrieve_nodes({"query_text": "격자 위에 건물을 놓는다"})
    assert found["ok"]
    assert to_target[layout.concept] in found["result"]["node_nos"]
    # 같은 계획의 재호출은 영수증을 돌려주고 다시 쓰지 않는다.
    again = _recovery(game).apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    assert again["ok"] and again["result"]["already_applied_flag"] is True
    assert _rows(game_database, f"SELECT COUNT(*) FROM {RECOVERY_RECEIPT_TABLE}") == [(1,)]
    # 같은 원본 범위를 다시 계획하는 것은 거절 — 이미 이 저장소에 있다.
    replanned = _recovery(game).plan_recovery_merge({"source_name": "home", "scope_root_nos": [layout.game]})
    assert not replanned["ok"]
    assert replanned["rejection"]["faults"][0]["reason_tag"] == REASON_MAPPING_CONFLICT
    # 결과 구획은 보류 수를 함께 말한다 — 일부 복구를 전체 완료로 소개하지 않는다.
    outcome = _recovery(game).get_recovery_merge({"recovery_id": ready["recovery_id"], "section_tag": "result"})["result"]
    assert outcome["state_tag"] == STATE_VERIFIED
    assert outcome["deferred_bundle_count"] == 0  # 경계 컨셉은 묶음이 아니라 구성원이었다


def test_a_merge_carries_the_source_revisions_caller_not_the_merging_one(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    """병합된 판의 호출자 칸은 원본 판의 것이다 — 병합을 부른 호출자가 아니다."""
    with attributed_as(CallerResolution(caller_key="claude:home-sess/agent:writer")):
        layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    game_database = game.assembly.database_path()
    assert game_database is not None
    source = {(row[0], row[1]): row[12] for row in _revision_rows(layout.database)}
    assert source[(layout.concept, 1)] == "claude:home-sess/agent:writer"

    ready = _decided_ready(layout, game, coordinates)
    with attributed_as(CallerResolution(caller_key="codex:merger")):
        applied = _recovery(game).apply_recovery_merge(
            {"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]}
        )
    assert applied["ok"], applied

    mapping = _recovery(game).get_recovery_merge(
        {"recovery_id": ready["recovery_id"], "section_tag": "mapping"}
    )["result"]["mapping_rows"]
    imported = {row["source_no"]: row["target_no"] for row in mapping
                if row["kind_tag"] == PROVENANCE_IMPORTED}
    target = {(row[0], row[1]): row[12] for row in _revision_rows(game_database)}
    carried = [target[(imported[no], ordinal)] for (no, ordinal) in source if no in imported]
    assert carried and set(carried) == {"claude:home-sess/agent:writer"}
    assert "codex:merger" not in target.values()


def test_a_store_that_moved_after_planning_makes_the_plan_stale_and_keeps_the_budget(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    ready = _decided_ready(layout, game, coordinates)
    # 동시 정상 등록 — 계획 뒤에 대상이 움직였다.
    game.number_of("그 사이에 누운 컨셉", CONCEPT, coordinates["own"])

    stale = _recovery(game).apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})

    assert not stale["ok"]
    (fault,) = stale["rejection"]["faults"]
    assert fault["code"] == REFUSAL_USE_OTHER_TOOL
    assert fault["tool"] == "plan_recovery_merge"
    assert fault["reason_tag"] == REASON_STALE_PLAN
    game_database = game.assembly.database_path()
    assert game_database is not None
    assert _rows(game_database, f"SELECT COUNT(*) FROM {RECOVERY_RECEIPT_TABLE}") == [(0,)]
    # 다시 계획하면 결정과 예산이 이어지고 곧바로 ready 다.
    replanned = _recovery(game).plan_recovery_merge(fault["arguments"])
    assert replanned["ok"], replanned
    assert replanned["result"]["recovery_id"] == ready["recovery_id"]
    assert replanned["result"]["plan_version"] == ready["plan_version"] + 1
    assert replanned["result"]["state_tag"] == STATE_READY
    assert replanned["result"]["budget"]["bundles_reviewed"] == 1
    applied = _recovery(game).apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": replanned["result"]["plan_digest"]})
    assert applied["ok"], applied


def test_an_old_digest_and_a_pending_review_are_refused_before_the_lock(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    _prepare_game(game)
    _register(game, layout.export())
    plan = _planned(layout, game, [layout.game])

    pending = _recovery(game).apply_recovery_merge({"recovery_id": plan["recovery_id"], "plan_digest": plan["plan_digest"]})
    (fault,) = pending["rejection"]["faults"]
    assert fault["code"] == REFUSAL_USE_OTHER_TOOL and fault["tool"] == "decide_recovery_bundle"
    assert fault["expected"] == [row["bundle_id"] for row in plan["bundles"]]

    wrong = _recovery(game).apply_recovery_merge({"recovery_id": plan["recovery_id"], "plan_digest": "0" * 64})
    (fault,) = wrong["rejection"]["faults"]
    assert fault["code"] == REFUSAL_USE_OTHER_TOOL  # 미결이 먼저다 — digest 는 그 뒤의 물음
    unknown = _recovery(game).get_recovery_merge({"recovery_id": "rec-0000000000000000"})
    assert unknown["rejection"]["faults"][0]["argument_name"] == "recovery_id"


def test_decisions_are_validated_counted_once_and_survive_a_restart(
    home: SurfaceStage, game: SurfaceStage, tmp_path: Path
) -> None:
    layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    plan = _planned(layout, game, [layout.game])
    (bundle,) = plan["bundles"]
    base = {"recovery_id": plan["recovery_id"], "plan_version": plan["plan_version"], "bundle_id": bundle["bundle_id"]}

    # 층 전이가 안 맞는 상위 — 세대는 컨셉 아래에 설 수 없다.
    bad_parent = _recovery(game).decide_recovery_bundle({**base, "decision_tag": DECISION_ADD_UNDER, "target_parent_no": coordinates["own_concept"], "reason_text": "x"})
    fault = bad_parent["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT and fault["argument_name"] == "target_parent_no"
    assert fault["parent_stage_tag"] == CONCEPT
    # 없는 부모.
    absent = _recovery(game).decide_recovery_bundle({**base, "decision_tag": DECISION_ADD_UNDER, "target_parent_no": 99_999, "reason_text": "x"})
    assert absent["rejection"]["faults"][0]["node_state"] == "absent"
    # 부모 없는 add_under.
    missing = _recovery(game).decide_recovery_bundle({**base, "decision_tag": DECISION_ADD_UNDER, "reason_text": "x"})
    assert missing["rejection"]["faults"][0]["expected"] == "required"
    # 증명되지 않은 재사용.
    reuse = _recovery(game).decide_recovery_bundle({**base, "decision_tag": "reuse_identical", "reason_text": "x"})
    assert reuse["rejection"]["faults"][0]["argument_name"] == "decision_tag"
    # 옛 계획 판.
    old_version = _recovery(game).decide_recovery_bundle({**base, "plan_version": 99, "decision_tag": "defer", "reason_text": "x"})
    assert old_version["rejection"]["faults"][0]["argument_name"] == "plan_version"
    # 거절은 예산을 먹지 않았다.
    assert _recovery(game).get_recovery_merge({"recovery_id": plan["recovery_id"]})["result"]["budget"]["bundles_reviewed"] == 0

    # 분할 — 게임 세대 아래 자식 가지들이 다음 깊이의 묶음이 된다.
    split = _recovery(game).decide_recovery_bundle({**base, "decision_tag": "split", "reason_text": "가지마다 따로 본다"})
    assert split["ok"], split
    assert split["result"]["plan_version"] == plan["plan_version"] + 1
    assert split["result"]["counts"]["bundle_count"] > 1
    assert split["result"]["budget"]["bundles_reviewed"] == 1
    assert split["result"]["budget"]["deepest_split"] == 1
    # 같은 판의 같은 결정을 다시 — 한 번만 센다.
    repeated = _recovery(game).decide_recovery_bundle({**base, "decision_tag": "split", "reason_text": "가지마다 따로 본다"})
    assert repeated["ok"] and repeated["result"]["applied_flag"] is False
    assert repeated["result"]["budget"]["bundles_reviewed"] == 1

    # 재시작 — 같은 저장소를 다시 열어도 예산과 결정이 그대로다.
    database = game.assembly.database_path()
    assert database is not None
    game.close()
    reopened = SurfaceStage(database)
    try:
        after = reopened.assembly.recovery().get_recovery_merge({"recovery_id": plan["recovery_id"]})["result"]
        assert after["plan_version"] == plan["plan_version"] + 1
        assert after["budget"]["bundles_reviewed"] == 1
        review = reopened.assembly.recovery().get_recovery_merge({"recovery_id": plan["recovery_id"], "section_tag": "review", "bundle_max": 50})["result"]
        assert review["bundles"], review
        tops = {row["top_no"] for row in review["bundles"]}
        assert layout.game in tops  # 상위 하나가 제 묶음으로 남았다
        assert layout.concept in tops or layout.cited in tops
        # 증거 본문은 예산에 적힌다.
        assert review["budget"]["evidence_chars"] > 0
    finally:
        reopened.close()
    game.assembly = SurfaceStage(database).assembly  # fixture 의 close 가 닫을 조립


def test_the_review_budget_is_finite_and_exhaustion_is_a_deferral_not_a_completion(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    _prepare_game(game)
    _register(game, layout.export())
    plan = _planned(layout, game, [layout.game])
    (bundle,) = plan["bundles"]
    game_database = game.assembly.database_path()
    assert game_database is not None
    ledger = RecoveryLedger(Path(game_database).parent)
    # 예산을 이미 다 쓴 것으로 적어 둔다 — 재호출·재계획이 이것을 되돌리지 않는다.
    spent = ReviewBudget(bundles_reviewed=plan["budget"]["review_bundles_max"])
    ledger.save_budget(plan["recovery_id"], spent)

    refused = _recovery(game).decide_recovery_bundle(
        {"recovery_id": plan["recovery_id"], "plan_version": plan["plan_version"], "bundle_id": bundle["bundle_id"], "decision_tag": "defer", "reason_text": "x"}
    )
    (fault,) = refused["rejection"]["faults"]
    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == "review_budget_exhausted"
    replanned = _recovery(game).plan_recovery_merge({"source_name": "home", "scope_root_nos": [layout.game]})
    assert replanned["result"]["budget"]["bundles_reviewed"] == plan["budget"]["review_bundles_max"]
    assert replanned["result"]["state_tag"] == STATE_NEEDS_REVIEW  # 소진은 완료가 아니다


# ------------------------------------------------------------------ 중단 주입·왕복


def test_an_interruption_before_the_receipt_leaves_nothing_and_the_retry_applies_once(
    home: SurfaceStage, game: SurfaceStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    ready = _decided_ready(layout, game, coordinates)
    game_database = game.assembly.database_path()
    assert game_database is not None
    before = _revision_rows(game_database)

    from lncontext.body import recovery_store

    def explode(self: Any, receipt: Any) -> None:
        raise RuntimeError("injected crash before the receipt")

    monkeypatch.setattr(recovery_store.RecoveryStore, "add_receipt", explode)
    # 예상 밖 예외는 표면이 삼키지 않는다 — 사고 경계는 MCP 층이다. 여기서는 예외로 본다.
    with pytest.raises(RuntimeError):
        _recovery(game).apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    monkeypatch.undo()
    assert _revision_rows(game_database) == before
    assert _rows(game_database, f"SELECT COUNT(*) FROM {RECOVERY_PROVENANCE_TABLE}") == [(0,)]

    applied = _recovery(game).apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    assert applied["ok"], applied
    assert applied["result"]["already_applied_flag"] is False
    assert _rows(game_database, f"SELECT COUNT(*) FROM {RECOVERY_RECEIPT_TABLE}") == [(1,)]


def test_a_lost_response_after_the_commit_is_answered_by_the_receipt(
    home: SurfaceStage, game: SurfaceStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    ready = _decided_ready(layout, game, coordinates)
    surface = _recovery(game)

    def lost(self: Any, plan: Any, outcome: Any) -> str:
        raise RuntimeError("injected crash after the commit, before the response")

    monkeypatch.setattr(RecoverySurface, "_after_apply", lost)
    with pytest.raises(RuntimeError):
        surface.apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    monkeypatch.undo()
    # 같은 키로 다시 — 새 실행이 아니라 영수증 조회이고, 색인 단계가 이어진다.
    again = surface.apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    assert again["ok"], again
    assert again["result"]["already_applied_flag"] is True
    assert again["result"]["state_tag"] == STATE_VERIFIED
    game_database = game.assembly.database_path()
    assert game_database is not None
    assert _rows(game_database, f"SELECT COUNT(*) FROM {RECOVERY_RECEIPT_TABLE}") == [(1,)]


def test_the_receipt_and_provenance_survive_a_backup_round_trip(
    home: SurfaceStage, game: SurfaceStage, tmp_path: Path
) -> None:
    from lncontext.archive.store_archive import StoreArchive
    from lncontext.body.schema import install_schema

    layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    ready = _decided_ready(layout, game, coordinates)
    applied = _recovery(game).apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    assert applied["ok"], applied
    export = Path(game.assembly.archive().export({})["result"]["directory"])

    restored = open_database(str(tmp_path / "restored.sqlite3"))
    try:
        install_schema(restored)
        StoreArchive(restored).import_from(export)
        receipts = restored.execute(f"SELECT recovery_id, plan_digest FROM {RECOVERY_RECEIPT_TABLE}").fetchall()
        assert receipts == [(ready["recovery_id"], ready["plan_digest"])]
        provenance = restored.execute(f"SELECT COUNT(*) FROM {RECOVERY_PROVENANCE_TABLE} WHERE kind = ?", (PROVENANCE_IMPORTED,)).fetchone()
        assert provenance[0] == applied["result"]["imported_node_count"]
    finally:
        restored.close()


def test_identical_history_is_reused_and_recorded_as_a_correspondence(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    _prepare_game(game)
    _register(game, layout.export())

    plan = _planned(layout, game, [layout.shared])
    assert plan["state_tag"] == STATE_READY
    (bundle,) = plan["bundles"]
    assert bundle["classification_tag"] == CLASS_IDENTICAL
    applied = _recovery(game).apply_recovery_merge({"recovery_id": plan["recovery_id"], "plan_digest": plan["plan_digest"]})

    assert applied["ok"], applied
    assert applied["result"]["imported_node_count"] == 0
    game_database = game.assembly.database_path()
    assert game_database is not None
    rows = _rows(game_database, f"SELECT source_no, target_no, kind FROM {RECOVERY_PROVENANCE_TABLE}")
    assert (layout.shared, 1, PROVENANCE_CORRESPONDED) in rows
    origin = _recovery(game).get_recovery_origin({"node_no": 1})["result"]
    assert origin["origin_state_tag"] == "corresponded"


# ------------------------------------------------- 재검토 셋


def test_identical_history_requires_identical_relations(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    """같은 글·같은 부모라도 원본에만 있는 인용이 있으면 동일이 아니다."""
    # 두 저장소에 같은 세대·컨셉 둘을 같은 순서로 세운다 — 판 이력과 부모가 같다.
    for stage in (home, game):
        generation = stage.number_of("공용 세대", GENERATION, body="두 저장소가 같은 글로 시작한다")
        stage.number_of("첫 컨셉", CONCEPT, generation, body="첫 컨셉의 본문")
    twin_home = home.number_of("둘째 컨셉", CONCEPT, 1, body="둘째 컨셉의 본문", responses={2: "related"})
    twin_game = game.number_of("둘째 컨셉", CONCEPT, 1, body="둘째 컨셉의 본문")
    assert twin_home == twin_game == 3
    _register(game, Path(home.assembly.archive().export({})["result"]["directory"]))

    plan = _planned(None, game, [1])  # type: ignore[arg-type]

    (bundle,) = plan["bundles"]
    # 세대 묶음 전체가 동일이 아니다 — 셋째 항목의 인용이 대상에 없다.
    assert bundle["classification_tag"] != CLASS_IDENTICAL
    assert plan["counts"]["corresponded_node_count"] == 0
    # 인용까지 같으면 동일이다 — 대상에도 같은 인용을 세운 저장소로 다시 본다.
    game2 = SurfaceStage(str(Path(game.assembly.database_path() or "").parent.parent.parent / "game2" / ".ln_context" / "store.sqlite3"))
    try:
        generation = game2.number_of("공용 세대", GENERATION, body="두 저장소가 같은 글로 시작한다")
        game2.number_of("첫 컨셉", CONCEPT, generation, body="첫 컨셉의 본문")
        game2.number_of("둘째 컨셉", CONCEPT, generation, body="둘째 컨셉의 본문", responses={2: "related"})
        _register(game2, Path(home.assembly.archive().export({})["result"]["directory"]))
        same = game2.assembly.recovery().plan_recovery_merge({"source_name": "home", "scope_root_nos": [1]})
        assert same["ok"], same
        (bundle,) = same["result"]["bundles"]
        assert bundle["classification_tag"] == CLASS_IDENTICAL
        assert same["result"]["counts"]["corresponded_node_count"] == 3
    finally:
        game2.close()


def test_a_split_survives_replanning_child_decisions_and_a_restart(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    """분할은 계획의 누적 결정에 남아 재계획·자식 결정·재시작 뒤에도 유지된다."""
    layout = Home(home)
    _prepare_game(game)
    _register(game, layout.export())
    plan = _planned(layout, game, [layout.game])
    (bundle,) = plan["bundles"]
    split = _recovery(game).decide_recovery_bundle(
        {"recovery_id": plan["recovery_id"], "plan_version": plan["plan_version"], "bundle_id": bundle["bundle_id"], "decision_tag": "split", "reason_text": "가지마다 따로 본다"}
    )
    assert split["ok"], split
    split_count = split["result"]["counts"]["bundle_count"]
    assert split_count > 1

    # 같은 범위를 다시 계획해도 분할된 묶음들이 그대로다.
    replanned = _planned(layout, game, [layout.game])
    assert replanned["counts"]["bundle_count"] == split_count
    assert bundle["bundle_id"] not in {row["bundle_id"] for row in replanned["bundles"]}
    # 자식 하나를 결정해도 나머지 분할이 남는다 — 상위 단독 묶음은 뿌리 아래로.
    singleton = next(row for row in replanned["bundles"] if row["top_no"] == layout.game)
    decided = _recovery(game).decide_recovery_bundle(
        {"recovery_id": plan["recovery_id"], "plan_version": replanned["plan_version"], "bundle_id": singleton["bundle_id"], "decision_tag": DECISION_ADD_UNDER, "target_parent_no": 0, "reason_text": "세대는 뿌리 아래"}
    )
    assert decided["ok"], decided
    assert decided["result"]["counts"]["bundle_count"] == split_count
    # 다단계 분할 — 자식 묶음 하나를 다시 가른다.
    child = next(row for row in _recovery(game).get_recovery_merge({"recovery_id": plan["recovery_id"]})["result"]["bundles"] if row["top_no"] == layout.concept)
    deeper = _recovery(game).decide_recovery_bundle(
        {"recovery_id": plan["recovery_id"], "plan_version": decided["result"]["plan_version"], "bundle_id": child["bundle_id"], "decision_tag": "split", "reason_text": "더 가른다"}
    )
    assert deeper["ok"], deeper
    assert deeper["result"]["counts"]["bundle_count"] > split_count
    assert deeper["result"]["budget"]["deepest_split"] == 2

    # 재시작 뒤에도 묶음·깊이·결정·예산이 그대로다.
    database = game.assembly.database_path()
    assert database is not None
    game.close()
    reopened = SurfaceStage(database)
    try:
        after = reopened.assembly.recovery().get_recovery_merge({"recovery_id": plan["recovery_id"]})["result"]
        assert after["counts"]["bundle_count"] == deeper["result"]["counts"]["bundle_count"]
        assert after["budget"]["bundles_reviewed"] == 3
        depths = {row["depth"] for row in after["bundles"]}
        assert 2 in depths
        again = reopened.assembly.recovery().plan_recovery_merge({"source_name": "home", "scope_root_nos": [layout.game]})["result"]
        assert again["counts"]["bundle_count"] == after["counts"]["bundle_count"]
    finally:
        reopened.close()
    game.assembly = SurfaceStage(database).assembly


def test_a_receipt_wins_over_a_stale_plan_file_and_replanning_is_refused_not_an_exception(
    home: SurfaceStage, game: SurfaceStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """commit 직후 죽어 계획 파일이 ready 로 남아도 영수증이 정본이다."""
    layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    ready = _decided_ready(layout, game, coordinates)
    surface = _recovery(game)

    def lost(self: Any, plan: Any, outcome: Any) -> str:
        raise RuntimeError("injected crash after the commit, before the plan file is updated")

    monkeypatch.setattr(RecoverySurface, "_after_apply", lost)
    with pytest.raises(RuntimeError):
        surface.apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    monkeypatch.undo()
    game_database = game.assembly.database_path()
    assert game_database is not None
    plan_file = Path(game_database).parent / "recovery" / "runs" / ready["recovery_id"] / "plan.json"
    assert json.loads(plan_file.read_text(encoding="utf-8"))["state"] == STATE_READY  # 파일은 낡았다

    result = surface.get_recovery_merge({"recovery_id": ready["recovery_id"], "section_tag": "result"})["result"]
    assert result["state_tag"] == STATE_VERIFIED  # 조회가 영수증으로 회복하고 색인 단계를 마쳤다
    assert result["receipt"]["index_state_tag"] == INDEX_STATE_VERIFIED
    assert json.loads(plan_file.read_text(encoding="utf-8"))["state"] == STATE_VERIFIED

    replanned = surface.plan_recovery_merge({"source_name": "home", "scope_root_nos": [layout.game]})
    assert not replanned["ok"]
    assert replanned["rejection"]["faults"][0]["reason_tag"] == REASON_MAPPING_CONFLICT
    decided = surface.decide_recovery_bundle({"recovery_id": ready["recovery_id"], "plan_version": 99, "bundle_id": "b-none", "decision_tag": "defer", "reason_text": "x"})
    assert decided["rejection"]["faults"][0]["argument_name"] == "recovery_id"

    # 재시작 뒤에도 같은 답이다 — 그리고 파일을 다시 ready 로 되돌려도 영수증이 이긴다.
    stale = json.loads(plan_file.read_text(encoding="utf-8"))
    stale["state"] = STATE_READY
    plan_file.write_text(json.dumps(stale), encoding="utf-8")
    game.close()
    reopened = SurfaceStage(game_database)
    try:
        again = reopened.assembly.recovery().plan_recovery_merge({"source_name": "home", "scope_root_nos": [layout.game]})
        assert again["rejection"]["faults"][0]["reason_tag"] == REASON_MAPPING_CONFLICT
        assert reopened.assembly.recovery().get_recovery_merge({"recovery_id": ready["recovery_id"]})["result"]["state_tag"] == STATE_VERIFIED
    finally:
        reopened.close()
    game.assembly = SurfaceStage(game_database).assembly


def test_add_under_is_not_refused_as_a_duplicate_when_relations_differ(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    """검토 창구의 «대상과 같은 구성원» 판정도 관계까지 본다."""
    for stage in (home, game):
        generation = stage.number_of("공용 세대", GENERATION, body="두 저장소가 같은 글로 시작한다")
        stage.number_of("첫 컨셉", CONCEPT, generation, body="첫 컨셉의 본문")
    home.number_of("둘째 컨셉", CONCEPT, 1, body="둘째 컨셉의 본문", responses={2: "related"})
    game.number_of("둘째 컨셉", CONCEPT, 1, body="둘째 컨셉의 본문")
    _register(game, Path(home.assembly.archive().export({})["result"]["directory"]))
    surface = _recovery(game)
    plan = surface.plan_recovery_merge({"source_name": "home", "scope_root_nos": [1]})["result"]
    (bundle,) = plan["bundles"]
    assert bundle["classification_tag"] == CLASS_REVIEW
    split = surface.decide_recovery_bundle(
        {"recovery_id": plan["recovery_id"], "plan_version": plan["plan_version"], "bundle_id": bundle["bundle_id"], "decision_tag": "split", "reason_text": "가지마다 본다"}
    )["result"]
    rows = surface.get_recovery_merge({"recovery_id": plan["recovery_id"]})["result"]["bundles"]
    third = next(row for row in rows if row["top_no"] == 3)
    # 첫 컨셉(2)은 글은 같지만 부모(세대)가 이 계획에서 아직 대응되지 않았다 —
    # 동일은 대응표에 상대적이라 검토로 남는다.
    second = next(row for row in rows if row["top_no"] == 2)
    assert second["classification_tag"] == CLASS_REVIEW

    decided = surface.decide_recovery_bundle(
        {"recovery_id": plan["recovery_id"], "plan_version": split["plan_version"], "bundle_id": third["bundle_id"], "decision_tag": DECISION_ADD_UNDER, "target_parent_no": 1, "reason_text": "인용이 다른 별도 항목이다"}
    )

    assert decided["ok"], decided
    # 반대로, 이력도 관계도 같은 구성원이 섞인 추가는 여전히 중복이라 거절이다.
    top = next(row for row in rows if row["top_no"] == 1)
    refused = surface.decide_recovery_bundle(
        {"recovery_id": plan["recovery_id"], "plan_version": decided["result"]["plan_version"], "bundle_id": top["bundle_id"], "decision_tag": DECISION_ADD_UNDER, "target_parent_no": 0, "reason_text": "x"}
    )
    if top["classification_tag"] == CLASS_REVIEW:
        fault = refused["rejection"]["faults"][0]
        assert fault["argument_name"] == "decision_tag" and "identical" in fault["detail"]


def test_a_rehearsal_runs_every_check_and_leaves_the_store_untouched(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    """예행 — 같은 잠금·같은 검증·같은 눕히기 뒤 rollback. 대상·상태·영수증 무변경."""
    layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    surface = _recovery(game)
    game_database = game.assembly.database_path()
    assert game_database is not None
    plan = _planned(layout, game, [layout.game])
    # 미결 계획의 예행은 적용과 같은 거절이다.
    pending = surface.rehearse_recovery_merge({"recovery_id": plan["recovery_id"], "plan_digest": plan["plan_digest"]})
    assert pending["rejection"]["faults"][0]["tool"] == "decide_recovery_bundle"

    ready = _decided_ready(layout, game, coordinates)
    before = _revision_rows(game_database)
    rehearsed = surface.rehearse_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})

    assert rehearsed["ok"], rehearsed
    result = rehearsed["result"]
    assert result["rehearsed_flag"] is True
    assert result["state_tag"] == STATE_READY
    assert result["imported_node_count"] > 0 and result["first_new_no"] > max(row[0] for row in before)
    assert _revision_rows(game_database) == before
    assert _rows(game_database, f"SELECT COUNT(*) FROM {RECOVERY_RECEIPT_TABLE}") == [(0,)]
    assert _rows(game_database, f"SELECT COUNT(*) FROM {RECOVERY_PROVENANCE_TABLE}") == [(0,)]
    assert surface.get_recovery_merge({"recovery_id": ready["recovery_id"]})["result"]["state_tag"] == STATE_READY
    # 예행의 계수와 번호 범위는 실제 적용과 같다.
    applied = surface.apply_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    assert applied["ok"], applied
    for key in ("imported_node_count", "first_new_no", "last_new_no"):
        assert applied["result"][key] == result[key], key
    for key in ("node_count", "revision_count", "citation_count", "parallel_count", "migration_count", "mapping_digest"):
        assert applied["result"]["receipt"][key] == result["receipt"][key], key
    # 적용된 뒤의 예행은 영수증으로 답한다.
    again = surface.rehearse_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    assert again["ok"] and again["result"]["already_applied_flag"] is True


def test_a_rehearsal_reports_a_stale_plan_like_apply(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    layout = Home(home)
    coordinates = _prepare_game(game)
    _register(game, layout.export())
    ready = _decided_ready(layout, game, coordinates)
    game.number_of("그 사이에 누운 컨셉", CONCEPT, coordinates["own"])

    stale = _recovery(game).rehearse_recovery_merge({"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})

    (fault,) = stale["rejection"]["faults"]
    assert fault["code"] == REFUSAL_USE_OTHER_TOOL and fault["reason_tag"] == REASON_STALE_PLAN


def test_a_source_store_of_the_older_shape_is_exported_from_an_upgraded_copy(
    home: SurfaceStage, game: SurfaceStage, tmp_path: Path
) -> None:
    """옛 코드가 쓴 원본(복구 표 없음)도 등록된다 — 원본은 그대로, 사본이 올라간다."""
    from lncontext.body.schema import RECOVERY_TABLES

    layout = Home(home)
    home.close()
    older = tmp_path / "older.sqlite3"
    origin = sqlite3.connect(layout.database)
    duplicate = sqlite3.connect(str(older))
    origin.backup(duplicate)
    origin.close()
    for table in RECOVERY_TABLES:
        duplicate.execute(f"DROP TABLE {table}")
    duplicate.commit()
    duplicate.close()
    before = older.stat().st_mtime_ns

    sink = io.StringIO()
    game_database = game.assembly.database_path()
    assert game_database is not None
    code = recovery_main([ADD_SOURCE, str(Path(game_database).parent), "older", str(older)], sink=sink)

    assert code == 0, sink.getvalue()
    assert older.stat().st_mtime_ns == before  # 원본은 안 건드렸다
    _, snapshot = SourceRegistry(Path(game_database).parent).snapshot("older")
    assert layout.game in snapshot.nodes()
    home.assembly = SurfaceStage(layout.database).assembly


def _closed_copy(database: str, target: Path, *, drop: Tuple[str, ...] = ()) -> Path:
    """A standalone copy of *database* in WAL mode whose owner is closed; *drop* takes tables out (an older shape)."""
    target.mkdir(parents=True)
    copy = target / "store.sqlite3"
    origin = sqlite3.connect(database)
    duplicate = sqlite3.connect(str(copy))
    try:
        origin.backup(duplicate)
        duplicate.execute("PRAGMA journal_mode=WAL")
        for table in drop:
            duplicate.execute(f"DROP TABLE {table}")
        duplicate.commit()
    finally:
        duplicate.close()
        origin.close()
    assert sorted(path.name for path in target.iterdir()) == ["store.sqlite3"]
    return copy


@pytest.mark.parametrize("drop", [(), ("recovery_provenance", "recovery_receipt")], ids=["current", "older-shape"])
def test_a_closed_sqlite_source_is_exported_with_no_file_made_beside_it(
    home: SurfaceStage, game: SurfaceStage, tmp_path: Path, drop: Tuple[str, ...]
) -> None:
    """the source is read by the one read-only rule — a closed source gets no -wal or -shm."""
    layout = Home(home)
    source = _closed_copy(layout.database, tmp_path / "closed-home", drop=drop)
    sink = io.StringIO()
    game_database = game.assembly.database_path()
    assert game_database is not None

    code = recovery_main([ADD_SOURCE, str(Path(game_database).parent), "closed-home", str(source)], sink=sink)

    assert code == 0, sink.getvalue()
    assert sorted(path.name for path in source.parent.iterdir()) == ["store.sqlite3"]
    _, snapshot = SourceRegistry(Path(game_database).parent).snapshot("closed-home")
    assert layout.game in snapshot.nodes()
