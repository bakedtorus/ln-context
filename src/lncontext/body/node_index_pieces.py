"""node_index_pieces — the pieces one node's text becomes in the node index.

The rule depends on the index's form (:mod:`~lncontext.search.index_form`):

* form 1 (:data:`~lncontext.search.index_form.LEGACY_FORM`) — the text goes through the legacy
  :class:`~lncontext.search.document_chunking.DocumentChunking`, whatever the body's length;
* form 2 (:data:`~lncontext.search.index_form.ONE_PIECE_FORM`) — a body of the store's body limit (*body_max_chars*,
  the project's embedding limit) or fewer characters makes the whole text one piece (region
  ``""``), and the embedding server cuts what lies past its window; a longer body — only nodes written before the limit
  stood, or under a larger one — keeps the legacy pieces.

A text that is blank has no piece in either form.

Module boundary: the form, the text, the body's length, the legacy chunking and the body limit come in as
arguments;
the indexer, the recovery planner and the installer's migration call this one function, so the rule is not built twice.
"""

from __future__ import annotations

from typing import List

from lncontext.search.document_chunking import DocumentChunking
from lncontext.search.index_form import KNOWN_FORMS, LEGACY_FORM
from lnsealedrecord.document_chunk import DocumentChunk

# The region label of the one piece — the same label a heading-less legacy text gets for its first section.
WHOLE_TEXT_REGION = ""


def node_index_pieces(form: int, text: str, body_chars: int, legacy: DocumentChunking,
                      body_max_chars: int) -> List[DocumentChunk]:
    """The pieces of *text* (summary + newline + body, with a body of *body_chars* characters) in index *form*, for a
    store whose body limit is *body_max_chars*."""
    if form not in KNOWN_FORMS:
        raise ValueError(f"index form {form!r} is not one of {KNOWN_FORMS}")
    if form == LEGACY_FORM or body_chars > body_max_chars:
        return legacy.pieces(text)
    if not text.strip():
        return []
    return [DocumentChunk(WHOLE_TEXT_REGION, text)]


__all__ = ["WHOLE_TEXT_REGION", "node_index_pieces"]
