"""복구 병합이 반성 결론 인수를 옮긴다.

결론 인수는 인용의 역할 사건이고 그 판 결속은 인용이 새긴 판이 진다. 원본의 역할
사건이 편입 뒤에도 같은 두 끝(번역된 번호)의 인용에 서고, 대상 저장소의 상태 계산이
같은 닫힘을 다시 세우는가를 잰다.
"""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    GENERATION,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
)

from lncontext.body.schema import CITATION_ROLE_EVENT_TABLE
from lncontext.interface_text import CITATION_ROLE_REFLECTION_FOLLOWUP, CLOSE_BASIS_FOLLOWUP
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


def _rows(database: str, sql: str) -> List[Tuple[Any, ...]]:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


@pytest.mark.parametrize("tag", [STRUCTURE, IMPLEMENTATION, INTEGRATION])
def test_a_merge_carries_the_takeover_mark_and_the_closure(
    home: SurfaceStage, game: SurfaceStage, tag: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    generation = home.number_of("게임 세대", GENERATION, body="게임의 기록")
    concept = home.number_of("시험 컨셉", CONCEPT, generation, body="시험을 세운다")
    *_, integration = home.ladder(
        concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION)
    )
    reflection = home.number_of(
        "시험 기록", REFLECTION, integration, body="검증하지 못한 것이 남았다"
    )
    elsewhere = home.number_of("후속 컨셉", CONCEPT, generation, body="다시 짠다")
    if tag != STRUCTURE:
        # Only seed the old fixture under the former admission policy.
        from lncontext.body.followup_validation import FollowupValidation

        parents = (STRUCTURE, BEHAVIOUR) if tag == IMPLEMENTATION else (STRUCTURE, BEHAVIOUR, IMPLEMENTATION)
        elsewhere = home.ladder(elsewhere, parents)[-1]
        monkeypatch.setattr(FollowupValidation, "_stage_refusals", lambda *args, **kwargs: ())
    opened = home.draft("후속 설계", tag, elsewhere, body="결론을 이어받는다")
    committed = home.write.commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "parent_no": elsewhere,
            "cited_nos": [reflection],
            "followed_up_reflection_nos": [reflection],
        }
    )
    assert committed["ok"], committed
    followup = committed["result"]["node_no"]
    monkeypatch.undo()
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
    plan = recovery.plan_recovery_merge(
        {"source_name": "home", "scope_root_nos": [generation]}
    )
    assert plan["ok"], plan
    review = recovery.get_recovery_merge(
        {"recovery_id": plan["result"]["recovery_id"], "section_tag": "review"}
    )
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

    applied = recovery.apply_recovery_merge(
        {"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]}
    )

    assert applied["ok"], applied
    mapping = recovery.get_recovery_merge(
        {"recovery_id": ready["recovery_id"], "section_tag": "mapping"}
    )["result"]["mapping_rows"]
    to_target = {row["source_no"]: row["target_no"] for row in mapping}
    marked = _rows(
        game_database,
        "SELECT c.from_no, c.to_no, e.role FROM"
        f" {CITATION_ROLE_EVENT_TABLE} e JOIN citation c ON c.seq = e.citation_seq",
    )
    assert marked == [
        (to_target[followup], to_target[reflection], CITATION_ROLE_REFLECTION_FOLLOWUP)
    ]
    subtree = game.read.get_subtree({"subtree_root_no": to_target[generation]})
    assert subtree["ok"], subtree
    rows = {row["node_no"]: row for row in subtree["result"]["rows"]}
    assert rows[to_target[reflection]]["close_basis"] == CLOSE_BASIS_FOLLOWUP
    assert rows[to_target[reflection]]["followup_nos"] == [to_target[followup]]
