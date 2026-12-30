"""설치기의 «stage definition» 걸음 — 이름으로 stage 를 적던 저장소를 옮기고, 사람의 답을 받는다."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping, Optional

import pytest

from lncontext.body import product_stage_ids as ids
from lncontext.body.body_assembly import attach_body_context
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.schema import (
    LEGACY_UNRECORDED_RELOCATION_REASON,
    UNRECORDED_RELOCATION_REASON,
    install_schema,
)
from lncontext.body.stage_definition_store import STAGE_DEFINITION_TABLE
from lncontext.interface_text import MIGRATION_RELOCATION
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontext.store.store_qualification import DOMAIN_FILE_NAME, STORE_FILE_NAME
from lncontextservice.installer.project_registry_step import project_registry_step
from lncontextservice.installer.project_wiring import install_project
from lncontextservice.installer.stage_definition_step import stage_definition_outcome, stage_definition_outcomes
from lncontextservice.installer.store_label_step import store_label_step
from lncontext.body.stage_names_answer import ANSWER_FILE_NAME
from lninstallbase.install_outcome import STATE_DIFFERENT, STATE_SAME, STATE_SKIPPED, STATE_WROTE
from lninstallbase.installer_run import PROJECT_LAYER, UsageError, parse_arguments
from lninstallbase.locations import InstallerLocations

OTHER_NAMES: Mapping[str, str] = {
    ids.PROJECT_ID: "뿌리", ids.GENERATION_ID: "판", ids.CONCEPT_ID: "뜻", ids.STRUCTURE_ID: "뼈대",
    ids.BEHAVIOUR_ID: "움직임", ids.IMPLEMENTATION_ID: "만듦", ids.INTEGRATION_ID: "맞춤", ids.REFLECTION_ID: "되새김",
    ids.IDEA_ID: "창고",
}
OTHER_NAMES_DOMAIN = {
    "chain_order": [*(name for one, name in OTHER_NAMES.items() if one != ids.IDEA_ID), "창고"],
    "transitions": {
        "뿌리": ["판", "창고"],
        "판": ["뜻"],
        "뜻": ["뼈대"],
        "뼈대": ["움직임"],
        "움직임": ["만듦"],
        "만듦": ["맞춤"],
        "맞춤": ["되새김"],
        "되새김": [],
        "창고": ["창고"],
    },
    "disposition_tags": ["되새김"],
}


def _old_project(root: Path, words: Mapping[str, str], domain: Optional[Mapping[str, object]] = None) -> Path:
    """이름으로 stage 를 적은 빈 저장소의 프로젝트."""
    site = root / STORE_DIRECTORY_NAME
    site.mkdir(parents=True)
    connection = open_database(str(site / STORE_FILE_NAME))
    install_schema(connection)
    connection.execute("UPDATE item_revision SET stage_id = ? WHERE item_no = 0", (words[ids.PROJECT_ID],))
    connection.execute("ALTER TABLE item_revision RENAME COLUMN stage_id TO stage_tag")
    connection.execute(f"DROP TABLE {STAGE_DEFINITION_TABLE}")
    connection.commit()
    connection.close()
    if domain is not None:
        (site / DOMAIN_FILE_NAME).write_text(json.dumps(domain, ensure_ascii=False), encoding="utf-8")
    return site


def _product_words() -> Mapping[str, str]:
    return {one.stage_id: one.name for one in PRODUCT_DEFINITION.stages}


def _root(site: Path) -> str:
    ctx = attach_body_context(str(site / STORE_FILE_NAME))
    try:
        process = ctx.process_definition()
        return process.name_of(process.root_tag())
    finally:
        ctx.close()


def test_a_store_of_the_product_s_names_is_moved_once(tmp_path: Path) -> None:
    site = _old_project(tmp_path / "plain", _product_words())
    outcome = stage_definition_outcome(site)
    assert outcome.state == STATE_WROTE and "store-before-stage-ids-" in outcome.why
    assert stage_definition_outcome(site).state == STATE_SAME
    assert _root(site) == "project"


def test_a_directory_without_a_store_is_skipped(tmp_path: Path) -> None:
    assert stage_definition_outcome(tmp_path).state == STATE_SKIPPED


def test_a_chain_under_other_names_says_what_to_ask_and_is_left_alone(tmp_path: Path) -> None:
    site = _old_project(tmp_path / "ergo", OTHER_NAMES, OTHER_NAMES_DOMAIN)
    before = (site / STORE_FILE_NAME).read_bytes()
    outcome = stage_definition_outcome(site)
    assert outcome.state == STATE_DIFFERENT
    assert "뜻 = concept" in outcome.cause and "--stage-names product" in outcome.action
    assert (site / STORE_FILE_NAME).read_bytes() == before and not (site / ANSWER_FILE_NAME).exists()


@pytest.mark.parametrize("word", ["product", "own"])
def test_the_project_command_takes_the_answer_and_the_later_steps_open_the_store(tmp_path: Path, word: str) -> None:
    site = _old_project(tmp_path / "ergo", OTHER_NAMES, OTHER_NAMES_DOMAIN)
    report = install_project(
        tmp_path / "ergo", InstallerLocations(interpreter="/usr/bin/python3", source_root="/nowhere/src"), False, registry_directory=tmp_path / "runtime", stage_names=word,
    )
    steps = {one.what: one for one in report.steps}
    assert steps["stage definition"].acted, steps["stage definition"]
    assert "no longer read" in steps["stage definition"].detail
    assert not any(one.failed for one in report.steps if one.what != "onboarding")
    assert _root(site) == "뿌리"
    ctx = attach_body_context(str(site / STORE_FILE_NAME))
    assert (ctx.process_definition().names().get(ids.CONCEPT_ID) == "뜻") is (word == "product")
    ctx.close()
    store_label_step(tmp_path / "ergo")
    project_registry_step(tmp_path / "ergo", tmp_path / "runtime")


def test_without_the_answer_the_later_step_is_skipped_not_raised(tmp_path: Path) -> None:
    _old_project(tmp_path / "ergo", OTHER_NAMES, OTHER_NAMES_DOMAIN)
    report = install_project(tmp_path / "ergo", InstallerLocations(interpreter="/usr/bin/python3", source_root="/nowhere/src"), False, registry_directory=tmp_path / "runtime")
    steps = {one.what: one for one in report.steps}
    assert steps["stage definition"].differs and steps["store label"].skipped


def test_a_word_the_domain_does_not_have_fails_with_its_cause(tmp_path: Path) -> None:
    site = _old_project(tmp_path / "odd", {**_product_words(), ids.PROJECT_ID: "몰랐던 글자"})
    outcome = stage_definition_outcome(site)
    assert outcome.failed and "몰랐던 글자" in outcome.cause


def test_one_store_that_raises_does_not_stop_the_next(tmp_path: Path) -> None:
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / STORE_FILE_NAME).write_bytes(b"not a database")
    good = _old_project(tmp_path / "plain", _product_words())
    first, second = stage_definition_outcomes([broken, good])
    assert first.failed and second.state == STATE_WROTE


@pytest.mark.parametrize("arguments", [
    ["project", "--stage-names"], ["project", "--stage-names", "maybe"], ["--stage-names", "own"],
    ["project", "--stage-names", "own", "--stage-names", "own"],
])
def test_a_wrong_use_of_the_answer_argument_is_a_usage_error(arguments: list[str]) -> None:
    with pytest.raises(UsageError, match="--stage-names"):
        parse_arguments(arguments, accepted=frozenset(), project_layer=True, usage=lambda: "")


def test_the_answer_argument_goes_with_the_other_project_words() -> None:
    parsed = parse_arguments(
        ["project", "--use-main-store", "--stage-names", "own"], accepted=frozenset(), project_layer=True,
        usage=lambda: "",
    )
    assert (parsed.layer, parsed.choice, parsed.stage_names) == (PROJECT_LAYER, "--use-main-store", "own")


def test_the_vocabulary_lift_rebuilds_the_state_table_with_its_close_basis(tmp_path: Path) -> None:
    """The lift copies tree_state without close_basis; the same install must rebuild the table, not keep the copy."""
    database = tmp_path / STORE_FILE_NAME
    connection = open_database(str(database))
    try:
        install_schema(connection)
        # an old store: a relocation still carries the legacy reason, so the lift runs
        connection.execute(
            "INSERT INTO derivation_migration (child_no, old_parent, new_parent, cause, reason, at)"
            " VALUES (0, 0, 0, ?, ?, 1.0)", (MIGRATION_RELOCATION, LEGACY_UNRECORDED_RELOCATION_REASON),
        )
        # a row the copy would carry over as it is: resolved, with no basis
        connection.execute("UPDATE tree_state SET state = 'resolved', close_no = 0, close_basis = NULL WHERE item_no = 0")
        connection.commit()

        install_schema(connection)

        state, basis = connection.execute("SELECT state, close_basis FROM tree_state WHERE item_no = 0").fetchone()
        assert (state == "resolved") == (basis is not None)
        assert connection.execute("SELECT reason FROM derivation_migration").fetchone()[0] == UNRECORDED_RELOCATION_REASON
    finally:
        connection.close()


def test_a_new_store_begins_with_the_template_named(tmp_path: Path) -> None:
    root = tmp_path / "fresh"
    root.mkdir()
    report = install_project(root, InstallerLocations(interpreter="/usr/bin/python3", source_root="/nowhere/src"), True,
                             template="research")
    steps = {one.what: one for one in report.steps}
    assert steps["stage definition"].acted and "research" in steps["stage definition"].detail
    ctx = attach_body_context(str(root / STORE_DIRECTORY_NAME / STORE_FILE_NAME))
    try:
        assert "question" in ctx.process_definition().names().values()
    finally:
        ctx.close()
    # 이미 정의가 있는 저장소에는 template 을 줄 수 없다 — 바꾸는 명령을 안내한다.
    again = install_project(root, InstallerLocations(interpreter="/usr/bin/python3", source_root="/nowhere/src"), True,
                            template="project")
    refused = {one.what: one for one in again.steps}["stage definition"]
    assert refused.failed and "export" in refused.action
    assert _root(root / STORE_DIRECTORY_NAME) == "project"


def test_a_template_that_is_not_there_is_refused_before_a_store_is_made(tmp_path: Path) -> None:
    root = tmp_path / "fresh"
    root.mkdir()
    report = install_project(root, InstallerLocations(interpreter="/usr/bin/python3", source_root="/nowhere/src"), True,
                             template="novel")
    steps = {one.what: one for one in report.steps}
    assert steps["stage definition"].failed and "software_design" in steps["stage definition"].action
    assert steps["store label"].skipped
    assert not (root / STORE_DIRECTORY_NAME / STORE_FILE_NAME).exists()


@pytest.mark.parametrize("arguments", [
    ["project", "--template"], ["--template", "research"], ["project", "--template", "a", "--template", "b"],
    ["project", "--template", "--stage-names", "own"],
])
def test_a_wrong_use_of_the_template_argument_is_a_usage_error(arguments: list[str]) -> None:
    with pytest.raises(UsageError):
        parse_arguments(arguments, accepted=frozenset(), project_layer=True, usage=lambda: "")


def test_the_template_argument_is_read() -> None:
    parsed = parse_arguments(["project", "--template", "research"], accepted=frozenset(), project_layer=True, usage=lambda: "")
    assert parsed.template == "research"


def test_a_stage_file_beside_a_store_that_is_not_there_yet_is_said_aloud(tmp_path: Path) -> None:
    """새 저장소는 그 파일을 읽지 않는다 — 말없이 기본 stage 로 시작하지 않는다."""
    root = tmp_path / "fresh"
    site = root / STORE_DIRECTORY_NAME
    site.mkdir(parents=True)
    (site / DOMAIN_FILE_NAME).write_text('{"chain_order": ["root", "note", "reflection"]}', encoding="utf-8")
    report = install_project(root, InstallerLocations(interpreter="/usr/bin/python3", source_root="/nowhere/src"), True)
    step = {one.what: one for one in report.steps}["stage definition"]
    assert not step.failed and not step.acted
    assert "names stages" in step.detail and "--template" in step.detail and "export" in step.detail
