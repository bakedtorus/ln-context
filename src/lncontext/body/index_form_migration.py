"""index_form_migration — move one node index from form 1 to form 2 in batches.


:func:`migrate_index_form` does **one batch** of one store; the installer's index form step calls it again with the
cursor the last batch answered until the form is 2. One batch's work is bounded by *limit*, not by the size of the
store: a fixed time limit on a whole store has a store size past which it fails. The order is the
contract:

1. **Read the form.** An index already in :data:`~lncontext.search.index_form.CURRENT_FORM` is left alone.
2. **Put one batch in.** An indexer that builds form-2 pieces (its form is given, not read) compares the searchable
   nodes numbered past *after_no* with the fingerprints the index holds, and embeds and admits the first *limit* of
   those that differ, in number order. A node whose body is past the store's body limit has the same pieces in both
   forms, so it is not touched; neither is a node whose text was one piece already. The answer carries how many
   differing nodes stand past this batch (``remaining``) and the last number of the batch (``next_after_no``) —
   the cursor only grows, so the calls end after at most one pass over the numbers, whatever a node does.
3. **Write the form.** Only in a batch after which nothing remains: when the embedding server or the store fails the
   exception goes up and the form stays 1, so the next run starts again from the nodes that still differ (설계 규칙
   — a half-moved index never says form 2). Nodes already put in are not embedded again: their fingerprints match.
4. **Catch up once.** A server that wrote a node while the batches ran built it in form 1 (a new node past the cursor
   is met by a later batch; a new revision of a node behind it is not); the rows are read again and what differs now
   is put in the same way. Servers read the form file on each write, so after step 3 they write form 2 themselves.

Module boundary: the index directory, a factory for an indexer of a given form and a reader of the
searchable rows come in as arguments; this module opens no store, embedder or file but the form file.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Tuple

from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.search.index_form import CURRENT_FORM, read_index_form, write_index_form

logger = logging.getLogger(__name__)

# number -> (summary, body) of every searchable current node.
SearchableRows = Mapping[int, Tuple[str, str]]

# The nodes one batch embeds; the installer's calls use it, another caller may ask up to the cap.
MIGRATION_BATCH_NODES = 64
MIGRATION_BATCH_CAP = 512


@dataclass(frozen=True)
class IndexFormMigration:
    """What one batch did to one index (the last batch also wrote the form and caught up)."""

    directory: str
    form_before: int
    form_after: int
    # Nodes embedded again in this batch's step 2 and, in the last batch, in step 4.
    reindexed: int
    caught_up: int
    # Searchable nodes whose body is past the cap — their legacy pieces are kept.
    legacy_kept: int
    searchable: int
    # Differing nodes numbered past this batch, and the cursor the next batch starts after.
    remaining: int = 0
    next_after_no: int = 0

    def moved(self) -> bool:
        return self.form_before != self.form_after

    def finished(self) -> bool:
        """The index is in the current form — no batch is left to call."""
        return self.form_after == CURRENT_FORM


def migrate_index_form(
    directory: Path,
    indexer_of_form: Callable[[int], ItemCorpusIndexer],
    searchable_rows: Callable[[], SearchableRows],
    limit: int,
    after_no: int = 0,
) -> IndexFormMigration:
    """One batch of moving the index in *directory* to the current form (module doc); what it did."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MIGRATION_BATCH_CAP:
        raise ValueError(f"limit has to be an integer from 1 to {MIGRATION_BATCH_CAP}: {limit!r}")
    if isinstance(after_no, bool) or not isinstance(after_no, int) or after_no < 0:
        raise ValueError(f"after_no has to be an integer of 0 or more: {after_no!r}")
    before = read_index_form(directory)
    if before == CURRENT_FORM:
        logger.info("index form migration — %s is form %d already; nothing to do", directory, before)
        return IndexFormMigration(str(directory), before, before, 0, 0, 0, 0, 0, after_no)
    indexer = indexer_of_form(CURRENT_FORM)
    rows = searchable_rows()
    changed = indexer.differing({no: row for no, row in rows.items() if no > after_no})
    batch_nos = sorted(changed)[:limit]
    remaining = len(changed) - len(batch_nos)
    cursor = batch_nos[-1] if batch_nos else after_no
    reindexed = indexer.admit_many({no: changed[no] for no in batch_nos}) if batch_nos else 0
    if remaining:
        logger.info("index form migration — %s form %d: batch after node %d put %d nodes in (through node %d), %d "
                    "differing nodes remain", directory, before, after_no, reindexed, cursor, remaining)
        return IndexFormMigration(str(directory), before, before, reindexed, 0, 0, len(rows), remaining, cursor)
    write_index_form(directory, CURRENT_FORM)
    later = searchable_rows()
    caught = indexer.differing(later)
    caught_up = indexer.admit_many(caught) if caught else 0
    legacy = sum(1 for _, body in later.values() if len(body) > indexer.body_max_chars())
    logger.info("index form migration — %s is form %d: last batch after node %d put %d nodes in, %d caught up, %d "
                "legacy nodes kept", directory, CURRENT_FORM, after_no, reindexed, caught_up, legacy)
    return IndexFormMigration(str(directory), before, CURRENT_FORM, reindexed, caught_up, legacy, len(later), 0,
                              cursor)


__all__ = ["MIGRATION_BATCH_CAP", "MIGRATION_BATCH_NODES", "IndexFormMigration", "SearchableRows",
           "migrate_index_form"]
