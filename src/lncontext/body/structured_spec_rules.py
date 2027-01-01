"""The store's rules for the structured specs of the noun and concept doors.

A spec (:mod:`~lncontext.body.structured_specs`) checks its own shape. What only the store can tell is checked here,
inside the writer's transaction, when a draft opens and again when it is committed:

* a node a spec points at stands (exists, is not deleted, is not superseded);
* a noun a spec names as a subject, an object or a singular is a node of the noun stage, and a plural's singular noun
  holds a singular spec;
* the node's summary and body rendered from the spec fit the store's limits.

A concept spec is also held to what a new write may say (:meth:`ConceptSpec.validate_for_write`), so a draft opened
before that rule stood is not committed as it was opened; reading a stored row never comes here.

It also gives the rendered summary and body, the citations a spec lays with their roles, and whether a store takes
structured specs at all: its definition carries the noun stage and its texts are not sealed (a sealed store writes
its texts through the sealing port, and a spec is plain JSON).
"""

from __future__ import annotations

import logging
from typing import Dict, List, Mapping, Optional, Sequence, Tuple, Union

from lncontext.body import product_stage_ids as ids
from lncontext.body.item_store import ItemStore
from lncontext.body.node_absence import node_absence_refusal
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.projection import Projection
from lncontext.body.refusal import Refusal
from lncontext.body.stage_id import StageId
from lncontext.body.structured_specs import (KIND_CONCEPT, KIND_NOUN, NUMBER_SINGULAR, ConceptSpec, NounSpec,
                                             StructuredSpecError, spec_of)
from lncontext.body.write_checks import fix_argument
from lncontext.body.write_thresholds import GIST_MAX_CHARS
from lncontext.interface_text import (
    CITATION_ROLE_ASSUMPTION,
    CITATION_ROLE_OBJECT_NOUN,
    CITATION_ROLE_REASON,
    CITATION_ROLE_SINGULAR_NOUN,
    CITATION_ROLE_SUBJECT_NOUN,
    NODE_STATE_SUPERSEDED,
    TOOL_CREATE_CONCEPT_DRAFT,
    TOOL_CREATE_NOUN_DRAFT,
    TOOL_MODIFY_AND_COMMIT_CONCEPT_DRAFT,
    TOOL_MODIFY_AND_COMMIT_NOUN_DRAFT,
)

logger = logging.getLogger(__name__)

Spec = Union[NounSpec, ConceptSpec]
# The stage each spec kind is written on, in the product definition.
STAGE_OF_KIND: Mapping[str, StageId] = {KIND_NOUN: StageId(ids.NOUN_ID), KIND_CONCEPT: StageId(ids.CONCEPT_ID)}
# The argument a rendered text that is too long is shortened through, per kind: the summary, then the body.
_SHORTEN_SUMMARY: Mapping[str, str] = {KIND_NOUN: "term_text", KIND_CONCEPT: "verb_text"}
_SHORTEN_BODY: Mapping[str, str] = {KIND_NOUN: "definition_text", KIND_CONCEPT: "reason_text"}


# The doors of each kind: the one that opens its draft and the one that commits it edited.
CREATE_DOOR_OF_KIND: Mapping[str, str] = {KIND_NOUN: TOOL_CREATE_NOUN_DRAFT, KIND_CONCEPT: TOOL_CREATE_CONCEPT_DRAFT}
MODIFY_DOOR_OF_KIND: Mapping[str, str] = {KIND_NOUN: TOOL_MODIFY_AND_COMMIT_NOUN_DRAFT,
                                          KIND_CONCEPT: TOOL_MODIFY_AND_COMMIT_CONCEPT_DRAFT}


def structured_door_refusal(kind_tag: str, draft_no: Optional[int] = None) -> Refusal:
    """USE_OTHER_TOOL to the kind's own door: with a draft, the door that commits it edited; without, the door that
    opens one."""
    if draft_no is None:
        return Refusal(case="structured_stage_door", values={"tool": CREATE_DOOR_OF_KIND[kind_tag]})
    return Refusal(case="structured_stage_door",
                   values={"tool": MODIFY_DOOR_OF_KIND[kind_tag], "arguments": {"draft_no": draft_no}})


def takes_structured_specs(process: ProcessDefinition) -> bool:
    """Whether the noun and concept doors stand on this store — its definition carries the noun stage and the
    concept stage."""
    names = process.names()
    return ids.NOUN_ID in names and ids.CONCEPT_ID in names


def parsed_spec(kind_tag: str, spec_json: str) -> Spec:
    """The spec of a declared ``(kind_tag, spec_json)`` — a stored text that does not parse is a broken store."""
    try:
        return spec_of(kind_tag, spec_json)
    except StructuredSpecError as broken:
        logger.error("structured spec unreadable — kind %r: %s", kind_tag, broken)
        raise RuntimeError(f"a declared {kind_tag} spec does not parse: {broken}") from broken


def spec_citations(spec: Spec) -> Tuple[Tuple[int, str], ...]:
    """The citations a spec lays, ``(node_no, role)`` in the spec's order."""
    if isinstance(spec, NounSpec):
        return () if spec.singular_noun_no is None else ((spec.singular_noun_no, CITATION_ROLE_SINGULAR_NOUN),)
    return (*((one, CITATION_ROLE_SUBJECT_NOUN) for one in spec.subject_noun_nos),
            *((one, CITATION_ROLE_OBJECT_NOUN) for one in spec.object_noun_nos),
            *((one, CITATION_ROLE_REASON) for one in spec.reason_node_nos),
            *((one, CITATION_ROLE_ASSUMPTION) for one in spec.assumption_node_nos))


class StructuredSpecRules:
    """The store's checks and rendering of one spec — reads only."""

    def __init__(self, process: ProcessDefinition, projection: Projection, items: ItemStore) -> None:
        self._process = process
        self._projection = projection
        self._items = items

    def refusals(self, spec: Spec) -> Tuple[Refusal, ...]:
        """What a new write may not say first, then every refusal of the nodes a spec points at, in argument order."""
        found: List[Refusal] = []
        if isinstance(spec, NounSpec):
            if spec.singular_noun_no is not None:
                found += self._noun_refusals("singular_noun_no", (spec.singular_noun_no,), singular=True)
        else:
            try:
                spec.validate_for_write()
            except StructuredSpecError as wrong:
                found.append(fix_argument("structured_argument_invalid", wrong.argument_name, expected=str(wrong)))
            found += self._noun_refusals("subject_noun_nos", spec.subject_noun_nos)
            found += self._noun_refusals("object_noun_nos", spec.object_noun_nos)
            found += self._standing_refusals("reason_node_nos", spec.reason_node_nos)
            found += self._standing_refusals("assumption_node_nos", spec.assumption_node_nos)
        if found:
            logger.info("structured spec refused — %d refusals: %s", len(found), [one.case for one in found])
        return tuple(found)

    def rendered(self, kind_tag: str, spec: Spec, body_max_chars: int) -> Tuple[Tuple[str, str], Tuple[Refusal, ...]]:
        """``((summary, body), refusals)`` — the texts a spec renders, refused when one is over the store's limit."""
        if isinstance(spec, NounSpec):
            summary, body = spec.render_summary(), spec.render_body()
        else:
            names = self.noun_names((*spec.subject_noun_nos, *spec.object_noun_nos))
            summary, body = spec.render_summary(names), spec.render_body(names)
        refused: List[Refusal] = []
        for text, limit, argument in ((summary, GIST_MAX_CHARS, _SHORTEN_SUMMARY[kind_tag]),
                                      (body, body_max_chars, _SHORTEN_BODY[kind_tag])):
            if len(text) > limit:
                refused.append(fix_argument("structured_text_too_long", argument, expected={"max_chars": limit},
                                            actual=len(text)))
        return (summary, body), tuple(refused)

    def noun_names(self, node_nos: Sequence[int]) -> Dict[int, str]:
        """Each noun's term — its current spec's term, else its current summary; a number without either is left out."""
        specs = self._items.current_structured_specs(node_nos)
        names: Dict[int, str] = {}
        for number in node_nos:
            declared = specs.get(number)
            if declared is not None and declared[0] == KIND_NOUN:
                names[number] = parsed_spec(*declared).term_text  # type: ignore[union-attr]
                continue
            current = self._items.current(number)
            if current is not None and current.gist:
                names[number] = current.gist
        return names

    def _standing_refusal(self, argument_name: str, node_no: int) -> Optional[Refusal]:
        absent = node_absence_refusal(self._items, node_no, argument_name)
        if absent is not None:
            return absent
        successor = self._projection.successor_of(node_no)
        if successor is not None:
            return fix_argument("node_superseded", argument_name, node_no=node_no, node_state=NODE_STATE_SUPERSEDED,
                                expected=successor)
        return None

    def _standing_refusals(self, argument_name: str, node_nos: Sequence[int]) -> List[Refusal]:
        return [one for one in (self._standing_refusal(argument_name, number) for number in node_nos) if one]

    def _noun_refusals(self, argument_name: str, node_nos: Sequence[int], *, singular: bool = False) -> List[Refusal]:
        found: List[Refusal] = []
        for number in node_nos:
            standing = self._standing_refusal(argument_name, number)
            if standing is not None:
                found.append(standing)
                continue
            stage = self._projection.stage_tag_of(number)
            if stage != ids.NOUN_ID:
                found.append(fix_argument("noun_reference_not_a_noun", argument_name, node_no=number,
                                          expected=[STAGE_OF_KIND[KIND_NOUN]], actual=stage))
                continue
            if singular and self._number_of(number) != NUMBER_SINGULAR:
                found.append(fix_argument("singular_noun_not_singular", argument_name, node_no=number,
                                          expected=NUMBER_SINGULAR, actual=self._number_of(number)))
        return found

    def _number_of(self, noun_no: int) -> Optional[str]:
        declared = self._items.current_structured_specs((noun_no,)).get(noun_no)
        if declared is None or declared[0] != KIND_NOUN:
            return None
        return parsed_spec(*declared).number_tag  # type: ignore[union-attr]


__all__ = ["CREATE_DOOR_OF_KIND", "MODIFY_DOOR_OF_KIND", "STAGE_OF_KIND", "Spec", "StructuredSpecRules",
           "parsed_spec", "spec_citations", "structured_door_refusal", "takes_structured_specs"]
