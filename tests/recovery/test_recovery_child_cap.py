"""복구 병합도 같은 stage 자식의 상한을 본다 — 검토의 결정은 미리 보고, 적용은 결과로 센다.

적용은 가져온 node를 대상의 기존 node 아래 세운 뒤 커밋 전에 한 번 센다. 병합이 자식을 늘린 기존 부모가
상한을 넘으면 children_at_cap로 전부 되감고, 병합 전에 이미 넘던 부모라도 늘리지 않았으면 지나간다.
검토의 add_under는 같은 셈을 이 계획이 이미 같은 부모로 정한 묶음까지 더해 미리 본다.
"""

from __future__ import annotations

import io
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from surface_stage import CONCEPT, GENERATION, SurfaceStage

import lncontext.body.child_cap as child_cap
import lncontext.recovery.policy as recovery_policy
from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
from lncontext.interface_text import REASON_CHILDREN_AT_CAP, REFUSAL_FIX_ARGUMENT, REFUSAL_NOT_RECOVERABLE
from lncontext.recovery.cli import ADD_SOURCE, main as recovery_main
from lncontext.recovery.merge_plan import CLASS_INDEPENDENT, CLASS_REVIEW, DECISION_ADD_UNDER, STATE_READY

SHARED_TITLE, SHARED_BODY = "공용 세대", "두 저장소가 같은 글로 시작한다"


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


@pytest.fixture
def auto_add(monkeypatch: pytest.MonkeyPatch) -> None:
    """보정을 마친 정책 — «관련 후보 없음» 묶음이 결정 없이 원본 부모의 대응 아래 들어온다."""
    default = recovery_policy.POLICIES[recovery_policy.DEFAULT_POLICY_ID]
    monkeypatch.setitem(recovery_policy.POLICIES, default.policy_id, replace(default, auto_add_enabled=True))  # type: ignore[index]


def _rows(stage: SurfaceStage) -> List[Tuple[Any, ...]]:
    database = stage.assembly.database_path()
    assert database is not None
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        return connection.execute(
            "SELECT item_no, ordinal, verb, stage_id, gist, body FROM item_revision ORDER BY item_no, ordinal"
        ).fetchall()
    finally:
        connection.close()


def _concepts(stage: SurfaceStage, parent: int, prefix: str, count: int) -> List[int]:
    return [stage.number_of(f"{prefix} {one}", CONCEPT, parent, body=f"{prefix} 갈래 {one} 고유어{prefix}{one}")
            for one in range(count)]


def _children(stage: SurfaceStage, parent: int) -> List[int]:
    tree = stage.read.get_subtree({"subtree_root_no": parent, "depth_max": 1, "state_tags": ["open", "resolved"]})
    assert tree["ok"], tree
    return sorted(row["node_no"] for row in tree["result"]["rows"] if row["depth"] == 1 and row["stage_tag"] == CONCEPT)


def _register(game: SurfaceStage, home: SurfaceStage) -> None:
    exported = home.assembly.archive().export({})
    assert exported["ok"], exported
    database = game.assembly.database_path()
    assert database is not None
    sink = io.StringIO()
    code = recovery_main([ADD_SOURCE, str(Path(database).parent), "home", exported["result"]["directory"]], sink=sink)
    assert code == 0, sink.getvalue()


def _plan(game: SurfaceStage, roots: List[int]) -> Dict[str, Any]:
    answered = game.assembly.recovery().plan_recovery_merge({"source_name": "home", "scope_root_nos": roots})
    assert answered["ok"], answered
    return answered["result"]


def _apply(game: SurfaceStage, plan: Dict[str, Any]) -> Dict[str, Any]:
    return game.assembly.recovery().apply_recovery_merge({"recovery_id": plan["recovery_id"], "plan_digest": plan["plan_digest"]})


def _two_new_concepts_under_the_shared_generation(home: SurfaceStage, game: SurfaceStage, existing: int) -> int:
    """대상의 공용 세대에 컨셉 *existing* 개, 원본의 같은 세대에 새 컨셉 둘 — 대상의 세대 번호를 낸다."""
    target_generation = game.number_of(SHARED_TITLE, GENERATION, body=SHARED_BODY)
    source_generation = home.number_of(SHARED_TITLE, GENERATION, body=SHARED_BODY)
    _concepts(game, target_generation, "대상", existing)
    _concepts(home, source_generation, "원본", 2)
    _register(game, home)
    return target_generation


def _decide(game: SurfaceStage, plan: Dict[str, Any], bundle_id: str, decision: str, **extra: Any) -> Dict[str, Any]:
    return game.assembly.recovery().decide_recovery_bundle({
        "recovery_id": plan["recovery_id"], "plan_version": plan["plan_version"], "bundle_id": bundle_id,
        "decision_tag": decision, "reason_text": "시험의 결정", **extra,
    })


def _bundles(game: SurfaceStage, plan: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    rows = game.assembly.recovery().get_recovery_merge({"recovery_id": plan["recovery_id"]})["result"]
    return {row["top_no"]: row for row in rows["bundles"]}, rows


def _split_into_concept_bundles(game: SurfaceStage) -> Tuple[Dict[str, Any], Dict[int, Dict[str, Any]]]:
    """공용 세대 묶음을 갈라 세대(동일)와 새 컨셉 묶음 둘로 — 갈린 뒤의 계획과 꼭대기 번호별 묶음."""
    plan = _plan(game, [1])
    (bundle,) = plan["bundles"]
    split = _decide(game, plan, bundle["bundle_id"], "split")
    assert split["ok"], split
    rows, whole = _bundles(game, plan)
    return whole, rows


def _fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert not answer["ok"], answer
    (fault,) = answer["rejection"]["faults"]
    return fault


def test_a_plan_putting_two_bundles_under_a_parent_of_seven_is_refused_and_the_store_is_unchanged(
    home: SurfaceStage, game: SurfaceStage, auto_add: None
) -> None:
    generation = _two_new_concepts_under_the_shared_generation(home, game, SAME_STAGE_CHILDREN_MAX - 1)
    plan, rows = _split_into_concept_bundles(game)
    # 보정된 정책에서 새 컨셉 둘은 결정 없이 원본 부모(공용 세대)의 대응 아래 들어온다 — 검토가 보지 않는 길이다.
    assert plan["state_tag"] == STATE_READY
    assert sorted(row["classification_tag"] for top, row in rows.items() if top != 1) == [CLASS_INDEPENDENT] * 2
    before = _rows(game)

    rehearsed = game.assembly.recovery().rehearse_recovery_merge({"recovery_id": plan["recovery_id"], "plan_digest": plan["plan_digest"]})
    applied = _apply(game, plan)

    for answer in (rehearsed, applied):
        fault = _fault(answer)
        assert fault["code"] == REFUSAL_NOT_RECOVERABLE
        assert fault["reason_tag"] == REASON_CHILDREN_AT_CAP
        assert fault["node_nos"] == [generation]
        assert fault["detail"] == f"{generation} {CONCEPT}: {SAME_STAGE_CHILDREN_MAX - 1} -> {SAME_STAGE_CHILDREN_MAX + 1}"
        assert "split_node_by_chunks" in fault["manual_text"]
    assert _rows(game) == before
    assert len(_children(game, generation)) == SAME_STAGE_CHILDREN_MAX - 1
    assert game.assembly.recovery().get_recovery_merge({"recovery_id": plan["recovery_id"]})["result"]["state_tag"] == STATE_READY


def test_the_decision_previews_the_cap_with_the_bundles_this_plan_already_put_there(
    home: SurfaceStage, game: SurfaceStage
) -> None:
    generation = _two_new_concepts_under_the_shared_generation(home, game, SAME_STAGE_CHILDREN_MAX - 1)
    plan, rows = _split_into_concept_bundles(game)
    first, second = (rows[top] for top in sorted(rows) if top != 1)
    assert first["classification_tag"] == CLASS_REVIEW and second["classification_tag"] == CLASS_REVIEW

    taken = _decide(game, plan, first["bundle_id"], DECISION_ADD_UNDER, target_parent_no=generation)
    assert taken["ok"], taken
    refused = _decide(game, {**plan, "plan_version": taken["result"]["plan_version"]}, second["bundle_id"],
                      DECISION_ADD_UNDER, target_parent_no=generation)

    fault = _fault(refused)
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert (fault["argument_name"], fault["node_no"], fault["bundle_id"]) == ("target_parent_no", generation, second["bundle_id"])
    assert fault["expected"] == ["split", "defer"] and fault["actual"] == "add_under"
    assert fault["detail"] == (f"{SAME_STAGE_CHILDREN_MAX - 1} current {CONCEPT} children already there, 1 bundles of this plan "
                               f"already under it ({first['bundle_id']}); {SAME_STAGE_CHILDREN_MAX + 1} after this bundle")
    # 거절 뒤에도 계획은 그대로 결정을 받는다 — 둘째를 미루면 첫째만 들어와 여덟이다.
    deferred = _decide(game, {**plan, "plan_version": taken["result"]["plan_version"]}, second["bundle_id"], "defer")
    assert deferred["ok"], deferred
    applied = _apply(game, deferred["result"])
    assert applied["ok"], applied
    assert len(_children(game, generation)) == SAME_STAGE_CHILDREN_MAX


def test_an_adoption_draft_opened_before_a_refused_merge_still_commits(
    home: SurfaceStage, game: SurfaceStage, auto_add: None
) -> None:
    generation = _two_new_concepts_under_the_shared_generation(home, game, SAME_STAGE_CHILDREN_MAX - 1)
    adopted = _children(game, generation)[:1]
    # concept 의 초안은 그 전용 문으로 연다 — 데려가기 인자도 그 문이 받는다.
    opened = game.concept_draft([game.subject_noun()], "묶는다", "묶는 컨셉의 본문", parent=generation,
                                adopted_child_nos=adopted)
    assert opened["ok"], opened
    plan, _ = _split_into_concept_bundles(game)

    assert _fault(_apply(game, plan))["reason_tag"] == REASON_CHILDREN_AT_CAP
    committed = game.write.commit_draft({"draft_no": opened["result"]["draft_no"], "parent_no": generation})

    assert committed["ok"], committed
    assert committed["result"]["adopted_child_nos"] == adopted
    assert len(_children(game, generation)) == SAME_STAGE_CHILDREN_MAX - 1


def _over_the_cap(game: SurfaceStage, monkeypatch: pytest.MonkeyPatch) -> int:
    """상한 규칙 전에 쓴 저장소 — 공용 세대에 컨셉 아홉. 심는 동안만 상한을 연다."""
    generation = game.number_of(SHARED_TITLE, GENERATION, body=SHARED_BODY)
    with monkeypatch.context() as lifted:
        lifted.setattr(child_cap, "SAME_STAGE_CHILDREN_MAX", 99)
        _concepts(game, generation, "대상", SAME_STAGE_CHILDREN_MAX + 1)
    return generation


def test_a_merge_that_adds_nothing_under_a_parent_already_over_the_cap_passes(
    home: SurfaceStage, game: SurfaceStage, auto_add: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    generation = _over_the_cap(game, monkeypatch)
    home.number_of(SHARED_TITLE, GENERATION, body=SHARED_BODY)
    elsewhere = home.number_of("원본 세대", GENERATION, body="원본에만 있는 세대")
    _concepts(home, elsewhere, "원본", 2)
    _register(game, home)

    plan = _plan(game, [1, elsewhere])
    assert plan["state_tag"] == STATE_READY, plan
    applied = _apply(game, plan)

    assert applied["ok"], applied
    assert len(_children(game, generation)) == SAME_STAGE_CHILDREN_MAX + 1


def test_a_merge_that_adds_one_under_a_parent_already_over_the_cap_is_refused(
    home: SurfaceStage, game: SurfaceStage, auto_add: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    generation = _over_the_cap(game, monkeypatch)
    source_generation = home.number_of(SHARED_TITLE, GENERATION, body=SHARED_BODY)
    _concepts(home, source_generation, "원본", 1)
    _register(game, home)
    plan, _ = _split_into_concept_bundles(game)
    before = _rows(game)

    fault = _fault(_apply(game, plan))

    assert fault["detail"] == f"{generation} {CONCEPT}: {SAME_STAGE_CHILDREN_MAX + 1} -> {SAME_STAGE_CHILDREN_MAX + 2}"
    assert _rows(game) == before
