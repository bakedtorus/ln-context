"""set_store_label_op — the store's project name set or read through the owner's writer.

:mod:`~lncontext.body.store_label` holds the one-row table, the character rule and the two writes; these ops are how the
process that holds the store open runs them, on its own writer thread, so a name changes while sessions use the store.

* :class:`SetStoreLabelOp` — ``write_if_absent`` keeps a name that stands, ``rename`` replaces it. A name that breaks
  the rule is :class:`~lncontext.body.store_label.LabelRefused` and the transaction is rolled back.
* :class:`ReadStoreLabelOp` — the name as it stands.

Module boundary: the body context and the label module; who may call and over what wire is the caller's.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.store_label import StoreLabel
from lncontext.store.durable_context import DurableContext

ACTION_READ = "read"
ACTION_WRITE_IF_ABSENT = "write_if_absent"
ACTION_RENAME = "rename"
WRITE_ACTIONS = (ACTION_WRITE_IF_ABSENT, ACTION_RENAME)
STORE_LABEL_ACTIONS = (ACTION_READ, *WRITE_ACTIONS)


@dataclass(frozen=True)
class StoreLabelOutcome:
    """What one action came to: the name that stands after it, whether this action wrote it, and the one before."""

    action: str
    label: Optional[StoreLabel]
    wrote: bool = False
    previous_name: Optional[str] = None


class SetStoreLabelOp:
    """One write of the name, *action* one of :data:`WRITE_ACTIONS` (module doc)."""

    def __init__(self, action: str, name: str, set_by: str, at: float) -> None:
        if action not in WRITE_ACTIONS:
            raise ValueError(f"a store label write is one of {WRITE_ACTIONS}, not {action!r}")
        self._action, self._name, self._set_by, self._at = action, name, set_by, at

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> StoreLabelOutcome:
        body_ctx = BodyContext.of(ctx)
        try:
            before = body_ctx.store_label()
            wrote = body_ctx.set_store_label(self._name, self._set_by, self._at,
                                             only_if_absent=self._action == ACTION_WRITE_IF_ABSENT)
            outcome = StoreLabelOutcome(self._action, body_ctx.store_label(), wrote,
                                        None if before is None else before.name)
            body_ctx.commit()
        except BaseException:
            body_ctx.rollback()
            raise
        return outcome


class ReadStoreLabelOp:
    """The name as it stands (module doc)."""

    def is_mutation(self) -> bool:
        return False

    def apply(self, ctx: DurableContext) -> StoreLabelOutcome:
        return StoreLabelOutcome(ACTION_READ, BodyContext.of(ctx).store_label())


__all__ = ["ACTION_READ", "ACTION_RENAME", "ACTION_WRITE_IF_ABSENT", "STORE_LABEL_ACTIONS", "WRITE_ACTIONS",
           "ReadStoreLabelOp", "SetStoreLabelOp", "StoreLabelOutcome"]
