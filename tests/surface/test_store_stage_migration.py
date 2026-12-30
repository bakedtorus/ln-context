"""저장소 디렉터리 하나의 이행 — 사본, 사람의 답, 멈춤."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Dict, Mapping

import pytest
from surface_stage import CONCEPT, STRUCTURE, SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.body_assembly import attach_body_context
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition_migration import NamesNeedAnAnswer, UnknownStageWords
from lncontext.body.stage_definition_store import STAGE_DEFINITION_TABLE
from lncontext.body.stage_names_answer import ANSWER_FILE_NAME, answer_beside
from lncontextservice.surface.store_stage_migration import migrate_site

OTHER_NAMES: Mapping[str, str] = {
    ids.PROJECT_ID: "뿌리", ids.GENERATION_ID: "판", ids.IDEA_ID: "메모", ids.CONCEPT_ID: "뜻",
    ids.STRUCTURE_ID: "뼈대", ids.BEHAVIOUR_ID: "움직임", ids.IMPLEMENTATION_ID: "만듦",
    ids.INTEGRATION_ID: "맞춤", ids.REFLECTION_ID: "되새김",
}
DOMAIN = {
    "chain_order": list(OTHER_NAMES.values()),
    "transitions": {
        "뿌리": ["판", "메모"], "판": ["뜻"], "메모": ["메모"], "뜻": ["뼈대"],
        "뼈대": ["움직임"], "움직임": ["만듦"], "만듦": ["맞춤"], "맞춤": ["되새김"], "되새김": [],
    },
    "disposition_tags": ["되새김"],
}


def _old_site(root: Path, words: Mapping[str, str], domain: Dict[str, object] | None = None) -> Path:
    site = root / ".ln_context"
    site.mkdir(parents=True)
    database = site / "store.sqlite3"
    stage = SurfaceStage(str(database))
    stage.number_of("구조", STRUCTURE, stage.number_of("뜻", CONCEPT))
    stage.close()
    connection = sqlite3.connect(database)
    for stage_id, word in words.items():
        connection.execute("UPDATE item_revision SET stage_id = ? WHERE stage_id = ?", (word, stage_id))
    connection.execute("ALTER TABLE item_revision RENAME COLUMN stage_id TO stage_tag")
    connection.execute(f"DROP TABLE {STAGE_DEFINITION_TABLE}")
    connection.commit()
    connection.close()
    if domain is not None:
        (site / "domain.json").write_text(json.dumps(domain), encoding="utf-8")
    return site


def _product_names() -> Dict[str, str]:
    return {one.stage_id: one.name for one in PRODUCT_DEFINITION.stages}


def _listing(site: Path) -> set[str]:
    return {one.name for one in site.iterdir() if not one.name.startswith("store.sqlite3") and one.is_file()}


def test_a_store_of_the_product_s_names_is_moved_and_the_old_one_is_kept(tmp_path: Path) -> None:
    site = _old_site(tmp_path, _product_names())
    result = migrate_site(site, clock=lambda: 0.0)
    assert result.moved and result.copy == site / "store-before-stage-ids-19700101T000000Z.sqlite3"
    assert "concept" in result.stage_names
    if os.name == "posix":
        assert result.copy.stat().st_mode & 0o777 == 0o600
    kept = sqlite3.connect(result.copy)
    assert kept.execute("SELECT COUNT(*) FROM item_revision WHERE stage_tag = 'concept'").fetchone() == (1,)
    kept.close()
    ctx = attach_body_context(str(site / "store.sqlite3"))
    assert ctx.process_definition().name_of(ids.CONCEPT_ID) == "concept"
    ctx.close()


def test_moving_again_does_nothing(tmp_path: Path) -> None:
    site = _old_site(tmp_path, _product_names())
    migrate_site(site)
    listing = _listing(site)
    assert migrate_site(site).moved is False
    assert _listing(site) == listing


def test_a_directory_without_a_store_has_nothing_to_move(tmp_path: Path) -> None:
    assert migrate_site(tmp_path).moved is False


def test_a_chain_that_needs_an_answer_is_left_as_it_is(tmp_path: Path) -> None:
    site = _old_site(tmp_path, OTHER_NAMES, DOMAIN)
    before, listing = (site / "store.sqlite3").read_bytes(), _listing(site)
    with pytest.raises(NamesNeedAnAnswer):
        migrate_site(site)
    assert (site / "store.sqlite3").read_bytes() == before and _listing(site) == listing


@pytest.mark.parametrize("answer", [True, False])
def test_the_answer_written_beside_the_store_is_taken(tmp_path: Path, answer: bool) -> None:
    site = _old_site(tmp_path, OTHER_NAMES, DOMAIN)
    (site / ANSWER_FILE_NAME).write_text(json.dumps({"takes_product_chain": answer}), encoding="utf-8")
    assert answer_beside(site) is answer
    assert migrate_site(site).moved
    ctx = attach_body_context(str(site / "store.sqlite3"))
    names = ctx.process_definition().names()
    ctx.close()
    assert (names.get(ids.CONCEPT_ID) == "뜻") is answer
    assert "뜻" in names.values()


@pytest.mark.parametrize("content", ["{}", "[]", '{"takes_product_chain": "yes"}'])
def test_an_answer_of_another_shape_is_loud(tmp_path: Path, content: str) -> None:
    (tmp_path / ANSWER_FILE_NAME).write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="has to be"):
        answer_beside(tmp_path)


def test_a_word_outside_the_definition_stops_without_a_copy(tmp_path: Path) -> None:
    site = _old_site(tmp_path, {**_product_names(), ids.STRUCTURE_ID: "몰랐던 글자"})
    listing = _listing(site)
    with pytest.raises(UnknownStageWords, match="몰랐던 글자"):
        migrate_site(site)
    assert _listing(site) == listing
