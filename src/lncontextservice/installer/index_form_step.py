"""index_form_step — the global layer's step «index form»: every store this machine holds gets its node index moved to
form 2.

The stores are the store directories of the project registry's lines, each once.

For each store, :func:`~lncontext.body.index_form_migration.migrate_index_form` does the work with an embedder at the
``embed_host`` of the search settings area (``search_settings.json`` in the profile home), with the API key and the CA
bundle that area names for it, and the store's
own domain definition
(:func:`~lncontextservice.installer.store_schema.store_definition`). The work goes in batches of
:data:`~lncontext.body.index_form_migration.MIGRATION_BATCH_NODES` nodes (:func:`migrate_in_batches`): the step calls
again with the cursor the last batch answered until the form is 2, and says each batch as a progress line. A time
limit covers one batch, never a whole store. A batch that answers a cursor which does not grow is
[failed] — the calls end after one pass over the node numbers. One line per store: ``[same]``
when it is form 2 already, ``[wrote]`` with the counts when it moved, ``[skipped]`` when the place has no store file
or holds a store this edition does not open, and ``[failed]`` with a cause and an action when the embedding server or the store fails — then the form stays 1 and
the next installer run starts that store again from the nodes that still differ (the ones already put in match their
fingerprints and are not embedded again).

After the stores, the step reads which of them still hold old index generations
(:func:`~lncontextservice.installer.index_prune.old_generation_note`) and, when any does, its last line carries one
bundle for the run's manual section: try retrieve_nodes first, then run ``prune-index``. The step
removes nothing.

Module boundary: :func:`index_form_outcomes` takes the stores and an *open_store* seam that answers the
directory, the indexer factory and the rows of one store; the global step builds the real seam. This module writes
nothing but through the migration.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path
from contextlib import contextmanager
from typing import Callable, ContextManager, Iterator, List, Mapping, Optional, Sequence, Tuple

from lncontext.body.body_assembly import attach_body_context
from lncontext.body.corpus_assembly import MEASURED_MODEL, build_ollama_embedder, embedder_generation
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.index_form_migration import (
    MIGRATION_BATCH_NODES,
    IndexFormMigration,
    SearchableRows,
    migrate_index_form,
)
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.search.endpoint_connection import Endpoint, EndpointConnection
from lncontext.search.region_embedder import EmbeddingAuthError, EmbeddingError
from lncontextservice.body_limit_policy import read_body_max_chars
from lncontextservice.installer.index_prune import old_generation_note
from lncontext.store.store_ownership import StoreAlreadyOwnedError, store_ownership
from lncontext.store.store_qualification import CACHE_FILE_NAME, STORE_FILE_NAME, external_store_refusal
from lncontextservice.access.project_registry import ProjectRegistry
from lncontextservice.surface.surface_settings import SurfaceSettings
from lninstallbase import progress
from lninstallbase.install_outcome import InstallOutcome
from lninstallbase.installer_run import (
    GLOBAL_LAYER,
    GlobalRun,
    GlobalStep,
    SeamDeclaration,
    contained,
    raised_outcome,
    reported,
)
from lninstallbase.step_failure import step_failure_why
from lnsealedrecord.index_layout import IndexLayout

logger = logging.getLogger(__name__)

WHERE = "index form"
# The address the global layer writes when the person set none (wiring_intent) — the same text, read from there.
_EMBED_HOST_ACTION = (f"start the embedding server at the embed_host address of search_settings.json (ollama with "
                      f"{MEASURED_MODEL}), then run the global installer again")
_EMBED_AUTH_ACTION = ("set embed_api_key_env or embed_api_key_file (and embed_api_key_header when the server reads the "
                      "key from its own header) in search_settings.json to a key the embedding server takes, then run "
                      "the global installer again")
_STALLED_ACTION = ("run the global installer again; if it stops at the same node, send the run log — the index stays "
                   "form 1 and the nodes already put in are kept")
_OWNED_ACTION = "end the session or server that has this store open, then run the global installer again"

class MigrationStalled(RuntimeError):
    """A batch answered a cursor that does not grow while differing nodes remain."""


@dataclass(frozen=True)
class HeldStore:
    """One store this machine writes to — its ``.ln_context`` directory and the embedding address to use."""

    directory: Path
    embed_host: str
    origin: str
    # Where *embed_host* was taken from — a [failed] embedding line names it; empty when not said.
    embed_host_source: str = ""
    # Asked at every embedding for the address with its API key and CA bundle; the address alone when not given.
    embed_connection_of: Optional[Callable[[], EndpointConnection]] = None

    def embed_endpoint(self) -> Endpoint:
        return self.embed_host if self.embed_connection_of is None else self.embed_connection_of()


@dataclass(frozen=True)
class OpenedForMigration:
    """What the migration needs of one store (:func:`migrate_index_form`'s three arguments)."""

    index_directory: Path
    indexer_of_form: Callable[[int], ItemCorpusIndexer]
    searchable_rows: Callable[[], SearchableRows]


OpenStore = Callable[[HeldStore], ContextManager[OpenedForMigration]]


def held_stores(registry_directory: Optional[Path], embed_host: str, embed_host_source: str = "",
                embed_connection_of: Optional[Callable[[], EndpointConnection]] = None) -> List[HeldStore]:
    """The stores of this machine (module doc), each once, in registry order; *embed_host_source* says where
    *embed_host* came from, and *embed_connection_of* answers it with its API key and CA bundle."""
    stores: dict[Path, HeldStore] = {}
    entries = ProjectRegistry(registry_directory).entries() if registry_directory is not None else ()
    for entry in entries:
        directory = Path(entry.store_directory).resolve()
        stores.setdefault(directory, HeldStore(directory, embed_host, f"registry {entry.name or entry.store_id}",
                                               embed_host_source, embed_connection_of))
    return list(stores.values())


@contextmanager
def open_for_migration(store: HeldStore, settings: SurfaceSettings) -> Iterator[OpenedForMigration]:
    """The real seam: the store's own definition, an ollama embedder beside its cache, indexers of a given form.

    The step writes the store's cache and index, so it owns the store while it does: another process that
    has the store open refuses it at once with :class:`StoreAlreadyOwnedError`, before anything is opened.
    """
    database_path = str(store.directory / STORE_FILE_NAME)
    with store_ownership(database_path):
        with _opened_for_migration(store, settings, database_path) as opened:
            yield opened


@contextmanager
def _opened_for_migration(store: HeldStore, settings: SurfaceSettings,
                          database_path: str) -> Iterator[OpenedForMigration]:
    """What :func:`open_for_migration` opens once the store is held."""
    cache_path = str(store.directory / CACHE_FILE_NAME)
    generation = embedder_generation()
    embedder = build_ollama_embedder(cache_path, store.embed_endpoint)
    # Attach, not build: the store stands already and its form is its own definition's (no DDL from the installer).
    context = attach_body_context(database_path)
    built: dict[int, ItemCorpusIndexer] = {}
    # The store's own body limit decides which nodes are one piece — read beside the store.
    body_max_chars = read_body_max_chars(database_path)

    def indexer_of_form(form: int) -> ItemCorpusIndexer:
        # One indexer per form for all the batches of this store — each batch asks again.
        if form not in built:
            built[form] = ItemCorpusIndexer.beside(embedder, cache_path, generation, settings.routing(),
                                                   form_source=lambda: form, body_max_chars=body_max_chars)
        return built[form]

    def searchable_rows() -> SearchableRows:
        return {no: (row.gist, row.body) for no, row in SearchableCorpus(context).rows().items()}

    try:
        yield OpenedForMigration(IndexLayout.beside(cache_path, generation).directory(), indexer_of_form,
                                 searchable_rows)
    finally:
        for indexer in built.values():
            indexer.close()
        context.close()


# One batch of one store: the cursor it starts after -> what it did.
Batch = Callable[[int], IndexFormMigration]


def migrate_in_batches(where: str, batch: Batch) -> IndexFormMigration:
    """Call *batch* from cursor 0 with the cursor each batch answers until the form is the current one.

    The answer is the last batch's, with ``reindexed`` summed over all of them. A batch that leaves differing nodes but
    answers a cursor that is not past the one it was given raises :class:`MigrationStalled` — the cursor only grows,
    so the calls end after at most one pass over the node numbers.
    """
    after_no, reindexed = 0, 0
    while True:
        result = batch(after_no)
        reindexed += result.reindexed
        if result.finished():
            return replace(result, reindexed=reindexed)
        if result.next_after_no <= after_no:
            logger.error("index form — %s: the batch after node %d answered cursor %d with %d differing nodes left",
                         where, after_no, result.next_after_no, result.remaining)
            raise MigrationStalled(f"the batch after node {after_no} answered cursor {result.next_after_no} with "
                                   f"{result.remaining} differing nodes left; {reindexed} nodes were put in")
        after_no = result.next_after_no
        line = (f"{where}: {reindexed} nodes re-indexed through node {after_no}, {result.remaining} differing nodes "
                "remain")
        logger.info("index form — %s", line)
        progress.advanced(line)


def index_form_outcome(store: HeldStore, open_store: OpenStore) -> InstallOutcome:
    """The outcome of one store (module doc); an embedding failure is [failed] with its cause and action."""
    where = f"{WHERE} {store.directory}"
    if not (store.directory / STORE_FILE_NAME).is_file():
        return InstallOutcome.skipped(where, f"no store file here ({store.origin})")
    external = external_store_refusal(store.directory)
    if external is not None:
        logger.warning("index form — %s why=external_store", external)
        return InstallOutcome.skipped(where, external)
    try:
        with open_store(store) as opened:
            result = migrate_in_batches(where, lambda after_no: migrate_index_form(
                opened.index_directory, opened.indexer_of_form, opened.searchable_rows, MIGRATION_BATCH_NODES,
                after_no))
    except EmbeddingAuthError as refused:
        logger.error("index form — %s failed: %s why=embedder_auth_failed", store.directory, refused)
        return InstallOutcome.failure(where, "the embedding server refused the credentials; the index stays form 1",
                                      cause=str(refused), action=_EMBED_AUTH_ACTION)
    except EmbeddingError as unreachable:
        logger.error("index form — %s failed: %s (address %s from %s)", store.directory, unreachable,
                     store.embed_host, store.embed_host_source or "unsaid")
        said_from = f" (address from {store.embed_host_source})" if store.embed_host_source else ""
        return InstallOutcome.failure(where, "the embedding server did not answer; the index stays form 1",
                                      cause=f"{unreachable}{said_from}", action=_EMBED_HOST_ACTION)
    except MigrationStalled as stalled:
        return InstallOutcome.failure(where, "the migration did not advance; the index stays form 1",
                                      cause=str(stalled), action=_STALLED_ACTION)
    except StoreAlreadyOwnedError as owned:
        logger.error("index form — %s was not moved: %s why=store_owned", store.directory, owned)
        return InstallOutcome.failure(where, "another process has this store open; the index stays form 1",
                                      cause=str(owned), action=_OWNED_ACTION)
    return _outcome(where, result)


def index_form_outcomes(stores: Sequence[HeldStore], open_store: OpenStore) -> Tuple[InstallOutcome, ...]:
    """One outcome per store; any other failure of a store is its own [failed] line and the next store runs
    (:func:`~lninstallbase.installer_run.contained`)."""
    def produce_for(store: HeldStore) -> Callable[[], InstallOutcome]:
        return lambda: index_form_outcome(store, open_store)

    return tuple(contained(f"{WHERE} {store.directory}", produce_for(store)) for store in stores)


def _outcome(where: str, result: IndexFormMigration) -> InstallOutcome:
    if not result.moved():
        return InstallOutcome.unchanged(where, f"form {result.form_after}")
    return InstallOutcome.wrote(
        where,
        f"form {result.form_before} → {result.form_after}: {result.reindexed + result.caught_up} of "
        f"{result.searchable} nodes re-indexed, {result.legacy_kept} legacy nodes kept")


@dataclass(frozen=True)
class IndexFormSeams:
    """The step's outside: the stores this machine holds, and how one is opened for the migration."""

    stores: Callable[[GlobalRun], List[HeldStore]]
    open_store: OpenStore


def product_held_stores(environ: Mapping[str, str], user_home: Path,
                        registry_directory: Optional[Path] = None) -> List[HeldStore]:
    """The stores of this machine as a real run reads them — the index form step and ``prune-index`` share it.

    *registry_directory* defaults to the runtime area's root, which is where a global run reads the registry.
    """
    from lncontextservice.surface.server_environment import profile_home_from_environment
    from lnportableio.local_paths import runtime_area

    if registry_directory is None:
        registry_directory = runtime_area(environ, user_home).root
    from lncontextservice.search_settings import (
        EMBED_HOST_KEY,
        embed_connection_reader,
        required_embed_host,
        search_settings_path,
    )

    # Without embed_host in the search area of this profile home the step stops loudly.
    home = profile_home_from_environment(environ)
    embed_host = required_embed_host(home)

    # The API key is resolved when a store is embedded, not here: prune-index reads the same stores and embeds nothing.
    return held_stores(registry_directory, embed_host, f"{EMBED_HOST_KEY} of {search_settings_path(home)}",
                       embed_connection_reader(home, environ))


def _product_stores(run: GlobalRun) -> List[HeldStore]:
    from lncontextservice.search_settings import required_embed_connection
    from lncontextservice.surface.server_environment import profile_home_from_environment

    # This step embeds: an API key or a CA bundle that cannot be used stops it here, once, instead of once per store.
    required_embed_connection(profile_home_from_environment(run.environ), run.environ)
    return product_held_stores(run.environ, run.home, run.registry_directory)


def product_seams(run: GlobalRun) -> IndexFormSeams:
    from lncontextservice.surface.server_environment import settings_from_environment

    settings = settings_from_environment()
    return IndexFormSeams(_product_stores, lambda store: open_for_migration(store, settings))


def _refused_open(store: HeldStore) -> ContextManager[OpenedForMigration]:
    raise RuntimeError(f"refused: a test without stand-ins opens no store ({store.directory})")


def refusing_seams() -> IndexFormSeams:
    """A caller that brought no stand-ins (a test with its own sink) reaches no store of this machine."""
    return IndexFormSeams(lambda run: [], _refused_open)


INDEX_FORM_SEAM = "index form"
INDEX_FORM = SeamDeclaration(INDEX_FORM_SEAM, product_seams, refusing_seams)


def _global_step(run: GlobalRun) -> Tuple[InstallOutcome, ...]:
    """The global layer's step (module doc) — its own failure is its [failed] line."""
    seams: IndexFormSeams = run.seam(INDEX_FORM_SEAM)
    progress.step_began(WHERE)
    try:
        stores = seams.stores(run)
    except Exception as raised:  # noqa: BLE001 — the step's own failure is its [failed] line.
        logger.error("%s layer failed — layer=%s kind=%s why=%s", GLOBAL_LAYER, WHERE, type(raised).__name__,
                     step_failure_why(raised), exc_info=True)
        return (reported(raised_outcome(WHERE, raised)),)
    progress.step_ended(())
    logger.info("index form — %d stores held here", len(stores))
    outcomes = index_form_outcomes(stores, seams.open_store)
    # 옛 세대 색인이 남은 저장소를 매뉴얼 구획에 한 묶음으로 알린다 — 지우지는 않는다.
    note = old_generation_note([store.directory for store in stores],
                               embedder_generation())
    if note and outcomes:
        outcomes = (*outcomes[:-1], outcomes[-1].with_manual(note))
    return outcomes


INDEX_FORM_STEP = GlobalStep(WHERE, _global_step, separated=True, seams=(INDEX_FORM,))

__all__ = ["INDEX_FORM_SEAM", "INDEX_FORM_STEP", "WHERE", "IndexFormSeams", "product_seams", "refusing_seams", "HeldStore",
           "MigrationStalled", "OpenedForMigration", "held_stores", "index_form_outcomes", "migrate_in_batches",
           "open_for_migration", "product_held_stores"]
