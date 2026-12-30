"""The installer's stage explanation — a run that sets a store's definition asks, once, that its stages be explained
to the person.

The note stands on the stage definition line of a run that started a store from a template or moved a store's
definition; a run that changes no definition carries none, and a refused template carries none.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

from test_stage_definition_step import _old_project, _product_words

from lncontext.body.definition_templates import template_of
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontextservice.installer.project_wiring import install_project
from lncontextservice.installer.stage_definition_step import stage_definition_outcome, stage_definition_outcomes
from lncontextservice.surface.stage_guides import first_sentence, stage_summaries
from lninstaller import cli
from lninstallbase.install_outcome import STATE_SAME, STATE_WROTE
from lninstallbase.installer_names import PROJECT_VERB, TEMPLATE_ARGUMENT
from lninstallbase.locations import InstallerLocations
from lninstallbase.output_sections import MANUAL_TITLE, RESULTS_TITLE

HEAD = "explain this store's stages to the person and ask whether they fit the project:"
LOCATIONS = InstallerLocations(interpreter="/usr/bin/python3", source_root="/nowhere/src")


def test_a_moved_store_carries_the_note_once_and_a_run_that_moves_nothing_carries_none(tmp_path: Path) -> None:
    site = _old_project(tmp_path / "plain", _product_words())

    moved = stage_definition_outcome(site)

    assert moved.state == STATE_WROTE
    note = moved.manual_lines
    assert note[0] == f"Before the first project work in {site.parent}, {HEAD}"
    assert "  generation (division) — A `generation` is a module at a major version." in note
    assert any(line.startswith("  concept (decision) — ") for line in note)
    assert not any(line.startswith("  project (") or line.startswith("  potential_problem (") for line in note)
    assert note[-2] == f"Full guides: python -m lninstaller stages export --project {site.parent}"
    assert note[-1].startswith("To change them: python -m lninstaller stages preview --project ")
    again = stage_definition_outcome(site)
    assert again.state == STATE_SAME and again.manual_lines == ()


def test_the_global_layer_s_outcomes_carry_the_note_of_each_moved_store(tmp_path: Path) -> None:
    one = _old_project(tmp_path / "one", _product_words())
    two = _old_project(tmp_path / "two", _product_words())
    first = stage_definition_outcomes([one, two])
    assert [outcome.manual_lines[0].split(" in ")[1].split(",")[0] for outcome in first] == [str(one.parent),
                                                                                               str(two.parent)]
    assert all(outcome.manual_lines == () for outcome in stage_definition_outcomes([one, two]))


def test_a_store_started_from_a_template_is_explained_in_its_own_stages(tmp_path: Path) -> None:
    root = tmp_path / "fresh"
    root.mkdir()
    report = install_project(root, LOCATIONS, True, template="research")
    step = {one.what: one for one in report.steps}["stage definition"]
    assert step.acted
    expected = [f"  {one.name} ({one.place}) — {one.first_sentence}"
                for one in stage_summaries(template_of("research").definition)]
    assert [line for line in step.manual_lines if line.startswith("  ")] == expected
    assert any(line.startswith("  question (decision) — ") for line in step.manual_lines)

    refused = {one.what: one for one in install_project(root, LOCATIONS, True, template="project").steps}
    assert refused["stage definition"].failed and refused["stage definition"].manual_lines == ()


def test_the_project_command_prints_the_note_in_its_manual_section(tmp_path: Path) -> None:
    site = tmp_path / "project"
    site.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=str(site), check=True, capture_output=True)
    sink = io.StringIO()

    code = cli.main([PROJECT_VERB, TEMPLATE_ARGUMENT, "project"], sink=sink, cwd=site,
                    run_log_directory=tmp_path / "logs")

    text = sink.getvalue()
    assert code == 0, text
    results, _, after = text.partition(f"\n{RESULTS_TITLE}\n")[2].partition(f"\n{MANUAL_TITLE}\n")
    assert HEAD not in results
    assert HEAD in after, after
    assert "  goal (decision) — " in after
    assert (site / STORE_DIRECTORY_NAME).is_dir()

    again = io.StringIO()
    assert cli.main([PROJECT_VERB], sink=again, cwd=site, run_log_directory=tmp_path / "logs") == 0
    assert HEAD not in again.getvalue()


def test_the_first_sentence_drops_the_bold_head_and_a_list_mark() -> None:
    assert first_sentence("**Designer** — writes it. Then more.\n- next") == "Designer — writes it."
    assert first_sentence("- A list head. More.") == "A list head."


def test_a_place_with_no_store_yet_is_explained_and_an_external_store_is_not(tmp_path: Path) -> None:
    """a place with no store file and no external marker carries the request for the product
    definition's stages and how to begin with other ones, on every run until the store exists; a store
    another server owns (connection.json) carries none."""
    from lncontext.body.product_stages import PRODUCT_DEFINITION
    from lncontext.store.external_store_marker import CONNECTION_FILE_NAME

    site = tmp_path / "project" / STORE_DIRECTORY_NAME
    site.mkdir(parents=True)
    first = stage_definition_outcome(site)
    lines = first.manual_lines
    assert lines[0].startswith(f"Before the first project work in {site.parent}, explain this store's stages")
    names = [one.name for one in stage_summaries(PRODUCT_DEFINITION)]
    assert [line.split(" (", 1)[0].strip() for line in lines[1:1 + len(names)]] == names
    assert lines[-2].startswith(f"To begin with other stages: python -m lninstaller {PROJECT_VERB} {TEMPLATE_ARGUMENT}")
    assert stage_definition_outcome(site).manual_lines == lines

    external = tmp_path / "external" / STORE_DIRECTORY_NAME
    external.mkdir(parents=True)
    (external / CONNECTION_FILE_NAME).write_text("{}", encoding="utf-8")
    assert stage_definition_outcome(external).manual_lines == ()
