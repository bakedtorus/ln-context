"""Old index generations — the index form step's manual note and the prune-index verb.


The defence cases make what the verb must survive inside the test — a current generation that is not built, not
current or not full, and a removal that fails — and assert the line and that nothing it must keep was removed.
"""

from __future__ import annotations

import io
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, List

import pytest

from lncontext.search.index_form import CURRENT_FORM, LEGACY_FORM
from lncontext.store.store_qualification import CACHE_FILE_NAME, STORE_FILE_NAME
from lncontextservice.installer import index_form_step, index_prune
from lncontextservice.installer.index_form_step import INDEX_FORM_SEAM, INDEX_FORM_STEP, HeldStore, IndexFormSeams
from lncontextservice.installer.index_prune import (
    NOT_BUILT,
    PRUNE_COMMAND,
    CurrentGeneration,
    old_generation_directories,
    old_generation_note,
    prune_outcome,
    prune_outcomes,
)
from lninstallbase.install_outcome import STATE_FAILED, STATE_SAME, STATE_SKIPPED, STATE_WROTE
from lninstallbase.installer_log import no_run_log
from lninstallbase.installer_names import DELEGATED_VERBS, PRUNE_INDEX_VERB
from lninstallbase.installer_run import GlobalRun, parse_arguments, run_global_steps
from lninstallbase.locations import InstallerLocations
from lninstallbase.output_sections import MANUAL_TITLE, RESULTS_TITLE
from lninstallbase.progress import ProgressStream
from lnsealedrecord.index_layout import INDEX_DIRECTORY_NAME, IndexLayout

GENERATION = "model-a|format-b"


def _store(root: Path, name: str, *, current: bool = True, old: tuple[str, ...] = ()) -> Path:
    directory = root / name / ".ln_context"
    directory.mkdir(parents=True)
    (directory / STORE_FILE_NAME).write_bytes(b"")
    if current:
        layout = IndexLayout.beside(str(directory / CACHE_FILE_NAME), GENERATION)
        layout.directory().mkdir(parents=True)
        (layout.directory() / "matrix-0.f32").write_bytes(b"\0" * 64)
    for one in old:
        place = directory / INDEX_DIRECTORY_NAME / one
        place.mkdir(parents=True)
        (place / "matrix-0.f32").write_bytes(b"\0" * 2048)
    return directory


def _full(directory: Path) -> CurrentGeneration:
    return CurrentGeneration(CURRENT_FORM, 40, 40)


def _names(directory: Path) -> List[str]:
    return sorted(one.name for one in (directory / INDEX_DIRECTORY_NAME).iterdir())


# ------------------------------------------------------------ the note


def test_old_directories_are_those_not_named_by_the_current_generation(tmp_path: Path) -> None:
    store = _store(tmp_path, "one", old=("aaaa-locked-v2", "bbbb-flat-v1"))
    (store / INDEX_DIRECTORY_NAME / "stray.txt").write_text("a file, not a generation", encoding="utf-8")
    assert [one.name for one in old_generation_directories(store, GENERATION)] == ["aaaa-locked-v2", "bbbb-flat-v1"]
    assert old_generation_directories(_store(tmp_path, "two"), GENERATION) == []


def test_the_note_names_the_stores_with_old_generations_and_the_command(tmp_path: Path) -> None:
    held = _store(tmp_path, "held", old=("aaaa-locked-v2",))
    clean = _store(tmp_path, "clean")
    note = old_generation_note([held, clean], GENERATION)
    assert note[0].startswith("Old index generations remain in 1 store(s) (2.0 KiB).")
    assert "retrieve_nodes answers without a lexical_fallback or indexing notice" in note[0]
    assert PRUNE_COMMAND in note[0]
    assert note[1:] == (f"  {held}",)
    assert old_generation_note([clean], GENERATION) == ()


def _global_run(tmp_path: Path, stores: List[HeldStore]) -> tuple[GlobalRun, io.StringIO]:
    out = io.StringIO()
    run = GlobalRun(
        stream=ProgressStream(out, no_run_log()), locations=InstallerLocations.from_runtime(), home=tmp_path,
        scripts=tmp_path, environ={},
        arguments=parse_arguments([], accepted=frozenset(), project_layer=False, usage=lambda: ""),
        stamp="20261202-000000", platform="darwin", under_test=True, registry_directory=None,
        seams={INDEX_FORM_SEAM: IndexFormSeams(lambda run: stores, _no_open)})
    return run, out


@contextmanager
def _no_open(store: HeldStore) -> Iterator[Any]:
    raise AssertionError("a store without a store file is never opened")
    yield


def _sections(text: str) -> tuple[str, str]:
    head, _, rest = text.partition(f"\n{RESULTS_TITLE}\n")
    results, _, after = rest.partition(f"\n{MANUAL_TITLE}\n")
    return results, after


def test_the_step_puts_the_note_in_the_manual_section_and_keeps_its_lines_and_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(index_form_step, "embedder_generation", lambda: GENERATION)
    held = _store(tmp_path, "held", old=("aaaa-locked-v2",))
    (held / STORE_FILE_NAME).unlink()  # a skipped line: the step opens nothing, the note still reads index/
    clean = tmp_path / "clean" / ".ln_context"
    clean.mkdir(parents=True)
    stores = [HeldStore(held, "http://127.0.0.1:1", "registry held"),
              HeldStore(clean, "http://127.0.0.1:1", "registry clean")]
    run, out = _global_run(tmp_path, stores)

    assert run_global_steps(run, (INDEX_FORM_STEP,), ("the plan's manual line",)) == 0

    results, manual = _sections(out.getvalue())
    assert f"[skipped] index form {held}" in results and f"[skipped] index form {clean}" in results
    assert "Old index generations" not in results
    assert manual.index("the plan's manual line") < manual.index("Old index generations remain in 1 store(s)")
    assert f"  {held}\n" in manual and f"  {clean}\n" not in manual


def test_without_old_generations_the_step_adds_no_manual_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(index_form_step, "embedder_generation", lambda: GENERATION)
    clean = tmp_path / "clean" / ".ln_context"
    clean.mkdir(parents=True)
    run, out = _global_run(tmp_path, [HeldStore(clean, "http://127.0.0.1:1", "registry clean")])
    assert run_global_steps(run, (INDEX_FORM_STEP,), ()) == 0
    assert "Old index generations" not in out.getvalue()


# ------------------------------------------------------------ prune-index


def test_the_verb_is_a_delegated_installer_verb() -> None:
    assert PRUNE_INDEX_VERB == "prune-index" and PRUNE_INDEX_VERB in DELEGATED_VERBS
    from lninstaller.cli import PLAN  # every edition's installer has one

    assert PRUNE_INDEX_VERB in PLAN.delegates


def test_a_full_current_generation_lets_only_the_old_ones_go(tmp_path: Path) -> None:
    store = _store(tmp_path, "one", old=("aaaa-locked-v2", "bbbb-flat-v1"))
    current = IndexLayout.beside(str(store / CACHE_FILE_NAME), GENERATION).directory()
    (store / INDEX_DIRECTORY_NAME / "stray.txt").write_text("kept", encoding="utf-8")
    (store / "beside.txt").write_text("kept", encoding="utf-8")

    outcome = prune_outcome(store, GENERATION, _full)

    assert outcome.state == STATE_WROTE
    assert outcome.why == "removed aaaa-locked-v2, bbbb-flat-v1 (4.0 KiB)"
    assert _names(store) == sorted([current.name, "stray.txt"])
    assert (current / "matrix-0.f32").is_file() and (store / "beside.txt").is_file()
    assert prune_outcome(store, GENERATION, _full).state == STATE_SAME


@pytest.mark.parametrize(
    ("current", "reason"),
    [
        (CurrentGeneration(CURRENT_FORM, 39, 40), "covers through node 39 of 40"),
        (CurrentGeneration(LEGACY_FORM, 40, 40), f"is form {LEGACY_FORM}, not {CURRENT_FORM}"),
    ],
)
def test_a_current_generation_that_is_not_full_or_not_current_keeps_everything(
    tmp_path: Path, current: CurrentGeneration, reason: str,
) -> None:
    store = _store(tmp_path, "one", old=("aaaa-locked-v2",))
    before = _names(store)
    outcome = prune_outcome(store, GENERATION, lambda directory: current)
    assert outcome.state == STATE_SKIPPED and reason in outcome.why
    assert _names(store) == before


def test_a_store_without_the_current_generation_is_skipped_and_its_index_is_not_read(tmp_path: Path) -> None:
    store = _store(tmp_path, "one", current=False, old=("aaaa-locked-v2",))

    def never(directory: Path) -> CurrentGeneration:
        raise AssertionError("the current generation is not there to read")

    outcome = prune_outcome(store, GENERATION, never)
    assert outcome.state == STATE_SKIPPED and outcome.why == NOT_BUILT
    assert _names(store) == ["aaaa-locked-v2"]


@pytest.mark.environment("posix", "not_root",
                         reason="removal refused by a read-only parent needs POSIX permissions and a non-root user")
def test_a_removal_that_fails_is_failed_with_what_went_and_what_stayed(tmp_path: Path) -> None:
    store = _store(tmp_path, "one", old=("aaaa-locked-v2", "bbbb-flat-v1"))
    stuck = store / INDEX_DIRECTORY_NAME / "bbbb-flat-v1"
    inner = stuck / "inner"
    inner.mkdir()
    (inner / "piece").write_bytes(b"x")
    inner.chmod(0o500)  # rmtree cannot remove "piece" under a read-only directory
    try:
        outcome = prune_outcome(store, GENERATION, _full)
    finally:
        inner.chmod(0o700)
    assert outcome.state == STATE_FAILED
    assert "removed aaaa-locked-v2" in outcome.why and "bbbb-flat-v1 could not be removed" in outcome.why
    assert outcome.cause and PRUNE_COMMAND in outcome.action
    assert not (store / INDEX_DIRECTORY_NAME / "aaaa-locked-v2").exists() and stuck.exists()


def test_a_failing_store_does_not_stop_the_next(tmp_path: Path) -> None:
    broken = _store(tmp_path, "broken", old=("aaaa-locked-v2",))
    good = _store(tmp_path, "good", old=("aaaa-locked-v2",))

    def inspect(directory: Path) -> CurrentGeneration:
        if directory == broken:
            raise OSError("the ledger cannot be opened")
        return _full(directory)

    outcomes = prune_outcomes([broken, good], GENERATION, inspect)

    assert [one.state for one in outcomes] == [STATE_FAILED, STATE_WROTE]
    assert "aaaa-locked-v2" in _names(broken)
    assert "aaaa-locked-v2" not in _names(good)


def test_the_verb_takes_no_arguments(tmp_path: Path) -> None:
    out = io.StringIO()
    assert index_prune.main(["--all"], out) == 2
    assert PRUNE_COMMAND in out.getvalue()


def test_the_verb_walks_the_stores_the_installer_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(tmp_path, "one", old=("aaaa-locked-v2",))
    monkeypatch.setattr(index_form_step, "product_held_stores",
                        lambda environ, home: [HeldStore(store, "http://127.0.0.1:1", "registry one")])
    monkeypatch.setattr(index_prune, "embedder_generation", lambda: GENERATION)
    monkeypatch.setattr(index_prune, "_inspect_store", _full)
    out = io.StringIO()
    assert index_prune.main([], out) == 0
    assert f"[wrote] prune index {store} — removed aaaa-locked-v2" in out.getvalue()
