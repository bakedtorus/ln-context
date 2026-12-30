"""prompt_recall_lexical — the prompt recall of a store this machine opens itself, by words only.

A hook is one short process: it cannot load an embedding model before each turn, and building the word index of a whole
large store takes longer than the hook has. So this reads the store file once, read only, and works in two steps:

1. every node's current text is checked for the words of each part (the same words as the word index,
   :func:`~lncontext.search.lexical_index.tokens`); a node holding too few of them is dropped, and the best
   :data:`SHORTLIST` by the rarity of the words they hold stay;
2. a :class:`~lncontext.search.lexical_index.LexicalIndex` over that shortlist ranks them (BM25), and the ranked
   numbers are kept while they are searchable and stand on a recalled stage.

A store whose texts are sealed is not read here: its answer is empty, with the reason in the log. A node that closes a
chain of decisions carries its summary only, since this process cannot know whether its axis was given.
"""

from __future__ import annotations

import logging
import math
import sqlite3
import time
from typing import AbstractSet, Dict, List, Sequence, Set, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.live_process_definition import LiveProcessDefinition
from lncontext.body.prompt_recall_scope import recalled_stages
from lncontext.body.reflection_axis import ReflectionAxis
from lncontext.body.revision_text_port import is_sealed_store
from lncontext.body.schema import VERB_DELETE
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.body.stage_definition_store import StageDefinitionStore
from lncontext.search.lexical_index import LexicalIndex, tokens
from lncontext.store.birth_issuer import BirthIssuer
from lncontextservice.hooks.prompt_recall_query import PromptRecallHit
from lncontextservice.surface.observation_reads import read_store, require_supported_schema

logger = logging.getLogger(__name__)

SHORTLIST = 200
# A node is near a part only when it holds this share of the part's words, and at least this many. Provisional values.
WORD_SHARE_FLOOR = 0.3
WORD_COUNT_FLOOR = 3

_CURRENT_TEXTS = "SELECT item_no, gist, body, verb, MAX(birth) FROM item_revision GROUP BY item_no"


def read_body_context(connection: sqlite3.Connection) -> BodyContext:
    """A body context over *connection* (a read-only one), judged by the store's newest stage definition; it writes
    nothing."""
    require_supported_schema(connection)
    latest = StageDefinitionStore(connection).latest()
    if latest is None:
        raise RuntimeError("the store carries no stage definition revision, so its work cannot be judged")
    issuer = BirthIssuer(wall_ns=time.time_ns, monotonic_ns=time.monotonic_ns, store_floor=0)
    process = LiveProcessDefinition(latest.definition.process_definition(), latest.revision_no)
    return BodyContext(connection, issuer, process)


def lexical_hits(
    database_path: str, segments: Sequence[str], *, limit: int, excluded_nos: AbstractSet[int] = frozenset(),
) -> List[List[PromptRecallHit]]:
    """For each part of *segments*, its nearest nodes by words, at most *limit*, without *excluded_nos*."""
    return read_store(database_path, lambda connection: _hits(connection, segments, limit, excluded_nos))


def _hits(
    connection: sqlite3.Connection, segments: Sequence[str], limit: int, excluded_nos: AbstractSet[int],
) -> List[List[PromptRecallHit]]:
    if is_sealed_store(connection):
        logger.warning("prompt recall reads no sealed store by itself — nothing is recalled")
        return []
    ctx = read_body_context(connection)
    process = ctx.process_definition()
    stages, projection = recalled_stages(process), ctx.projection()
    corpus, axis = SearchableCorpus(ctx), ReflectionAxis(ctx)
    texts = {int(no): (str(gist), str(body)) for no, gist, body, verb, _ in connection.execute(_CURRENT_TEXTS)
             if verb != VERB_DELETE and no not in excluded_nos}
    found: List[List[PromptRecallHit]] = []
    for segment, shortlist in zip(segments, _shortlists(texts, segments)):
        index = LexicalIndex()
        index.admit_all({no: texts[no] for no in shortlist})
        hits: List[PromptRecallHit] = []
        for no, _ in index.top(segment, None, len(shortlist)):
            stage = projection.stage_tag_of(no)
            if stage is None or stage not in stages or not corpus.is_searchable(no):
                continue
            gist, body = texts[no]
            hits.append(PromptRecallHit(
                no, process.name_of(stage), gist, "" if axis.is_closing_of_decisions(no) else body))
            if len(hits) >= limit:
                break
        found.append(hits)
    return found


def _shortlists(texts: Dict[int, Tuple[str, str]], segments: Sequence[str]) -> List[List[int]]:
    """For each part, the nodes holding enough of its words, the rarest words first."""
    wanted = [set(tokens(segment)) for segment in segments]
    every: Set[str] = set().union(*wanted)
    holders: Dict[str, Set[int]] = {word: set() for word in every}
    for no, (gist, body) in texts.items():
        text = f"{gist}\n{body}".lower()
        for word in every:
            if word in text:
                holders[word].add(no)
    return [_best(words, holders, len(texts)) for words in wanted]


def _best(words: Set[str], holders: Dict[str, Set[int]], population: int) -> List[int]:
    counts: Dict[int, int] = {}
    weights: Dict[int, float] = {}
    for word in words:
        rarity = math.log(1.0 + population / (1 + len(holders[word])))
        for no in holders[word]:
            counts[no] = counts.get(no, 0) + 1
            weights[no] = weights.get(no, 0.0) + rarity
    needed = max(WORD_COUNT_FLOOR, math.ceil(len(words) * WORD_SHARE_FLOOR))
    return sorted((no for no, count in counts.items() if count >= needed),
                  key=lambda no: (-weights[no], no))[:SHORTLIST]


__all__ = ["SHORTLIST", "WORD_COUNT_FLOOR", "WORD_SHARE_FLOOR", "lexical_hits"]
