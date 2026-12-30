"""이름 글자로 stage 를 적던 저장소의 이행."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import pytest
from write_stage import CONCEPT, WriteStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.body_assembly import attach_body_context, build_body_context
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.schema import ROOT_ITEM_NO, StageDefinitionAbsent, install_schema
from lncontext.body.stage_definition_migration import (
    MigratedDefinitionInvalid,
    NamesNeedAnAnswer,
    UnknownStageWords,
    migrate_store,
    needs_migration,
    plan_for_names,
    stored_words,
)
from lncontext.body.stage_definition_store import STAGE_DEFINITION_TABLE
from lncontext.store.sqlite_database import open_database

KOREAN = ("프로젝트", "세대", "아이디어", "컨셉", "구조설계", "동작설계", "구현", "통합", "반성")


def old_table(order: Sequence[str], side: Sequence[str]) -> ProcessDefinition:
    """첫 글자가 뿌리, *side* 는 자기만 낳는 창고, 나머지는 선형 작업 chain 인 옛 표."""
    work = [word for word in order[1:] if word not in side]
    table: Dict[str, Tuple[str, ...]] = {order[0]: (work[0], *side)}
    table.update({word: tuple(work[index + 1:index + 2]) for index, word in enumerate(work)})
    table.update({word: (word,) for word in side})
    return ProcessDefinition(order, table, disposition_tags=(work[-1],))


def korean_default() -> ProcessDefinition:
    return old_table(KOREAN, ["아이디어"])


def semanjo() -> ProcessDefinition:
    return old_table(
        ("프로젝트", "시즌", "배경설정", "전개방향", "이야기구성", "이야기묘사", "재형식화요소", "반성"), ["배경설정"]
    )


def _store(path: Path) -> Tuple[str, List[int]]:
    """세대 하나의 열린 사슬, 닫힌 사슬, 물러난 구조, 아이디어를 쥔 저장소."""
    stage = WriteStage(str(path))
    concept = stage.plant("컨셉", CONCEPT)
    open_leaf = stage.ladder(concept, tags=[ids.STRUCTURE_ID, ids.BEHAVIOUR_ID])[-1]
    closed = stage.plant("닫힌 컨셉", CONCEPT)
    stage.knot_under(closed)
    target = stage.plant("옛 구조", ids.STRUCTURE_ID, closed)
    successor = stage.plant("새 구조", ids.STRUCTURE_ID, closed)
    knot = stage.knot_under(target)
    newer = stage.plant("더 새 구조", ids.STRUCTURE_ID, closed)
    stage.supersede(target, newer, knot)
    idea = stage.plant("아이디어", ids.IDEA_ID)
    stage.plant("아이디어의 아이디어", ids.IDEA_ID, idea)
    stage.ctx.close()
    return str(path), [concept, open_leaf, closed, target, successor, newer, idea]


def _as_old(path: str, words: Mapping[str, str]) -> None:
    """새 꼴의 저장소를 옛 꼴로 되돌린다 — 옛 코드가 적던 그대로의 칸 이름과 글자다."""
    connection = sqlite3.connect(path)
    for stage_id, word in words.items():
        connection.execute("UPDATE item_revision SET stage_id = ? WHERE stage_id = ?", (word, stage_id))
    connection.execute("ALTER TABLE item_revision RENAME COLUMN stage_id TO stage_tag")
    connection.execute(f"DROP TABLE {STAGE_DEFINITION_TABLE}")
    connection.commit()
    connection.close()


def _picture(path: str) -> Dict[int, Tuple[str, Optional[int], bool, Optional[str]]]:
    ctx = attach_body_context(path)
    survey = {one.item_no: one for one in ctx.projection().tree_survey(ROOT_ITEM_NO).each()}
    table = {row.item_no: row for row in ctx.tree_state().each()}
    assert {no: (one.state, one.close_no, one.is_open_leaf) for no, one in survey.items()} == {
        no: (row.state, row.close_no, row.is_open_leaf) for no, row in table.items()
    }
    picture = {
        no: (row.state, row.close_no, row.is_open_leaf, ctx.projection().stage_tag_of(no)) for no, row in table.items()
    }
    ctx.close()
    return picture


def _migrated(path: str, old: Optional[ProcessDefinition], answer: Optional[bool] = None) -> None:
    connection = open_database(path)
    migrate_store(connection, plan_for_names(old, stored_words(connection), answer, store_id="store-of-the-test"), 5.0)
    connection.close()
    build_body_context(path).close()


# ------------------------------------------------------------ 제품의 이름


def test_a_store_of_the_product_s_names_keeps_every_state_and_stage(tmp_path: Path) -> None:
    path, _ = _store(tmp_path / "store.sqlite3")
    before = _picture(path)
    _as_old(path, {one.stage_id: one.name for one in PRODUCT_DEFINITION.stages})
    connection = open_database(path)
    assert needs_migration(connection) and "concept" in stored_words(connection)
    connection.close()
    _migrated(path, None)
    assert _picture(path) == before
    ctx = attach_body_context(path)
    latest = ctx.stage_definitions().latest()
    assert latest is not None
    assert (latest.revision_no, latest.definition, latest.applied_at) == (1, PRODUCT_DEFINITION, 5.0)
    ctx.close()


def test_the_same_names_restated_in_a_file_take_the_product_s_ids(tmp_path: Path) -> None:
    restated = old_table(
        ("project", "generation", "idea", "probe", "concept", "structure", "behaviour", "implementation",
         "integration", "reflection"), ["idea", "probe"],
    )
    plan = plan_for_names(restated, {"concept": 1}, store_id="store-of-the-test")
    assert plan.id_by_word["concept"] == ids.CONCEPT_ID and plan.id_by_word["idea"] == ids.IDEA_ID
    assert plan.definition.stage(ids.IDEA_REFLECTION_ID) is not None


def test_a_store_before_the_migration_is_not_opened_and_is_not_touched(tmp_path: Path) -> None:
    path, _ = _store(tmp_path / "store.sqlite3")
    _as_old(path, {one.stage_id: one.name for one in PRODUCT_DEFINITION.stages})
    before = Path(path).read_bytes()
    for opener in (build_body_context, attach_body_context):
        with pytest.raises(StageDefinitionAbsent, match="lninstaller project"):
            opener(path)
    assert Path(path).read_bytes() == before


def test_migrating_twice_is_refused_and_a_migrated_store_needs_none(tmp_path: Path) -> None:
    path, _ = _store(tmp_path / "store.sqlite3")
    connection = open_database(path)
    assert not needs_migration(connection)
    connection.close()


# ------------------------------------------------------------ 제 이름


def foreign() -> ProcessDefinition:
    """제품의 모양이지만 제품이 쓴 적 없는 이름의 chain."""
    return old_table(("뿌리", "판", "메모", "뜻", "뼈대", "움직임", "만듦", "맞춤", "되새김"), ["메모"])


def test_a_chain_of_the_product_s_shape_under_names_it_never_used_asks_first() -> None:
    with pytest.raises(NamesNeedAnAnswer) as asked:
        plan_for_names(foreign(), {}, store_id="store-of-the-test")
    assert asked.value.correspondence[0] == ("판", "generation") and asked.value.correspondence[-1] == ("되새김", "reflection")


def test_the_names_the_product_used_before_are_its_stages_and_nobody_is_asked() -> None:
    """기본 chain 이 한국어이던 때에 적힌 domain.json — 창고 갈래를 더했어도 작업 chain 은 제품의 것이다."""
    for order, side in ((KOREAN, ["아이디어"]), ((*(one for one in KOREAN if one != "아이디어"), "창고", "매뉴얼"), ["창고", "매뉴얼"])):
        plan = plan_for_names(old_table(order, side), {}, store_id="store-of-the-test")
        assert plan.id_by_word["컨셉"] == ids.CONCEPT_ID and plan.id_by_word["반성"] == ids.REFLECTION_ID
        assert plan.definition.names_by_stage_id()[ids.STRUCTURE_ID] == "구조설계"
    assert plan.id_by_word["창고"] not in ids.PRODUCT_STAGE_IDS


def test_the_answer_decides_whose_ids_the_chain_takes(tmp_path: Path) -> None:
    product = plan_for_names(foreign(), {}, takes_product_chain=True, store_id="store-of-the-test")
    assert product.id_by_word["뜻"] == ids.CONCEPT_ID and product.id_by_word["뿌리"] == ids.PROJECT_ID
    assert product.definition.names_by_stage_id()[ids.CONCEPT_ID] == "뜻"
    own = plan_for_names(foreign(), {}, takes_product_chain=False, store_id="store-of-the-test")
    assert not set(own.id_by_word.values()) & set(ids.PRODUCT_STAGE_IDS)


def test_a_korean_store_keeps_its_states_under_its_own_names(tmp_path: Path) -> None:
    path, _ = _store(tmp_path / "store.sqlite3")
    before = _picture(path)
    _as_old(path, {
        ids.PROJECT_ID: "프로젝트", ids.GENERATION_ID: "세대", ids.IDEA_ID: "아이디어", ids.CONCEPT_ID: "컨셉",
        ids.STRUCTURE_ID: "구조설계", ids.BEHAVIOUR_ID: "동작설계", ids.IMPLEMENTATION_ID: "구현",
        ids.INTEGRATION_ID: "통합", ids.REFLECTION_ID: "반성",
    })
    _migrated(path, korean_default())
    assert _picture(path) == before
    ctx = attach_body_context(path)
    assert ctx.process_definition().name_of(ids.CONCEPT_ID) == "컨셉"
    ctx.close()


def test_another_shape_gets_new_ids_its_kinds_its_closing_and_its_roles() -> None:
    plan = plan_for_names(semanjo(), {"시즌": 3}, store_id="store-of-the-test")
    definition, id_of = plan.definition, plan.id_by_word
    assert not set(id_of.values()) & set(ids.PRODUCT_STAGE_IDS)
    assert definition.chain_faults() == ()
    kinds = {one.name: one.kind for one in definition.stages}
    assert kinds["시즌"] == "division" and kinds["전개방향"] == "decision" and kinds["재형식화요소"] == "proof"
    closing = next(one for one in definition.stages if one.name == "배경설정_reflection")
    assert definition.transitions[id_of["배경설정"]] == (id_of["배경설정"], closing.stage_id)
    designer, implementer, reviewer = definition.roles
    assert designer.orders_work and id_of["배경설정"] in designer.writes and id_of["시즌"] in designer.writes
    assert implementer.writes == (id_of["이야기묘사"], id_of["재형식화요소"])
    assert reviewer.writes == (id_of["반성"], closing.stage_id)
    assert id_of["배경설정"] not in {one for role in definition.roles for one in role.todo}
    # Every stage a node may stand on has a role that writes it.
    written = {one for role in definition.roles for one in role.writes}
    assert {one.stage_id for one in definition.stages[1:]} <= written


def test_an_added_closing_whose_name_is_taken_is_refused() -> None:
    table = old_table(("뿌리", "판", "방향", "일", "끝", "메모", "메모_reflection"), ["메모", "메모_reflection"])
    with pytest.raises(MigratedDefinitionInvalid, match="메모_reflection"):
        plan_for_names(table, {}, store_id="store-of-the-test")


def test_a_word_the_table_does_not_have_stops_before_anything_changes(tmp_path: Path) -> None:
    with pytest.raises(UnknownStageWords) as refused:
        plan_for_names(None, {"concept": 4, "컨샙": 2}, store_id="store-of-the-test")
    assert refused.value.counts == {"컨샙": 2}
    path, _ = _store(tmp_path / "store.sqlite3")
    plan = plan_for_names(None, {}, store_id="store-of-the-test")
    _as_old(path, {**{one.stage_id: one.name for one in PRODUCT_DEFINITION.stages}, ids.IDEA_ID: "몰랐던 글자"})
    before = Path(path).read_bytes()
    connection = open_database(path)
    with pytest.raises(UnknownStageWords):
        migrate_store(connection, plan, 1.0)
    connection.close()
    assert needs_migration(open_database(path))
    assert Path(path).read_bytes() == before


def test_an_upgraded_old_shape_is_migrated_too() -> None:
    """``note`` 칸 앞의 옛 꼴도 글자를 식별자로 옮긴 뒤 형태의 상향을 지난다."""
    old = open_database(":memory:")
    old.executescript(
        "CREATE TABLE item_revision ("
        " birth INTEGER PRIMARY KEY, item_no INTEGER NOT NULL,"
        " ordinal INTEGER NOT NULL, verb TEXT NOT NULL"
        "   CHECK (verb IN ('add', 'modify', 'delete')),"
        " stage_tag TEXT CHECK (verb = 'add' OR stage_tag IS NULL),"
        " gist TEXT NOT NULL, body TEXT NOT NULL, body_digest BLOB NOT NULL,"
        " knot_ref INTEGER, disposition TEXT, captured_at REAL NOT NULL,"
        " actor TEXT, UNIQUE (item_no, ordinal));"
    )
    old.execute(
        "INSERT INTO item_revision (birth, item_no, ordinal, verb, stage_tag, gist, body, body_digest, captured_at)"
        " VALUES (7, 3, 1, 'add', '컨셉', '요지', '본문', X'00', 5.0)"
    )
    old.commit()
    migrate_store(old, plan_for_names(None, stored_words(old), store_id="store-of-the-test"), 1.0)
    install_schema(old)
    install_schema(old)
    assert old.execute("SELECT stage_id FROM item_revision WHERE item_no = 3").fetchone() == (ids.CONCEPT_ID,)
    assert "note" in {str(row[1]) for row in old.execute("PRAGMA table_info(item_revision)")}
    old.close()


# ------------------------------------------------------------ 표가 없고 제품이 전에 쓰던 이름만 쥔 저장소

KOREAN_WORDS: Dict[str, str] = {
    ids.PROJECT_ID: "프로젝트", ids.GENERATION_ID: "세대", ids.IDEA_ID: "아이디어", ids.CONCEPT_ID: "컨셉",
    ids.STRUCTURE_ID: "구조설계", ids.BEHAVIOUR_ID: "동작설계", ids.IMPLEMENTATION_ID: "구현",
    ids.INTEGRATION_ID: "통합", ids.REFLECTION_ID: "반성",
}


def test_a_store_of_former_names_without_a_file_keeps_them_as_its_first_names(tmp_path: Path) -> None:
    path, _ = _store(tmp_path / "store.sqlite3")
    before = _picture(path)
    _as_old(path, KOREAN_WORDS)
    _migrated(path, None)
    assert _picture(path) == before
    ctx = attach_body_context(path)
    latest = ctx.stage_definitions().latest()
    ctx.close()
    assert latest is not None and latest.revision_no == 1
    names = latest.definition.names_by_stage_id()
    assert {one: names[one] for one in KOREAN_WORDS} == KOREAN_WORDS
    assert names[ids.IDEA_REFLECTION_ID] == "아이디어_reflection"
    assert names[ids.PROBE_ID] == "probe" and names[ids.PROBE_REFLECTION_ID] == "probe_reflection"
    assert latest.definition.chain_faults() == ()


def test_only_the_names_differ_from_the_product_s_definition() -> None:
    """한 stage 만 쓴 저장소에서도 chain 전체가 한쪽의 이름이고, 식별자·전이·성격·역할은 제품의 것이다."""
    definition = plan_for_names(None, {"프로젝트": 1, "컨셉": 2}, store_id="store-of-the-test").definition
    product = {one.stage_id: one for one in PRODUCT_DEFINITION.stages}
    assert definition.names_by_stage_id()[ids.REFLECTION_ID] == "반성"
    assert tuple(replace(one, name=product[one.stage_id].name) for one in definition.stages) == PRODUCT_DEFINITION.stages
    assert replace(definition, stages=PRODUCT_DEFINITION.stages) == PRODUCT_DEFINITION


def test_the_first_names_are_the_same_with_the_file_and_without_it() -> None:
    words = {word: 1 for word in KOREAN}
    without, withit = (
        plan_for_names(old, words, store_id="store-of-the-test").definition.names_by_stage_id()
        for old in (None, korean_default())
    )
    assert {one: without[one] for one in withit} == withit


def test_names_of_now_and_of_before_together_are_the_names_of_now(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("WARNING"):
        plan = plan_for_names(None, {"concept": 1, "컨셉": 2}, store_id="store-of-the-test")
    assert plan.definition == PRODUCT_DEFINITION
    assert plan.id_by_word["컨셉"] == plan.id_by_word["concept"] == ids.CONCEPT_ID
    assert "컨셉" in caplog.text


@pytest.mark.parametrize("words", [{}, {"concept": 1}, {"project": 1, "idea": 4}])
def test_a_store_without_former_names_takes_the_product_s_definition(words: Dict[str, int]) -> None:
    assert plan_for_names(None, words, store_id="store-of-the-test").definition == PRODUCT_DEFINITION
