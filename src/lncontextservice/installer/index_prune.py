"""index_prune — old index generations: the installer's note after the index form step, and the verb that removes them.


An index directory is named by the digest of the embedder generation it holds
(:func:`~lnsealedrecord.index_layout.generation_digest`), so a changed embedder opens a new directory beside the old
ones under the store's ``index/`` and nothing removes the old. Two things read the same list of those directories
(:func:`old_generation_directories` — the one place that says which directory is old):

* :func:`old_generation_note` — the index form step's manual lines: when any store still holds old generations, the
  run's manual section says how many stores and how much, that retrieve_nodes should first be tried in a session of
  one of those projects, and the command that removes them; then one line per store. Nothing is removed by an
  installer run.
* :func:`main` — the delegated verb ``prune-index`` (:data:`~lninstallbase.installer_names.PRUNE_INDEX_VERB`): over the
  same stores as the index form step, it removes the old directories of a store only when that store's current
  generation directory stands, its form is current and it covers every searchable current node. One line per store:
  ``[wrote]`` with the names and size removed, ``[same]`` when there is nothing to remove, ``[skipped]`` with the
  reason when the current generation is not there or not full, ``[failed]`` with the cause when the store cannot be
  read or a removal fails (what was removed and what was not are both said).

The current generation's directory, files under ``index/`` that are not directories, and files outside ``index/``
are never touched.

Module boundary: :func:`prune_outcome` takes one store and an *inspect* seam that reads the current
generation of that store; :func:`main` builds the real seam. The index form step imports
:func:`old_generation_note`; this module reads the step's store list only inside :func:`main`, so neither imports the
other at load.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Sequence, TextIO, Tuple

from lncontext.body.corpus_assembly import embedder_generation
from lncontext.search.index_form import CURRENT_FORM, IndexFormUnreadable, read_index_form
from lncontext.store.store_qualification import CACHE_FILE_NAME, STORE_FILE_NAME
from lninstallbase.install_outcome import InstallOutcome
from lninstallbase.installer_names import INSTALLER_MODULE, PRUNE_INDEX_VERB
from lnsealedrecord.index_layout import INDEX_DIRECTORY_NAME, IndexLayout, generation_digest

logger = logging.getLogger(__name__)

WHERE = "prune index"
PRUNE_COMMAND = f"python -m {INSTALLER_MODULE} {PRUNE_INDEX_VERB}"
NOT_BUILT = "the current index generation is not built here yet"


def old_generation_directories(store_directory: Path, generation: str) -> List[Path]:
    """The directories under *store_directory*'s ``index/`` that are not *generation*'s, in name order.

    A directory that cannot be listed counts as none and leaves one warning line.
    """
    root = Path(store_directory) / INDEX_DIRECTORY_NAME
    if not root.is_dir():
        return []
    current = generation_digest(generation)
    try:
        return sorted(one for one in root.iterdir() if one.is_dir() and not one.name.startswith(current))
    except OSError as unreadable:
        logger.warning("index generations of %s could not be listed — %s why=index_root_unreadable", root,
                       unreadable)
        return []


def directory_size(directory: Path) -> int:
    """The bytes of the files under *directory*; a file that cannot be read counts as 0."""
    total = 0
    for one in Path(directory).rglob("*"):
        try:
            if one.is_file():
                total += one.stat().st_size
        except OSError:
            continue
    return total


def size_words(size: int) -> str:
    """*size* bytes as a person reads it — ``12.3 MiB``."""
    value = float(size)
    for unit in ("B", "KiB", "MiB"):
        if value < 1024 or unit == "MiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GiB"


def old_generation_note(store_directories: Sequence[Path], generation: str) -> Tuple[str, ...]:
    """The manual lines of the index form step — empty when no store holds an old generation."""
    held: List[Tuple[Path, int]] = []
    for store in store_directories:
        old = old_generation_directories(store, generation)
        if old:
            held.append((Path(store), sum(directory_size(one) for one in old)))
    if not held:
        return ()
    total = size_words(sum(size for _, size in held))
    logger.info("index form — old index generations remain in %d stores (%s)", len(held), total)
    return (
        f"Old index generations remain in {len(held)} store(s) ({total}). In a session of one of these projects, "
        "check that retrieve_nodes answers without a lexical_fallback or indexing notice; if it does, run "
        f"{PRUNE_COMMAND} to remove them.",
        *(f"  {store}" for store, _ in held),
    )


@dataclass(frozen=True)
class CurrentGeneration:
    """What :func:`prune_outcome` reads of one store's current generation."""

    form: int
    covered_through: int
    max_searchable: int


# One store directory -> its current generation; called only when the current directory stands.
Inspect = Callable[[Path], CurrentGeneration]


def prune_outcome(store_directory: Path, generation: str, inspect: Inspect) -> InstallOutcome:
    """Remove *store_directory*'s old generations when its current one is full (module doc)."""
    where = f"{WHERE} {store_directory}"
    if not (store_directory / STORE_FILE_NAME).is_file():
        return InstallOutcome.skipped(where, "no store file here")
    current_directory = IndexLayout.beside(str(store_directory / CACHE_FILE_NAME), generation).directory()
    if not current_directory.is_dir():
        return InstallOutcome.skipped(where, NOT_BUILT)
    try:
        current = inspect(store_directory)
    except (IndexFormUnreadable, OSError) as unreadable:
        logger.error("prune index — %s could not be read: %s", store_directory, unreadable)
        return InstallOutcome.failure(where, "the current index generation could not be read; nothing was removed",
                                      cause=str(unreadable),
                                      action=f"run the global installer, then {PRUNE_COMMAND} again")
    if current.form != CURRENT_FORM:
        return InstallOutcome.skipped(where, f"the current index generation is form {current.form}, not "
                                             f"{CURRENT_FORM} — the global installer moves it")
    if current.covered_through < current.max_searchable:
        return InstallOutcome.skipped(where, f"the current index generation covers through node "
                                             f"{current.covered_through} of {current.max_searchable} — it is "
                                             "still filling")
    old = old_generation_directories(store_directory, generation)
    if not old:
        return InstallOutcome.unchanged(where, "no old index generation")
    removed: List[Tuple[str, int]] = []
    for one in old:
        size = directory_size(one)
        try:
            shutil.rmtree(one)
        except OSError as stuck:
            kept = [other.name for other in old if other.name not in {name for name, _ in removed}]
            logger.error("prune index — %s could not be removed: %s", one, stuck)
            removed_words = ", ".join(name for name, _ in removed) or "nothing"
            return InstallOutcome.failure(
                where, f"removed {removed_words}; {', '.join(kept)} could not be removed", cause=str(stuck),
                action=f"free what holds {one} (a process or its permissions), then run {PRUNE_COMMAND} again")
        removed.append((one.name, size))
        logger.info("prune index — removed %s (%s)", one, size_words(size))
    names = ", ".join(name for name, _ in removed)
    return InstallOutcome.wrote(where, f"removed {names} ({size_words(sum(size for _, size in removed))})")


def _inspect_store(store_directory: Path) -> CurrentGeneration:
    """The real seam: the current generation's form and coverage, and the store's largest searchable number."""
    from lncontext.body.body_assembly import attach_body_context
    from lncontext.body.searchable_corpus import SearchableCorpus
    from lncontextservice.surface.server_environment import settings_from_environment
    from lnsealedrecord.disk_region_index import DiskRegionIndex

    layout = IndexLayout.beside(str(store_directory / CACHE_FILE_NAME), embedder_generation())
    form = read_index_form(layout.directory())
    index = DiskRegionIndex(layout, settings_from_environment().routing())
    try:
        covered_through = index.max_covered_item()
    finally:
        index.close()
    context = attach_body_context(str(store_directory / STORE_FILE_NAME))
    try:
        numbers = SearchableCorpus(context).rows().keys()
        max_searchable = max(numbers, default=0)
    finally:
        context.close()
    return CurrentGeneration(form, covered_through, max_searchable)


def prune_outcomes(stores: Sequence[Path], generation: str, inspect: Inspect) -> Tuple[InstallOutcome, ...]:
    """One outcome per store."""
    outcomes: List[InstallOutcome] = []
    for directory in stores:
        try:
            outcomes.append(prune_outcome(directory, generation, inspect))
        except Exception as raised:  # noqa: BLE001 — one store's failure is its own [failed] line; the next runs.
            logger.error("prune index — %s failed", directory, exc_info=True)
            outcomes.append(InstallOutcome.failure(f"{WHERE} {directory}", "the store could not be pruned",
                                                   cause=f"{type(raised).__name__}: {raised}",
                                                   action="read the traceback in the installer log"))
    return tuple(outcomes)


def main(argv: Sequence[str], sink: TextIO) -> int:
    """``python -m lninstaller prune-index`` — no arguments; exit 1 when a store failed (module doc)."""
    if argv:
        sink.write(f"usage: {PRUNE_COMMAND}\n  takes no arguments; it reads the stores the global installer reads\n")
        return 2
    from lncontextservice.installer.index_form_step import product_held_stores
    from lninstallbase.installer_environment import process_environment

    stores = product_held_stores(process_environment(), Path.home())
    outcomes = prune_outcomes([one.directory for one in stores], embedder_generation(),
                              _inspect_store)
    for outcome in outcomes:
        for line in outcome.lines():
            sink.write(line + "\n")
    if not outcomes:
        sink.write("no store is held on this machine\n")
    return 1 if any(outcome.failed for outcome in outcomes) else 0


__all__ = ["CurrentGeneration", "NOT_BUILT", "PRUNE_COMMAND", "main", "old_generation_directories",
           "old_generation_note", "prune_outcome", "prune_outcomes"]
