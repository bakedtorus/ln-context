"""정의가 다른 저장소의 병합 — 표면으로 등록·계획·답·적용까지."""

from __future__ import annotations

import io
import json
import shutil
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

import pytest
from stage_definition_stage import lay
from surface_stage import CONCEPT, GENERATION, STRUCTURE, SurfaceStage

from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.body import product_stage_ids as ids
from lncontext.body.definition_templates import template_of
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_definition_migration import plan_for_names
from lncontext.body.stage_definition_store import STAGE_DEFINITION_TABLE
from lncontext.interface_text import ROOT_NODE_NO
from lncontext.recovery.cli import ADD_SOURCE
from lncontext.recovery.cli import main as recovery_main

ANSWERS = "stage_answer_by_source_name"
Opened = Callable[..., SurfaceStage]


@pytest.fixture
def opened(tmp_path: Path) -> Iterator[Opened]:
    stages: List[SurfaceStage] = []

    def open_(name: str, definition: Optional[StageDefinition] = None) -> SurfaceStage:
        path = str(tmp_path / name / ".ln_context" / "store.sqlite3")
        built = SurfaceStage(path) if definition is None else SurfaceStage(path, initial_definition=definition)
        stages.append(built)
        return built

    try:
        yield open_
    finally:
        for one in stages:
            one.close()


def _database(stage: SurfaceStage) -> str:
    path = stage.assembly.database_path()
    assert path is not None
    return path


def _export(stage: SurfaceStage) -> Path:
    answered = stage.assembly.archive().export({})
    assert answered["ok"], answered
    return Path(answered["result"]["directory"])


def _register(stage: SurfaceStage, export: Path, name: str = "home") -> None:
    sink = io.StringIO()
    assert recovery_main([ADD_SOURCE, str(Path(_database(stage)).parent), name, str(export)], sink=sink) == 0, sink.getvalue()


def _plan(stage: SurfaceStage, roots: List[int], answers: Optional[Dict[str, str]] = None, name: str = "home") -> Dict[str, Any]:
    payload: Dict[str, Any] = {"source_name": name, "scope_root_nos": roots}
    if answers is not None:
        payload[ANSWERS] = answers
    answered: Dict[str, Any] = stage.assembly.recovery().plan_recovery_merge(payload)
    return answered


def _planned(*arguments: Any, **options: Any) -> Dict[str, Any]:
    answered = _plan(*arguments, **options)
    assert answered["ok"], answered
    return dict(answered["result"])


def _under(stage: SurfaceStage, plan: Dict[str, Any], parent_no: int) -> Dict[str, Any]:
    """기다리는 묶음 하나를 *parent_no* 아래로 정한 계획."""
    (bundle,) = [one for one in plan["bundles"] if one["classification_tag"] == "review"]
    decided = stage.assembly.recovery().decide_recovery_bundle({
        "recovery_id": plan["recovery_id"], "plan_version": plan["plan_version"], "bundle_id": bundle["bundle_id"],
        "decision_tag": "add_under", "target_parent_no": parent_no, "reason_text": "여기가 제자리다",
    })
    assert decided["ok"], decided
    return dict(decided["result"])


def _apply(stage: SurfaceStage, plan: Dict[str, Any]) -> Dict[str, Any]:
    answered: Dict[str, Any] = stage.assembly.recovery().apply_recovery_merge(
        {"recovery_id": plan["recovery_id"], "plan_digest": plan["plan_digest"]}
    )
    return answered


def _rows(database: str, sql: str) -> List[Any]:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


def _counts(database: str) -> List[Any]:
    return _rows(database, "SELECT (SELECT COUNT(*) FROM item_revision), (SELECT COUNT(*) FROM " + STAGE_DEFINITION_TABLE + ")")


def _korean() -> StageDefinition:
    return replace(PRODUCT_DEFINITION, stages=tuple(
        one if one.stage_id == PRODUCT_DEFINITION.root_id() else replace(one, name=f"한글 {one.name}")
        for one in PRODUCT_DEFINITION.stages
    ))


def _as_old_backup(export: Path, target: Path) -> Path:
    """같은 묶음을 식별자가 서기 전의 꼴로 — 판의 칸은 이름이고 정의의 표가 없다."""
    shutil.copytree(export, target)
    definition = [json.loads(line) for line in (target / f"{STAGE_DEFINITION_TABLE}.jsonl").read_text("utf-8").splitlines()][-1]
    names = {one["id"]: one["name"] for one in json.loads(definition["definition_json"])["stages"]}
    rows = [json.loads(line) for line in (target / "item_revision.jsonl").read_text("utf-8").splitlines()]
    for row in rows:
        found = row.pop("stage_id")
        row["stage_tag"] = None if found is None else names[found]
    (target / "item_revision.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), "utf-8")
    (target / f"{STAGE_DEFINITION_TABLE}.jsonl").unlink()
    manifest_path = target / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text("utf-8"))
    del manifest[STAGE_DEFINITION_TABLE]
    columns = manifest["item_revision"]["columns"]
    columns[columns.index("stage_id")] = "stage_tag"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), "utf-8")
    return target


# ------------------------------------------------------------ 같은 chain, 다른 언어


def test_the_korean_names_of_one_chain_come_in_under_this_store_s_names(opened: Opened) -> None:
    home, game = opened("home", _korean()), opened("game")
    generation = home.number_of("게임 세대", "한글 generation", ROOT_NODE_NO)
    concept = home.number_of("놓기 컨셉", "한글 concept", generation)
    home.number_of("놓기 구조", "한글 structure", concept)
    _register(game, _export(home))
    plan = _planned(game, [generation])
    assert "stage_questions" not in plan and "definition_change" not in plan
    assert plan["bundles"][0]["stage_counts"] == {"generation": 1, "concept": 1, "structure": 1}
    applied = _apply(game, _under(game, plan, 0))
    assert applied["ok"], applied
    first = applied["result"]["first_new_no"]
    entry = game.read.get_nodes({"node_nos": [first + 1]})["result"]["entries"][0]
    assert entry["item"]["stage_tag"] == "concept"
    assert _counts(_database(game))[0][1] == 1


def test_the_same_node_in_two_languages_is_found_to_be_the_same(opened: Opened) -> None:
    home, game = opened("home", _korean()), opened("game")
    generation = home.number_of("공용 세대", "한글 generation", ROOT_NODE_NO, body="같은 글로 시작한다")
    game.number_of("공용 세대", GENERATION, ROOT_NODE_NO, body="같은 글로 시작한다")
    _register(game, _export(home))
    plan = _planned(game, [generation])
    assert [one["classification_tag"] for one in plan["bundles"]] == ["identical"]


# ------------------------------------------------------------ 뜻이 다른 같은 식별자


def test_one_identity_with_another_meaning_defers_the_bundles_that_use_it(opened: Opened) -> None:
    home, game = opened("home"), opened("game")
    generation = home.number_of("게임 세대", GENERATION, ROOT_NODE_NO)
    home.number_of("놓기 컨셉", CONCEPT, generation)
    alone = home.number_of("빈 세대", GENERATION, ROOT_NODE_NO)
    lay(_database(home), lambda one: replace(one, transitions={
        **one.transitions, ids.CONCEPT_ID: (ids.BEHAVIOUR_ID, ids.CONCEPT_ID, ids.STRUCTURE_ID),
    }))
    _register(game, _export(home))
    plan = _planned(game, [generation, alone])
    by_top = {one["top_no"]: one for one in plan["bundles"]}
    assert by_top[generation]["classification_tag"] == "deferred"
    assert by_top[generation]["reason_tag"] == "stage_definition_differs"
    (difference,) = by_top[generation]["stage_differences"]
    assert difference["stage_name"] == "concept"
    assert difference["fields"] == [{
        "field_name": "transitions", "source": ["behaviour", "concept", "structure"], "target": ["structure", "concept"],
    }]
    assert by_top[alone]["reason_tag"] != "stage_definition_differs"


# ------------------------------------------------------------ 없는 chain 의 들여오기


def _research_home(opened: Opened) -> Any:
    home = opened("home", template_of("research").definition)
    division = template_of("research").definition.stages[1].name
    root = home.number_of("연구 구분", division, ROOT_NODE_NO)
    question = home.number_of("물음 하나", "question", root)
    home.number_of("방법 하나", "method", question)
    return home, root


def test_a_chain_this_store_lacks_enters_with_its_nodes_in_one_transaction(
    opened: Opened, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home, root = _research_home(opened)
    game = opened("game")
    own = game.number_of("게임 세대", GENERATION, ROOT_NODE_NO)
    _register(game, _export(home))
    plan = _planned(game, [root])
    assert {"question", "method", "observation", "conclusion"} <= set(plan["definition_change"]["added_stages"])
    assert plan["bundles"][0]["stage_counts"]["question"] == 1
    ready = _under(game, plan, 0)
    assert ready["state_tag"] == "ready" and ready["definition_change"] == plan["definition_change"]
    before = _counts(_database(game))

    # 예행은 되감긴다 — 정의도 node 도.
    rehearsed = game.assembly.recovery().rehearse_recovery_merge(
        {"recovery_id": ready["recovery_id"], "plan_digest": ready["plan_digest"]})
    assert rehearsed["ok"], rehearsed
    assert _counts(_database(game)) == before
    unknown = game.write.create_draft(
        {"summary_text": "아직 없는 stage", "body_text": "본문", "stage_name": "question", "parent_no": own})
    assert unknown["rejection"]["faults"][0]["argument_name"] == "stage_name"
    game.number_of("예행 뒤의 컨셉", CONCEPT, own)  # 라이터가 되감긴 정의에 앉아 있지 않다.
    plan = _planned(game, [root])
    ready = plan if plan["state_tag"] == "ready" else _under(game, plan, 0)
    before = _counts(_database(game))

    # 끊기면 아무것도 남지 않는다.
    from lncontext.body import recovery_store

    def explode(self: Any, receipt: Any) -> None:
        raise RuntimeError("injected crash before the receipt")

    monkeypatch.setattr(recovery_store.RecoveryStore, "add_receipt", explode)
    with pytest.raises(RuntimeError):
        _apply(game, ready)
    monkeypatch.undo()
    assert _counts(_database(game)) == before

    applied = _apply(game, ready)
    assert applied["ok"], applied
    assert _counts(_database(game)) == [(before[0][0] + 3, before[0][1] + 1)]
    first = applied["result"]["first_new_no"]
    entries = game.read.get_nodes({"node_nos": [first, first + 1, first + 2]})["result"]["entries"]
    assert [one["item"]["stage_tag"] for one in entries] == [
        template_of("research").definition.stages[1].name, "question", "method",
    ]
    # 역할은 오지 않는다 — 쓰려면 사람이 역할에 넣고, 계획이 그 stage 를 미리 알렸다.
    assert "method" in plan["definition_change"]["unwritten_stages"]
    refused = game.write.create_draft(
        {"summary_text": "방법 둘", "body_text": "본문", "stage_name": "method", "parent_no": first + 1})
    assert refused["rejection"]["faults"][0]["next_tool"] == "declare_roles"


def test_a_definition_that_moved_after_the_plan_makes_the_plan_stale(opened: Opened) -> None:
    home, root = _research_home(opened)
    game = opened("game")
    _register(game, _export(home))
    ready = _under(game, _planned(game, [root]), 0)
    lay(_database(game), lambda one: replace(one, consultation="kept"))
    refused = _apply(game, ready)
    assert refused["ok"] is False
    (fault,) = refused["rejection"]["faults"]
    assert fault["reason_tag"] == "stale_plan" and "revision" in fault["detail"]
    assert _apply(game, _under_again(game, root))["ok"]


def _under_again(game: SurfaceStage, root: int) -> Dict[str, Any]:
    plan = _planned(game, [root])
    return plan if plan["state_tag"] == "ready" else _under(game, plan, 0)


def test_a_name_another_stage_has_waits_for_the_person_s_name(opened: Opened) -> None:
    definition = template_of("research").definition
    definition = replace(definition, stages=tuple(
        replace(one, name="concept") if one.name == "question" else one for one in definition.stages
    ))
    home, game = opened("home", definition), opened("game")
    root = home.number_of("연구 구분", definition.stages[1].name, ROOT_NODE_NO)
    home.number_of("물음 하나", "concept", root)
    _register(game, _export(home))
    plan = _planned(game, [root])
    assert [(one["kind_tag"], one["source_names"]) for one in plan["stage_questions"]] == [("stage_name_taken", ["concept"])]
    assert plan["state_tag"] == "needs_review" and "definition_change" not in plan
    pending = _apply(game, plan)
    (fault,) = pending["rejection"]["faults"]
    assert fault["tool"] == "plan_recovery_merge" and fault["expected"] == plan["stage_questions"]

    settled = _planned(game, [root], {"concept": "new:연구 물음"})
    assert "stage_questions" not in settled and "연구 물음" in settled["definition_change"]["added_stages"]
    applied = _apply(game, _under(game, settled, 0))
    assert applied["ok"], applied


# ------------------------------------------------------------ 옛 백업의 글자


def test_the_words_of_an_old_backup_wait_and_the_answers_are_used_again(opened: Opened, tmp_path: Path) -> None:
    home, game = opened("home"), opened("game")
    one = home.number_of("첫 세대", GENERATION, ROOT_NODE_NO)
    home.number_of("첫 컨셉", CONCEPT, one)
    two = home.number_of("둘째 세대", GENERATION, ROOT_NODE_NO)
    concept = home.number_of("둘째 컨셉", CONCEPT, two)
    home.number_of("둘째 구조", STRUCTURE, concept)
    _register(game, _as_old_backup(_export(home), tmp_path / "old"))
    plan = _planned(game, [one])
    assert [(each["kind_tag"], each["source_names"]) for each in plan["stage_questions"]] == [
        ("stage_word_unknown", ["concept", "generation"]),
    ]
    assert {each["reason_tag"] for each in plan["bundles"]} == {"stage_unanswered"}
    before = _counts(_database(game))
    (fault,) = _apply(game, plan)["rejection"]["faults"]
    assert fault["code"] == "USE_OTHER_TOOL" and _counts(_database(game)) == before

    # 하나라도 틀리면 아무 답도 남지 않는다.
    wrong = _plan(game, [one], {"concept": "concept", "generation": "no such stage"})
    (fault,) = wrong["rejection"]["faults"]
    assert fault["argument_name"] == ANSWERS and fault["actual"] == "no such stage" and "generation" in fault["expected"]
    assert _rows(_database(game), "SELECT COUNT(*) FROM recovery_stage_answer") == [(0,)]

    settled = _planned(game, [one], {"concept": "concept", "generation": "generation"})
    assert "stage_questions" not in settled
    applied = _apply(game, _under(game, settled, 0))
    assert applied["ok"], applied
    first = applied["result"]["first_new_no"]
    assert game.read.get_nodes({"node_nos": [first + 1]})["result"]["entries"][0]["item"]["stage_tag"] == "concept"

    # 같은 출처의 다음 계획은 남은 답을 다시 쓰고, 아직 없던 글자만 묻는다.
    later = _planned(game, [two])
    assert [each["source_names"] for each in later["stage_questions"]] == [["structure"]]
    # 다른 이름의 출처는 처음부터 묻는다.
    _register(game, tmp_path / "old", "other")
    assert [each["source_names"] for each in _planned(game, [two], name="other")["stage_questions"]] == [
        ["concept", "generation", "structure"],
    ]


def test_the_answers_survive_a_backup_round_trip(opened: Opened, tmp_path: Path) -> None:
    from lncontext.archive.store_archive import StoreArchive
    from lncontext.body.schema import install_schema
    from lncontext.store.sqlite_database import open_database

    home, game = opened("home"), opened("game")
    one = home.number_of("첫 세대", GENERATION, ROOT_NODE_NO)
    _register(game, _as_old_backup(_export(home), tmp_path / "old"))
    _planned(game, [one], {"generation": "generation"})
    restored = open_database(str(tmp_path / "restored.sqlite3"))
    try:
        install_schema(restored)
        StoreArchive(restored).import_from(_export(game))
        assert restored.execute("SELECT source_name, source_word, stage_id FROM recovery_stage_answer").fetchall() == [
            ("home", "generation", ids.GENERATION_ID),
        ]
    finally:
        restored.close()


def test_a_source_whose_definition_alone_moved_is_taken_again(opened: Opened) -> None:
    """node 가 그대로여도 정의가 바뀐 원본은 새 스냅샷이다."""
    home, game = opened("home"), opened("game")
    generation = home.number_of("게임 세대", GENERATION, ROOT_NODE_NO)
    _register(game, _export(home))
    assert _planned(game, [generation])["bundles"][0]["reason_tag"] != "stage_definition_differs"
    lay(_database(home), lambda one: replace(one, stages=tuple(
        replace(each, kind=None) if each.stage_id == ids.GENERATION_ID else each for each in one.stages
    )))
    _register(game, _export(home))
    assert _planned(game, [generation])["bundles"][0]["reason_tag"] == "stage_definition_differs"


def test_a_store_file_from_before_the_definition_is_refused_with_the_way_on(opened: Opened, tmp_path: Path) -> None:
    home, game = opened("home"), opened("game")
    home.number_of("첫 세대", GENERATION, ROOT_NODE_NO)
    old = tmp_path / "old.sqlite3"
    connection = sqlite3.connect(_database(home))
    copied = sqlite3.connect(str(old))
    connection.backup(copied)
    connection.close()
    copied.execute("ALTER TABLE item_revision RENAME COLUMN stage_id TO stage_tag")
    copied.execute(f"DROP TABLE {STAGE_DEFINITION_TABLE}")
    copied.commit()
    copied.close()
    sink = io.StringIO()
    assert recovery_main([ADD_SOURCE, str(Path(_database(game)).parent), "home", str(old)], sink=sink) == 1
    assert sink.getvalue().startswith("failed") and "python3 -m lninstaller project" in sink.getvalue()
    assert not (Path(_database(game)).parent / "recovery" / "sources" / "home").exists()


# ------------------------------------------------------------ 제 이름을 쓰던 저장소


def _semanjo() -> StageDefinition:
    """이야기를 쓰는 프로젝트의 옛 표를 이행한 첫 판 — 작업 chain 은 창작의 stage 이고, 자기만 낳는 배경설정이 제 닫음을 받았다."""
    order = ("프로젝트", "시즌", "배경설정", "전개방향", "이야기구성", "이야기묘사", "재형식화요소", "반성")
    work = [one for one in order[1:] if one != "배경설정"]
    table = {"프로젝트": (work[0], "배경설정"), "배경설정": ("배경설정",)}
    table.update({one: tuple(work[index + 1:index + 2]) for index, one in enumerate(work)})
    old = ProcessDefinition(order, table, disposition_tags=("반성",))
    return plan_for_names(old, {}, False, store_id="store-of-the-test").definition


def test_the_chain_of_semanjo_enters_with_its_names_and_its_nodes(opened: Opened) -> None:
    definition = _semanjo()
    home, game = opened("home", definition), opened("game")
    season = home.number_of("첫 시즌", "시즌", ROOT_NODE_NO)
    direction = home.number_of("전개 하나", "전개방향", season)
    home.number_of("구성 하나", "이야기구성", direction)
    setting = home.number_of("배경 하나", "배경설정", ROOT_NODE_NO)
    home.number_of("배경의 배경", "배경설정", setting)
    _register(game, _export(home))
    plan = _planned(game, [season, setting])
    added = plan["definition_change"]["added_stages"]
    assert added == ["시즌", "배경설정", "배경설정_reflection", "전개방향", "이야기구성", "이야기묘사", "재형식화요소", "반성"]
    assert "stage_questions" not in plan
    for bundle in [one for one in plan["bundles"] if one["classification_tag"] == "review"]:
        decided = game.assembly.recovery().decide_recovery_bundle({
            "recovery_id": plan["recovery_id"], "plan_version": plan["plan_version"], "bundle_id": bundle["bundle_id"],
            "decision_tag": "add_under", "target_parent_no": 0, "reason_text": "뿌리 아래가 제자리다",
        })
        assert decided["ok"], decided
        plan = dict(decided["result"])
    applied = _apply(game, plan)
    assert applied["ok"], applied
    first = applied["result"]["first_new_no"]
    entries = game.read.get_nodes({"node_nos": list(range(first, first + 5))})["result"]["entries"]
    assert [one["item"]["stage_tag"] for one in entries] == ["시즌", "전개방향", "이야기구성", "배경설정", "배경설정"]
    # 두 저장소의 식별자가 같으므로 같은 원본의 다음 범위는 더할 것 없이 이어진다.
    again = home.number_of("둘째 시즌", "시즌", ROOT_NODE_NO)
    _register(game, _export(home))
    assert "definition_change" not in _planned(game, [again])
