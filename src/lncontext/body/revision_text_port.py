"""revision_text_port — the refusal of a store whose revision text is sealed.

:mod:`~lncontext.store.sealed_store` says what a sealed store is and answers before a store is opened. The assembly asks
:func:`is_sealed_store` once more on its own connection and stops with :class:`SealedStoreWithoutPort`: read as plain
text, such a store would answer empty bodies.
"""

from __future__ import annotations

from lncontext.store.sealed_store import REVISION_TEXT_TABLE_NAME, is_sealed_store


class SealedStoreWithoutPort(RuntimeError):
    """The store keeps its revision text sealed; read as plain text it would answer empty bodies."""


__all__ = ["REVISION_TEXT_TABLE_NAME", "SealedStoreWithoutPort", "is_sealed_store"]
