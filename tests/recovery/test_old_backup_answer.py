"""옛 백업을 붓는 쪽이 저장소 옆의 답 파일을 읽고, 못 정한 까닭마다 그 까닭을 푸는 길을 말한다."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict

import pytest
from test_old_backup_poured import _SEMANJO_FILE, _ids_by_name, _picture, _pour, _semanjo_backup
from test_recovery_stage_merge import Opened, _as_old_backup, _export
from test_recovery_stage_merge import opened as opened  # noqa: PLC0414
from test_old_backup_names import FOREIGN, _file, _named

from lncontext.archive.cli import IMPORT
from lncontext.archive.cli import main as archive_main
from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_names_answer import ANSWER_FILE_NAME, ANSWER_KEY
from lncontext.store.store_qualification import DOMAIN_FILE_NAME


def _foreign_backup(opened: Opened, tmp_path: Path) -> tuple[Path, int]:
    home, concept = _named(opened, FOREIGN)
    return _as_old_backup(_export(home), tmp_path / "old"), concept


def _pour_answered(target: Path, backup: Path, answer: str, domain: Dict[str, Any]) -> tuple[int, str]:
    import io

    target.mkdir(parents=True)
    (target / DOMAIN_FILE_NAME).write_text(json.dumps(domain, ensure_ascii=False), encoding="utf-8")
    (target / ANSWER_FILE_NAME).write_text(answer, encoding="utf-8")
    sink = io.StringIO()
    return archive_main([IMPORT, str(target / "store.sqlite3"), str(backup)], sink=sink), sink.getvalue()


@pytest.mark.parametrize("answer", [True, False])
def test_the_answer_decides_whose_stages_the_poured_names_are(opened: Opened, tmp_path: Path, answer: bool) -> None:
    backup, concept = _foreign_backup(opened, tmp_path)
    code, told = _pour_answered(tmp_path / "poured", backup, json.dumps({ANSWER_KEY: answer}), _file(FOREIGN))
    assert code == 0, told
    store = tmp_path / "poured" / "store.sqlite3"
    assert _picture(store)[concept][0] == FOREIGN["concept"]
    assert (_ids_by_name(store)[FOREIGN["concept"]] == ids.CONCEPT_ID) is answer


def test_a_chain_that_needs_an_answer_says_the_two_answers_and_the_names(opened: Opened, tmp_path: Path) -> None:
    backup, _ = _foreign_backup(opened, tmp_path)
    code, told = _pour(tmp_path / "poured", backup, _file(FOREIGN))
    assert code == 1 and "뜻 = concept" in told
    assert ANSWER_FILE_NAME in told and f'{{"{ANSWER_KEY}": true}}' in told and f'{{"{ANSWER_KEY}": false}}' in told
    assert "plan_recovery_merge" in told and DOMAIN_FILE_NAME not in told


def test_words_no_file_names_ask_for_the_file(opened: Opened, tmp_path: Path) -> None:
    backup, _ = _semanjo_backup(opened, tmp_path)
    code, told = _pour(tmp_path / "poured", backup)
    assert code == 1 and f"Put the {DOMAIN_FILE_NAME}" in told and ANSWER_FILE_NAME not in told
    assert "plan_recovery_merge" in told


def test_words_the_file_there_does_not_name_ask_for_the_right_one(opened: Opened, tmp_path: Path) -> None:
    backup, _ = _semanjo_backup(opened, tmp_path)
    other = json.loads(json.dumps(_SEMANJO_FILE, ensure_ascii=False).replace("시즌", "다른 시즌"))
    code, told = _pour(tmp_path / "poured", backup, other)
    assert code == 1 and "'시즌'" in told and "does not have these words" in told and "Put the" not in told
    assert len(_picture(tmp_path / "poured" / "store.sqlite3")) == 1


def test_a_file_whose_chain_breaks_the_rules_asks_to_correct_it(opened: Opened, tmp_path: Path) -> None:
    """The closing that the idea chain needs has a name that is taken."""
    home = opened("home", replace(PRODUCT_DEFINITION, stages=tuple(
        replace(one, name={"idea": "메모"}.get(one.name, one.name)) for one in PRODUCT_DEFINITION.stages
    )))
    home.number_of("구상", "메모", 0)
    backup = _as_old_backup(_export(home), tmp_path / "old")
    table = {
        "chain_order": ["project", "메모", "메모_reflection", "뜻"],
        "transitions": {"project": ["메모", "메모_reflection"], "메모": ["메모"], "메모_reflection": ["뜻"], "뜻": []},
        "disposition_tags": ["뜻"],
    }
    code, told = _pour(tmp_path / "poured", backup, table)
    assert code == 1 and "메모_reflection" in told and f"Correct what the {DOMAIN_FILE_NAME}" in told
    assert len(_picture(tmp_path / "poured" / "store.sqlite3")) == 1


@pytest.mark.parametrize("broken", ["{", "[]", '{"takes_product_chain": "yes"}'])
def test_an_answer_of_another_shape_pours_nothing(opened: Opened, tmp_path: Path, broken: str) -> None:
    backup, _ = _foreign_backup(opened, tmp_path)
    code, told = _pour_answered(tmp_path / "poured", backup, broken, _file(FOREIGN))
    assert code == 1 and ANSWER_FILE_NAME in told
    assert len(_picture(tmp_path / "poured" / "store.sqlite3")) == 1


def test_a_backup_that_holds_its_definition_does_not_read_the_answer(opened: Opened, tmp_path: Path) -> None:
    home, concept = _named(opened, FOREIGN)
    import io

    target = tmp_path / "poured"
    target.mkdir()
    (target / ANSWER_FILE_NAME).write_text("{", encoding="utf-8")
    sink = io.StringIO()
    assert archive_main([IMPORT, str(target / "store.sqlite3"), str(_export(home))], sink=sink) == 0, sink.getvalue()
    assert _picture(target / "store.sqlite3")[concept][0] == FOREIGN["concept"]


def test_neither_file_beside_the_store_is_read_for_a_backup_that_holds_its_definition(opened: Opened, tmp_path: Path) -> None:
    """붓는 문이 받는 두 길은 stage 를 이름으로 적은 백업일 때만 불린다."""
    from lncontext.archive.store_archive import StoreArchive
    from lncontext.body.schema import install_schema
    from lncontext.store.sqlite_database import open_database

    home, _ = _named(opened, FOREIGN)
    read: list[str] = []

    def table() -> None:
        read.append("domain.json")

    def answer() -> None:
        read.append("answer")

    for name, backup, expected in (
        ("new", _export(home), []), ("old", _foreign_default(opened, tmp_path), ["domain.json", "answer"]),
    ):
        connection = open_database(str(tmp_path / f"{name}.sqlite3"))
        try:
            install_schema(connection)
            StoreArchive(connection).import_from(backup, table, answer)
        finally:
            connection.close()
        assert read == expected


def _foreign_default(opened: Opened, tmp_path: Path) -> Path:
    plain = opened("plain")
    plain.number_of("구상", "idea", 0)
    return _as_old_backup(_export(plain), tmp_path / "plain-old")
