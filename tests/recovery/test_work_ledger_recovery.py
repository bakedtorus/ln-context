"""복구 병합이 일의 판단 원장 넷을 옮긴다.

원장 사건은 원본 번호로 node를 가리킨다. 편입 뒤에는 주인 node(신고의 주체·처분과
우선순위의 node·먼저 할 것의 waiting)가 편입된 사건이 대상 번호로 서고, 처분은 대상
저장소에서 같은 닫힘을 다시 세운다. 다른 끝이 계획에 대응이 없는 사건은 옮기지 못하고
error 줄로 뜬다(조용히 버리지 않는다).
"""

from __future__ import annotations

import io
import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, GENERATION, STRUCTURE, SurfaceStage

from lncontext.body.work_ledger_store import WorkLedgerStore
from lncontext.interface_text import (
    CLOSE_BASIS_LEGACY,
    COVERAGE_SCOPE_PARTIAL,
    DEFERRAL_ADD,
    PRIORITY_NOW,
    WORK_DISPOSITION_LEGACY,
)
from lncontext.recovery.cli import ADD_SOURCE, main as recovery_main
from lncontext.recovery.merge_plan import DECISION_ADD_UNDER, STATE_READY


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


def test_a_merge_carries_the_ledgers_of_imported_nodes(
    home: SurfaceStage, game: SurfaceStage, caplog: pytest.LogCaptureFixture
) -> None:
    generation = home.number_of("게임 세대", GENERATION, body="게임의 기록")
    concept = home.number_of("시험 컨셉", CONCEPT, generation, body="시험을 세운다")
    first = home.number_of("구조 하나", STRUCTURE, concept, body="첫 구조")
    second = home.number_of("구조 둘", STRUCTURE, concept, body="둘째 구조")
    behaviour = home.number_of("동작", BEHAVIOUR, first, body="첫 동작")
    outside = home.number_of("밖의 세대", GENERATION, body="옮기지 않는 기록")
    outside_concept = home.number_of("밖의 컨셉", CONCEPT, outside, body="옮기지 않는다")
    home_database = home.assembly.database_path()
    assert home_database is not None
    raw = sqlite3.connect(home_database)
    try:
        ledgers = WorkLedgerStore(raw)
        ledgers.append_coverage_claim(concept, first, COVERAGE_SCOPE_PARTIAL, [second], 10.0)
        ledgers.append_priority(second, PRIORITY_NOW, 11.0)
        ledgers.append_deferral(second, first, DEFERRAL_ADD, 12.0)
        ledgers.append_deferral(first, outside_concept, DEFERRAL_ADD, 13.0)  # 다른 끝이 편입되지 않는다.
        ledgers.append_disposition(behaviour, WORK_DISPOSITION_LEGACY, "옛 동작", None, 14.0)
        raw.commit()
    finally:
        raw.close()
    exported = home.assembly.archive().export({})
    assert exported["ok"], exported
    game.number_of("게임 저장소의 제 세대", GENERATION, body="원래 있던 기록")
    game_database = game.assembly.database_path()
    assert game_database is not None
    sink = io.StringIO()
    code = recovery_main(
        [ADD_SOURCE, str(Path(game_database).parent), "home", exported["result"]["directory"]],
        sink=sink,
    )
    assert code == 0, sink.getvalue()
    recovery = game.assembly.recovery()
    plan = recovery.plan_recovery_merge({"source_name": "home", "scope_root_nos": [generation]})
    assert plan["ok"], plan
    review = recovery.get_recovery_merge({"recovery_id": plan["result"]["recovery_id"], "section_tag": "review"})
    (bundle,) = review["result"]["bundles"]
    decided = recovery.decide_recovery_bundle(
        {
            "recovery_id": plan["result"]["recovery_id"],
            "plan_version": plan["result"]["plan_version"],
            "bundle_id": bundle["bundle_id"],
            "decision_tag": DECISION_ADD_UNDER,
            "target_parent_no": 0,
            "reason_text": "게임 세대는 게임 저장소의 뿌리 아래가 제자리다",
        }
    )
    assert decided["ok"], decided
    ready: Dict[str, Any] = decided["result"]
    assert ready["state_tag"] == STATE_READY

    with caplog.at_level(logging.INFO, logger="lncontext.recovery.merge_op"):
        applied = recovery.apply_recovery_merge(
            {"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]}
        )

    assert applied["ok"], applied
    mapping = recovery.get_recovery_merge(
        {"recovery_id": ready["recovery_id"], "section_tag": "mapping"}
    )["result"]["mapping_rows"]
    to = {row["source_no"]: row["target_no"] for row in mapping}
    target = sqlite3.connect(game_database)
    try:
        rows = WorkLedgerStore(target).rows()
    finally:
        target.close()
    (claim,) = rows.coverage_claims
    assert (claim.covered_no, claim.claimant_no, claim.remaining_nos) == (to[concept], to[first], (to[second],))
    assert [(one.node_no, one.priority_tag) for one in rows.priorities] == [(to[second], PRIORITY_NOW)]
    assert [(one.waiting_no, one.first_no) for one in rows.deferrals] == [(to[second], to[first])]
    assert [(one.node_no, one.reason_text) for one in rows.dispositions] == [(to[behaviour], "옛 동작")]
    assert "4 work ledger events carried over" in caplog.text
    assert any(
        record.levelno == logging.ERROR and "1 work ledger events were not carried" in record.getMessage()
        for record in caplog.records
    )
    subtree = game.read.get_subtree({"subtree_root_no": to[generation]})
    assert subtree["ok"], subtree
    by_no = {row["node_no"]: row for row in subtree["result"]["rows"]}
    assert by_no[to[behaviour]]["close_basis"] == CLOSE_BASIS_LEGACY
