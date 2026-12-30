"""What an older backup's stage names become when it is poured.

The design leaves the old letters as the first names of the first revision. The design pours an older backup
with the migration's own plan, and the migration takes the person's answer about a chain of the product's shape.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Dict

from surface_stage import SurfaceStage
from test_old_backup_poured import _picture, _pour
from test_recovery_stage_merge import Opened, _as_old_backup, _export
from test_recovery_stage_merge import opened as opened  # noqa: PLC0414

from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.interface_text import ROOT_NODE_NO
from lncontext.body.stage_names_answer import ANSWER_FILE_NAME, ANSWER_KEY

KOREAN: Dict[str, str] = {
    "project": "프로젝트", "generation": "세대", "idea": "아이디어", "concept": "컨셉", "structure": "구조설계",
    "behaviour": "동작설계", "implementation": "구현", "integration": "통합", "reflection": "반성",
}
FOREIGN: Dict[str, str] = {
    "project": "뿌리", "generation": "판", "idea": "메모", "concept": "뜻", "structure": "뼈대", "behaviour": "움직임",
    "implementation": "만듦", "integration": "맞춤", "reflection": "되새김",
}


def _named(opened: Opened, names: Dict[str, str]) -> tuple[SurfaceStage, int]:
    home = opened("home", replace(PRODUCT_DEFINITION, stages=tuple(
        replace(one, name=names.get(one.name, one.name)) for one in PRODUCT_DEFINITION.stages
    )))
    generation = home.number_of("세대", names["generation"], ROOT_NODE_NO)
    return home, home.number_of("결정", names["concept"], generation)


def _file(names: Dict[str, str]) -> Dict[str, object]:
    order = list(names.values())
    work = [one for one in order[1:] if one != names["idea"]]
    table: Dict[str, list[str]] = {order[0]: [work[0], names["idea"]], names["idea"]: [names["idea"]]}
    table.update({one: work[at + 1:at + 2] for at, one in enumerate(work)})
    return {"chain_order": order, "transitions": table, "disposition_tags": [names["reflection"]]}


def test_with_its_stage_file_the_old_letters_stay_the_names(opened: Opened, tmp_path: Path) -> None:
    home, concept = _named(opened, KOREAN)
    code, told = _pour(tmp_path / "poured", _as_old_backup(_export(home), tmp_path / "old"), _file(KOREAN))
    assert code == 0, told
    assert _picture(tmp_path / "poured" / "store.sqlite3")[concept][0] == "컨셉"


def test_without_its_stage_file_the_old_letters_stay_the_names_or_nothing_is_poured(opened: Opened, tmp_path: Path) -> None:
    home, concept = _named(opened, KOREAN)
    code, _ = _pour(tmp_path / "poured", _as_old_backup(_export(home), tmp_path / "old"))
    assert code == 1 or _picture(tmp_path / "poured" / "store.sqlite3")[concept][0] == "컨셉"


def _asked(opened: Opened, tmp_path: Path, answer: bool) -> tuple[int, str, Path, int]:
    """A chain of the product's shape under names the product never used: its stage file stands, and maybe the answer."""
    home, concept = _named(opened, FOREIGN)
    target = tmp_path / "poured"
    backup = _as_old_backup(_export(home), tmp_path / "old")
    if answer:
        code, told = _pour_with_answer(target, backup)
    else:
        code, told = _pour(target, backup, _file(FOREIGN))
    return code, told, target / "store.sqlite3", concept


def _pour_with_answer(target: Path, backup: Path) -> tuple[int, str]:
    import io

    from lncontext.archive.cli import IMPORT
    from lncontext.archive.cli import main as archive_main
    from lncontext.store.store_qualification import DOMAIN_FILE_NAME

    target.mkdir(parents=True)
    (target / DOMAIN_FILE_NAME).write_text(json.dumps(_file(FOREIGN), ensure_ascii=False), encoding="utf-8")
    (target / ANSWER_FILE_NAME).write_text(json.dumps({ANSWER_KEY: True}), encoding="utf-8")
    sink = io.StringIO()
    return archive_main([IMPORT, str(target / "store.sqlite3"), str(backup)], sink=sink), sink.getvalue()


def test_a_chain_that_needs_an_answer_is_not_poured_without_one(opened: Opened, tmp_path: Path) -> None:
    code, told, store, _ = _asked(opened, tmp_path, answer=False)
    assert code == 1 and "plan_recovery_merge" in told
    assert len(_picture(store)) == 1


def test_the_refusal_does_not_ask_for_the_file_that_stands(opened: Opened, tmp_path: Path) -> None:
    _, told, _, _ = _asked(opened, tmp_path, answer=False)
    assert "Put the domain.json" not in told


def test_the_answer_written_beside_the_store_is_read(opened: Opened, tmp_path: Path) -> None:
    code, told, store, concept = _asked(opened, tmp_path, answer=True)
    assert code == 0, told
    assert _picture(store)[concept][0] == "뜻"
