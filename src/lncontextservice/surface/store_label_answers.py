"""store_label_answers — the one request and answer shape of the store's project name.

The process that holds a store open answers for its name at the owner's local door
(:mod:`~lncontextservice.access.direct_owner_service`), which takes ``{action, name, set_by}``:

* ``read`` — ``name`` and ``set_by`` are not looked at;
* ``write_if_absent`` / ``rename`` — *name* a string (the character rule is the label module's, and a name that breaks
  it raises :class:`~lncontext.body.store_label.LabelRefused` unchanged) and *set_by* a name of who sets it.

A request of another shape is :class:`StoreLabelRequestInvalid`. There is no MCP tool for this.

Module boundary: a function of the payload and :class:`StoreLabels`; no socket, HTTP or registry.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Protocol

from lncontext.body.set_store_label_op import ACTION_READ, STORE_LABEL_ACTIONS, StoreLabelOutcome
from lncontext.body.store_label import LABEL_MAX_CHARS

FIELD_ACTION = "action"
FIELD_NAME = "name"
FIELD_SET_BY = "set_by"
# The refusal's value that says which rule the name broke.
FIELD_LABEL_FAULT = "label_fault"


class StoreLabelRequestInvalid(ValueError):
    """The request is not one of the shapes of the module doc."""


class StoreLabels(Protocol):
    """Who holds the store open (:class:`~lncontextservice.surface.service_assembly.ServiceAssembly`)."""

    def read_store_label(self) -> StoreLabelOutcome: ...

    def set_store_label(self, action: str, name: str, set_by: str) -> StoreLabelOutcome: ...


def store_label_answer(labels: StoreLabels, payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Run the action *payload* names over *labels* and answer its outcome's fields."""
    action = payload.get(FIELD_ACTION)
    if action not in STORE_LABEL_ACTIONS:
        raise StoreLabelRequestInvalid(f"action has to be one of {STORE_LABEL_ACTIONS}, not {action!r}")
    if action == ACTION_READ:
        return outcome_fields(labels.read_store_label())
    name, set_by = payload.get(FIELD_NAME), payload.get(FIELD_SET_BY)
    if not isinstance(name, str):
        raise StoreLabelRequestInvalid(f"{action} takes the name as a string, not {name!r}")
    if not isinstance(set_by, str) or not set_by.strip() or len(set_by) > LABEL_MAX_CHARS:
        raise StoreLabelRequestInvalid(f"{action} takes set_by, who sets the name, in 1 to {LABEL_MAX_CHARS} "
                                       f"characters, not {set_by!r}")
    return outcome_fields(labels.set_store_label(str(action), name, set_by))


def outcome_fields(outcome: StoreLabelOutcome) -> Dict[str, Any]:
    """*outcome* as both doors answer it; ``label`` is ``None`` for a store without a name."""
    label = outcome.label
    return {"action": outcome.action, "label": None if label is None else label.name,
            "set_at": None if label is None else label.set_at, "set_by": None if label is None else label.set_by,
            "wrote": outcome.wrote, "previous_name": outcome.previous_name}


__all__ = ["FIELD_ACTION", "FIELD_LABEL_FAULT", "FIELD_NAME", "FIELD_SET_BY", "StoreLabelRequestInvalid", "StoreLabels",
           "outcome_fields", "store_label_answer"]
