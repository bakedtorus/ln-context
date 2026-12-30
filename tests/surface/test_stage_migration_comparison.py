"""이행은 작업 사본에서 먼저 옮겨 node 마다 대조하고, 다르면 저장소를 건드리지 않는다."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

import pytest
from surface_stage import CONCEPT, REFLECTION, STRUCTURE, SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.body_assembly import attach_body_context
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition_migration import NameMigration, plan_for_names
from lncontext.body.stage_definition_store import STAGE_DEFINITION_TABLE
from lncontext.body.stage_migration_comparison import MigrationChangedRecords
from lncontext.body.stage_names_answer import ANSWER_FILE_NAME
from lncontextservice.installer.stage_definition_step import stage_definition_outcome, stage_definition_outcomes
from lncontextservice.surface import store_stage_migration
from lncontextservice.surface.store_stage_migration import REHEARSAL_PREFIX, migrate_site
from lninstallbase.install_outcome import STATE_FAILED, STATE_WROTE

Plan = Callable[..., NameMigration]


def _planted(database: Path) -> Dict[str, int]:
    """verdict 로 닫힌 사슬, 이어받은 reflection, 미룬 reflection 이 함께 선 저장소."""
    stage = SurfaceStage(str(database))
    try:
        concept = stage.number_of("뜻", CONCEPT)
        structure = stage.number_of("뼈대", STRUCTURE, concept)
        behaviour, implementation, integration = stage.ladder(structure)
        done = stage.number_of("된 것", REFLECTION, integration, verdict="done")
        later = stage.number_of("미룬 것", REFLECTION, integration)
        assert stage.write.work_ledger_doors().set_node_priority({"node_no": later, "priority_tag": "later"})["ok"]
        _, _, second = stage.ladder(structure, prefix="둘째")
        followed = stage.number_of("이어받을 것", REFLECTION, second)
        opened = stage.draft("이어받는 설계", STRUCTURE, concept, body="이어받는 설계의 본문")
        taken = stage.write.modify_and_commit_draft({
            "draft_no": opened["result"]["draft_no"], "summary_text": "이어받는 설계", "body_text": "이어받는 설계의 본문",
            "stage_name": STRUCTURE, "parent_no": concept, "cited_nos": [followed],
            "followed_up_reflection_nos": [followed],
        })
        assert taken["ok"], taken
    finally:
        stage.close()
    return {"concept": concept, "behaviour": behaviour, "implementation": implementation, "integration": integration,
            "done": done, "later": later, "followed": followed}


def _as_names(database: Path) -> None:
    with closing(sqlite3.connect(database)) as connection:
        for one in PRODUCT_DEFINITION.stages:
            connection.execute("UPDATE item_revision SET stage_id = ? WHERE stage_id = ?", (one.name, one.stage_id))
        connection.execute("ALTER TABLE item_revision RENAME COLUMN stage_id TO stage_tag")
        connection.execute(f"DROP TABLE {STAGE_DEFINITION_TABLE}")
        connection.commit()


@pytest.fixture
def site(tmp_path: Path) -> Path:
    found = tmp_path / "project" / ".ln_context"
    found.mkdir(parents=True)
    _planted(found / "store.sqlite3")
    _as_names(found / "store.sqlite3")
    return found


def _records(site: Path) -> Tuple[List[Any], List[Any], List[str]]:
    with closing(sqlite3.connect(site / "store.sqlite3")) as connection:
        columns = [row[1] for row in connection.execute("PRAGMA table_info(item_revision)")]
        rows = connection.execute("SELECT * FROM item_revision ORDER BY birth").fetchall()
        tables = sorted(str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'"))
    return columns, rows, tables


def _files(site: Path) -> List[str]:
    return sorted(one.name for one in site.iterdir() if not one.name.startswith("store.sqlite3"))


def _planned(monkeypatch: pytest.MonkeyPatch, change: Callable[[NameMigration], NameMigration]) -> None:
    def plan(*given: Any, **named: Any) -> NameMigration:
        return change(plan_for_names(*given, **named))

    monkeypatch.setattr(store_stage_migration, "plan_for_names", plan)


def _two_words_swapped(plan: NameMigration) -> NameMigration:
    """글자 둘이 서로의 식별자를 받는 계획 — node 의 stage 가 바뀐다."""
    swapped = {**plan.id_by_word, "structure": ids.BEHAVIOUR_ID, "behaviour": ids.STRUCTURE_ID}
    return replace(plan, id_by_word=swapped)


def _without_the_division(plan: NameMigration) -> NameMigration:
    """구분의 성격을 잃은 정의 — 이름은 그대로이고, 작업 축이 없어 이어받은 reflection 이 다시 열린다."""
    stages = tuple(replace(one, kind=None) if one.stage_id == ids.GENERATION_ID else one for one in plan.definition.stages)
    return replace(plan, definition=replace(plan.definition, stages=stages))


# ------------------------------------------------------------ 같을 때


def test_a_store_that_comes_out_the_same_is_moved_and_the_working_copy_is_gone(site: Path) -> None:
    files = _files(site)
    result = migrate_site(site, clock=lambda: 0.0)
    assert result.moved and result.copy is not None
    assert _files(site) == sorted([*files, result.copy.name])
    ctx = attach_body_context(str(site / "store.sqlite3"))
    assert ctx.process_definition().name_of(ids.CONCEPT_ID) == "concept"
    ctx.close()


def test_a_state_table_folded_by_an_older_rule_is_not_what_is_compared(tmp_path: Path) -> None:
    """옛 코드의 규칙은 미룬 reflection 을 부모의 닫힘에서 빼지 않았다 — 그 표와 달라도 이행이 바꾼 것이 아니다."""
    found = tmp_path / ".ln_context"
    found.mkdir()
    nos = _planted(found / "store.sqlite3")
    with closing(sqlite3.connect(found / "store.sqlite3")) as connection:
        closed = [nos["integration"], nos["implementation"], nos["behaviour"]]
        marks = ", ".join("?" for _ in closed)
        assert connection.execute(
            f"SELECT DISTINCT state FROM tree_state WHERE item_no IN ({marks})", closed).fetchall() == [("resolved",)]
        connection.execute(
            f"UPDATE tree_state SET state = 'open', close_no = NULL, close_basis = NULL WHERE item_no IN ({marks})", closed)
        connection.execute("UPDATE tree_state_watermark SET fold_rule_version = 2")
        connection.commit()
    _as_names(found / "store.sqlite3")
    assert migrate_site(found).moved


# ------------------------------------------------------------ 다를 때


@pytest.mark.parametrize("change, said", [
    (_two_words_swapped, "the stage name would change on"), (_without_the_division, "the state would change on"),
])
def test_a_store_that_would_come_out_otherwise_is_left_as_it_is(
    site: Path, monkeypatch: pytest.MonkeyPatch, change: Callable[[NameMigration], NameMigration], said: str,
) -> None:
    before, files = _records(site), _files(site)
    _planned(monkeypatch, change)
    with pytest.raises(MigrationChangedRecords, match=said) as refused:
        migrate_site(site)
    difference = refused.value.difference
    assert bool(difference.renamed_nos) is (change is _two_words_swapped)
    assert str((difference.renamed_nos or difference.otherwise_folded_nos)[0]) in str(refused.value)
    assert _records(site) == before and _files(site) == files

    monkeypatch.undo()
    assert migrate_site(site).moved  # 남은 것이 없어 다음 이행이 선다


def test_the_nodes_shown_are_ten_at_most(site: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stage_words = sorted({row for row in ("concept", "structure", "behaviour", "implementation", "integration", "reflection")})
    _planned(monkeypatch, lambda plan: replace(plan, id_by_word={
        **plan.id_by_word, **{word: ids.GENERATION_ID for word in stage_words}}))
    with pytest.raises(MigrationChangedRecords) as refused:
        migrate_site(site)
    assert len(refused.value.difference.renamed_nos) > 10
    listed = str(refused.value).split("(")[1].split(")")[0]
    assert listed.count(",") == 10 and listed.endswith("…")


def test_what_goes_wrong_on_the_working_copy_leaves_nothing_behind(site: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before, files = _records(site), _files(site)

    def broken(connection: sqlite3.Connection) -> None:
        raise sqlite3.OperationalError("the form of this store cannot be raised")

    monkeypatch.setattr(store_stage_migration, "install_schema", broken)
    with pytest.raises(sqlite3.OperationalError, match="cannot be raised"):
        migrate_site(site)
    assert _records(site) == before and _files(site) == files


def test_nothing_to_move_takes_no_working_copy(site: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    migrate_site(site)
    taken: List[str] = []
    monkeypatch.setattr(store_stage_migration.tempfile, "mkdtemp", lambda **given: taken.append(str(given)) or "")
    assert migrate_site(site).moved is False and taken == []


def test_the_working_copy_stands_in_its_own_directory_beside_the_store(site: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: List[Path] = []
    real = store_stage_migration.difference_after

    def watched(connection: sqlite3.Connection, *given: Any) -> Any:
        [one] = [found for found in site.iterdir() if found.name.startswith(REHEARSAL_PREFIX)]
        seen.append(one)
        assert "stage_tag" in _records(site)[0]  # 실 저장소는 아직 그대로다
        return real(connection, *given)

    monkeypatch.setattr(store_stage_migration, "difference_after", watched)
    assert migrate_site(site).moved
    assert len(seen) == 1 and not seen[0].exists()


@pytest.mark.environment("posix", reason="checks POSIX owner-only file mode bits")
def test_the_working_copy_is_readable_by_the_owner_only(site: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    modes: List[Tuple[int, int]] = []
    real = store_stage_migration.difference_after

    def watched(connection: sqlite3.Connection, *given: Any) -> Any:
        [one] = [found for found in site.iterdir() if found.name.startswith(REHEARSAL_PREFIX)]
        modes.append((one.stat().st_mode & 0o777, (one / "store.sqlite3").stat().st_mode & 0o777))
        return real(connection, *given)

    monkeypatch.setattr(store_stage_migration, "difference_after", watched)
    assert migrate_site(site).moved
    assert modes == [(0o700, 0o600)]


def test_a_working_copy_left_by_a_migration_that_died_is_removed_first(
    site: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """도중에 죽은 이행이 남긴 디렉터리는 다음 이행이 사본을 뜨기 전에 걷고, 이름마다 warning을 남긴다."""
    left = site / (REHEARSAL_PREFIX + "died")
    left.mkdir(mode=0o700)
    (left / "store.sqlite3").write_bytes(b"left behind")
    (left / "store.sqlite3-wal").write_bytes(b"")
    with caplog.at_level("WARNING", logger=store_stage_migration.__name__):
        result = migrate_site(site, clock=lambda: 0.0)
    assert result.moved
    assert not left.exists()
    assert not [one for one in site.iterdir() if one.name.startswith(REHEARSAL_PREFIX)]
    swept = [one for one in caplog.records if "why=abandoned_rehearsal" in one.getMessage()]
    assert len(swept) == 1 and str(left) in swept[0].getMessage()


def test_nothing_to_move_leaves_a_left_working_copy_where_it_is(site: Path) -> None:
    """옮길 것이 없으면 사본을 뜨지 않으므로 남은 디렉터리도 걷지 않는다."""
    assert migrate_site(site).moved
    left = site / (REHEARSAL_PREFIX + "died")
    left.mkdir(mode=0o700)
    assert migrate_site(site).moved is False
    assert left.is_dir()


# ------------------------------------------------------------ 알리는 쪽


def test_the_installer_says_it_was_not_moved_and_the_next_store_is(
    site: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = tmp_path / "other" / ".ln_context"
    other.mkdir(parents=True)
    _planted(other / "store.sqlite3")
    _as_names(other / "store.sqlite3")
    turn: List[int] = []

    def change(plan: NameMigration) -> NameMigration:
        turn.append(1)
        return _two_words_swapped(plan) if len(turn) == 1 else plan

    _planned(monkeypatch, change)
    first, second = stage_definition_outcomes([site, other])
    assert first.state == STATE_FAILED and second.state == STATE_WROTE
    assert "moving them would change its records; nothing was changed" in first.why
    assert "the stage name would change on" in first.cause and "domain.json" not in first.action and "report it" in first.action
    assert not (site / ANSWER_FILE_NAME).exists()
    monkeypatch.undo()
    assert stage_definition_outcome(site).state == STATE_WROTE
