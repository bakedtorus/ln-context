"""정의가 서기 전의 보관물(stage 를 이름으로 적은 것)을 빈 저장소에 붓는다."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest
from surface_stage import CONCEPT, GENERATION, STOREHOUSE, STRUCTURE, SurfaceStage
from test_recovery_stage_merge import Opened, _as_old_backup, _export, _semanjo
from test_recovery_stage_merge import opened as opened  # noqa: PLC0414

from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.archive.cli import IMPORT
from lncontext.archive.cli import main as archive_main
from lncontext.body import product_stage_ids as ids
from lncontext.body.body_assembly import attach_body_context
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.store_identity import IDENTITY_TABLE
from lncontext.interface_text import ROOT_NODE_NO
from lncontext.store.store_qualification import DOMAIN_FILE_NAME


def _pour(target: Path, backup: Path, domain: Optional[Dict[str, Any]] = None) -> Tuple[int, str]:
    import io

    target.mkdir(parents=True)
    if domain is not None:
        (target / DOMAIN_FILE_NAME).write_text(json.dumps(domain, ensure_ascii=False), encoding="utf-8")
    sink = io.StringIO()
    return archive_main([IMPORT, str(target / "store.sqlite3"), str(backup)], sink=sink), sink.getvalue()


def _picture(path: Path) -> Dict[int, Tuple[Optional[str], str, bool]]:
    ctx = attach_body_context(str(path))
    try:
        process = ctx.process_definition()
        named: Dict[int, Tuple[Optional[str], str, bool]] = {}
        for row in ctx.tree_state().each():
            stage = ctx.projection().stage_tag_of(row.item_no)
            named[row.item_no] = (None if stage is None else process.name_of(stage), row.state, row.is_open_leaf)
        return named
    finally:
        ctx.close()


def _home(opened: Opened) -> SurfaceStage:
    stage = opened("home")
    concept = stage.number_of("결정", CONCEPT, stage.number_of("세대", GENERATION, ROOT_NODE_NO))
    stage.verdict_under(stage.number_of("구조", STRUCTURE, concept))
    stage.number_of("열린 결정", CONCEPT, stage.generation())
    stage.number_of("구상", STOREHOUSE, ROOT_NODE_NO)
    return stage


def test_a_backup_of_the_default_names_is_poured_with_every_stage_and_state(opened: Opened, tmp_path: Path) -> None:
    home = _home(opened)
    before = _picture(Path(str(home.assembly.database_path())))
    code, told = _pour(tmp_path / "poured", _as_old_backup(_export(home), tmp_path / "old"))
    assert code == 0, told
    assert _picture(tmp_path / "poured" / "store.sqlite3") == before
    ctx = attach_body_context(str(tmp_path / "poured" / "store.sqlite3"))
    try:
        latest = ctx.stage_definitions().latest()
        assert latest is not None and (latest.revision_no, latest.definition) == (1, PRODUCT_DEFINITION)
    finally:
        ctx.close()


def test_the_names_the_default_chain_had_before_need_no_file(opened: Opened, tmp_path: Path) -> None:
    korean = {"project": "프로젝트", "generation": "세대", "concept": "컨셉", "idea": "아이디어"}
    home = opened("home", replace(PRODUCT_DEFINITION, stages=tuple(
        replace(one, name=korean.get(one.name, one.name)) for one in PRODUCT_DEFINITION.stages
    )))
    concept = home.number_of("결정", "컨셉", home.number_of("세대", "세대", ROOT_NODE_NO))
    code, told = _pour(tmp_path / "poured", _as_old_backup(_export(home), tmp_path / "old"))
    assert code == 0, told
    ctx = attach_body_context(str(tmp_path / "poured" / "store.sqlite3"))
    try:
        assert ctx.projection().stage_tag_of(concept) == ids.CONCEPT_ID
    finally:
        ctx.close()


_SEMANJO_FILE = {
    "chain_order": ["프로젝트", "시즌", "배경설정", "전개방향", "이야기구성", "이야기묘사", "재형식화요소", "반성"],
    "transitions": {
        "프로젝트": ["시즌", "배경설정"], "시즌": ["전개방향"], "전개방향": ["이야기구성"], "이야기구성": ["이야기묘사"],
        "이야기묘사": ["재형식화요소"], "재형식화요소": ["반성"], "반성": [], "배경설정": ["배경설정"],
    },
    "disposition_tags": ["반성"],
}


def _semanjo_backup(opened: Opened, tmp_path: Path) -> Tuple[Path, List[int]]:
    home = opened("home", _semanjo())
    season = home.number_of("첫 시즌", "시즌", ROOT_NODE_NO)
    nodes = [season, home.number_of("전개", "전개방향", season), home.number_of("배경", "배경설정", ROOT_NODE_NO)]
    return _as_old_backup(_export(home), tmp_path / "old"), nodes


def test_a_backup_of_a_store_s_own_names_is_poured_with_its_stage_file(opened: Opened, tmp_path: Path) -> None:
    backup, nodes = _semanjo_backup(opened, tmp_path)
    code, told = _pour(tmp_path / "poured", backup, _SEMANJO_FILE)
    assert code == 0, told
    names = _picture(tmp_path / "poured" / "store.sqlite3")
    assert [names[one][0] for one in nodes] == ["시즌", "전개방향", "배경설정"]


def test_without_the_stage_file_nothing_is_poured_and_the_way_on_is_said(opened: Opened, tmp_path: Path) -> None:
    backup, _ = _semanjo_backup(opened, tmp_path)
    code, told = _pour(tmp_path / "poured", backup)
    assert code == 1
    assert "domain.json" in told and "plan_recovery_merge" in told and "시즌" in told
    assert len(_picture(tmp_path / "poured" / "store.sqlite3")) == 1  # 뿌리 하나 — 아무것도 붓지 않았다


@pytest.mark.parametrize("broken", ["{", "[]"])
def test_a_broken_stage_file_is_loud(opened: Opened, tmp_path: Path, broken: str) -> None:
    backup, _ = _semanjo_backup(opened, tmp_path)
    target = tmp_path / "poured"
    target.mkdir()
    (target / DOMAIN_FILE_NAME).write_text(broken, encoding="utf-8")
    with pytest.raises(ValueError):
        archive_main([IMPORT, str(target / "store.sqlite3"), str(backup)])


def _without_identity(backup: Path, target: Path) -> Path:
    """저장소의 식별자가 서기 전의 보관물 — 그 표가 아예 없다."""
    shutil.copytree(backup, target)
    (target / f"{IDENTITY_TABLE}.jsonl").unlink()
    manifest = json.loads((target / MANIFEST_NAME).read_text("utf-8"))
    del manifest[IDENTITY_TABLE]
    (target / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False), "utf-8")
    return target


def _ids_by_name(path: Path) -> Dict[str, str]:
    ctx = attach_body_context(str(path))
    try:
        latest = ctx.stage_definitions().latest()
        assert latest is not None
        return {one.name: str(one.stage_id) for one in latest.definition.stages}
    finally:
        ctx.close()


def test_copies_of_one_store_poured_apart_hold_one_id_for_a_stage_of_their_own(opened: Opened, tmp_path: Path) -> None:
    backup, _ = _semanjo_backup(opened, tmp_path)
    for name in ("here", "there"):
        code, told = _pour(tmp_path / name, backup, _SEMANJO_FILE)
        assert code == 0, told
    here, there = (_ids_by_name(tmp_path / name / "store.sqlite3") for name in ("here", "there"))
    assert here == there


def test_a_backup_that_names_no_store_takes_the_ids_of_the_store_it_is_poured_into(opened: Opened, tmp_path: Path) -> None:
    """Two projects that happen to use one word are two stages: with no store named in the backup, neither may stand for both."""
    backup, _ = _semanjo_backup(opened, tmp_path)
    unnamed = _without_identity(backup, tmp_path / "unnamed")
    for name in ("one project", "another project"):
        code, told = _pour(tmp_path / name, unnamed, _SEMANJO_FILE)
        assert code == 0, told
    one, another = (_ids_by_name(tmp_path / name / "store.sqlite3") for name in ("one project", "another project"))
    own = [word for word in one if word in _SEMANJO_FILE["chain_order"] and word != "프로젝트"]
    assert own and all(one[word] != another[word] for word in own)
