"""The noun and concept doors' declarations and the pieces :class:`WriteSurface` runs them with.


* the four shapes — ``create_noun_draft`` and ``create_concept_draft`` take the parts of a spec in place of a summary,
  a body and a stage; ``modify_and_commit_noun_draft`` and ``modify_and_commit_concept_draft`` take the same parts with
  a draft number and the commit's link arguments;
* :func:`structured_spec_of` — the spec those parts make, ``(kind_tag, spec_json)``; a part the spec does not take is
  ``FIX_ARGUMENT`` on that argument (``structured_argument_invalid``), and so is a new concept's verb of more than one
  word;
* :func:`structured_registration_doors` — the commit calls a structured draft offers: ``commit_draft`` and the kind's
  own edited commit;
* :class:`StructuredStoreProbe` — whether this store takes specs and which spec a draft opened with, read on the
  writer's queue, for the bypass refusal of ``create_draft`` and of the edited commits
  (:func:`structured_stage_refusal`).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional, Tuple

from lncontext.body import product_stage_ids as ids
from lncontext.body.body_context import BodyContext
from lncontext.body.refusal import Refusal
from lncontext.body.structured_spec_rules import (CREATE_DOOR_OF_KIND, MODIFY_DOOR_OF_KIND, structured_door_refusal,
                                                  takes_structured_specs)
from lncontext.body.structured_specs import (KIND_CONCEPT, KIND_NOUN, NUMBER_TAGS, ConceptSpec, NounSpec,
                                             StructuredSpecError)
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import ROOT_NODE_NO
from lncontext.store.durable_context import DurableContext
from lncontextservice.surface.request_shape import (INTEGER, INTEGERS, STRING, STRINGS, AcceptedRequest, Field,
                                                    RequestShape, shape_of)
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.write_shapes import COMMIT_DRAFT_SHAPE

logger = logging.getLogger(__name__)

# The refusal of a door on a store that takes no spec: no noun stage, or sealed texts.
NOT_TAKEN = "structured_specs_not_taken"
# The kind a stage's draft must come through, on a store that takes specs.
KIND_OF_STAGE: Mapping[str, str] = {ids.NOUN_ID: KIND_NOUN, ids.CONCEPT_ID: KIND_CONCEPT}

_NOUN_FIELDS = (
    Field("term_text", STRING, "the term, a word or a short phrase", required=True, non_blank=True),
    Field("number_tag", STRING, f"{'/'.join(NUMBER_TAGS)}: the two are separate nodes", required=True,
          vocabulary=NUMBER_TAGS),
    Field("definition_text", STRING, "what the term means in this project", required=True, non_blank=True),
    Field("singular_noun_no", INTEGER, "on a plural only: the current singular noun it is the plural of"),
)
_CONCEPT_FIELDS = (
    Field("subject_noun_nos", INTEGERS, "one or more current nouns that do what the verb says", required=True,
          min_items=1),
    Field("verb_text", STRING, "one single-word verb (at most 30 chars; no spaces or punctuation; put qualifiers in "
          "verb_qualifier_texts)", required=True, non_blank=True),
    Field("reason_text", STRING, "why, in prose: it must be written", required=True, non_blank=True),
    Field("object_noun_nos", INTEGERS, "current nouns the verb acts on; none for an intransitive verb"),
    Field("subject_qualifier_texts", STRINGS, "conditions on the subjects"),
    Field("object_qualifier_texts", STRINGS, "conditions on the objects"),
    Field("verb_qualifier_texts", STRINGS, "conditions on the verb"),
    Field("reason_node_nos", INTEGERS, "current nodes the reason rests on"),
    Field("assumption_texts", STRINGS, "premises, as factual preconditions (never design directives)"),
    Field("assumption_node_nos", INTEGERS, "premises, as current nodes"),
    Field("source_text", STRING, "where the person spoke the decision, in its words", required=True,
          non_blank=True),
)
_AUTHOR = Field("author_text", STRING, "actor recorded on this revision")
_REPLACES = Field("replaces_no", INTEGER, "a current child of parent_no on this stage that this draft replaces; "
                  "its commit must retire it in the same transaction")
_COMMIT_LINKS = (
    Field("cited_nos", INTEGERS, "node numbers to cite explicitly"),
    Field("sibling_complement_nos", INTEGERS, "existing siblings (same stage tag, same parent) that do not take up a "
          "property or component of the parent which this node takes up"),
    Field("supersedes_own_recent_no", INTEGER, "a node this same session committed under an hour ago, childless and "
          "on this node's stage, that this node replaces; it must also be in cited_nos"),
    Field("replacement_reason_no", INTEGER, "the node on which this commit supersedes the node its draft named in "
          "replaces_no: an integration among its descendants or a reflection anywhere"),
    _AUTHOR,
)
_DRAFT = Field("draft_no", INTEGER, "draft number returned by the kind's create door", required=True)

CREATE_SHAPES: Mapping[str, RequestShape] = {
    KIND_NOUN: shape_of(
        CREATE_DOOR_OF_KIND[KIND_NOUN],
        Field("parent_no", INTEGER, f"{ROOT_NODE_NO}, the project root, or a noun this noun belongs under",
              required=True),
        *_NOUN_FIELDS, _REPLACES, _AUTHOR),
    KIND_CONCEPT: shape_of(
        CREATE_DOOR_OF_KIND[KIND_CONCEPT],
        Field("parent_no", INTEGER, "a generation, or the concept this one is a part of", required=True),
        *_CONCEPT_FIELDS, _REPLACES,
        Field("adopted_child_nos", INTEGERS, "concept children of parent_no that this new concept takes under it, "
              "each with its whole subtree, when it is committed", min_items=1),
        _AUTHOR),
}
MODIFY_SHAPES: Mapping[str, RequestShape] = {
    kind: shape_of(MODIFY_DOOR_OF_KIND[kind], _DRAFT,
                   Field("parent_no", INTEGER, "derivation parent node number", required=True), *fields, *_COMMIT_LINKS)
    for kind, fields in ((KIND_NOUN, _NOUN_FIELDS), (KIND_CONCEPT, _CONCEPT_FIELDS))
}


def structured_spec_of(surface: str, kind_tag: str, request: AcceptedRequest) -> Tuple[str, str]:
    """``(kind_tag, spec_json)`` of an accepted request — a part the spec refuses is ``FIX_ARGUMENT`` on it."""
    try:
        if kind_tag == KIND_NOUN:
            spec: NounSpec | ConceptSpec = NounSpec(
                request.text("term_text"), request.text("number_tag"), request.text("definition_text"),
                request.optional_integer("singular_noun_no"))
        else:
            spec = ConceptSpec(
                subject_noun_nos=request.integers("subject_noun_nos"),
                object_noun_nos=request.integers("object_noun_nos"),
                verb_text=request.text("verb_text"), reason_text=request.text("reason_text"),
                subject_qualifier_texts=request.strings("subject_qualifier_texts") or (),
                object_qualifier_texts=request.strings("object_qualifier_texts") or (),
                verb_qualifier_texts=request.strings("verb_qualifier_texts") or (),
                reason_node_nos=request.integers("reason_node_nos"),
                assumption_texts=request.strings("assumption_texts") or (),
                assumption_node_nos=request.integers("assumption_node_nos"),
                source_text=request.text("source_text"))
            spec.validate_for_write()
    except StructuredSpecError as wrong:
        raise SurfaceRejection(surface, fix_argument("structured_argument_invalid", wrong.argument_name,
                                                     expected=str(wrong))) from wrong
    logger.debug("structured spec accepted — door %s, kind %s", surface, kind_tag)
    return kind_tag, spec.to_json()


def structured_registration_doors(kind_tag: str, draft_no: int, parent_no: int) -> Dict[str, Any]:
    """The commit calls a structured draft offers — copied whole, with the names still to add beside them."""
    known = {"draft_no": draft_no, "parent_no": parent_no}

    def _door(shape: RequestShape) -> Dict[str, Any]:
        door: Dict[str, Any] = {"arguments": dict(known),
                                "optional_argument_names": [one for one in shape.optional_names() if one not in known]}
        required = [one for one in shape.required_names() if one not in known]
        if required:
            door["required_argument_names"] = required
        return door

    return {"commit_draft": _door(COMMIT_DRAFT_SHAPE), MODIFY_DOOR_OF_KIND[kind_tag]: _door(MODIFY_SHAPES[kind_tag])}


class StructuredStoreProbe:
    """A read on the writer's queue: whether this store takes specs, and the spec kind a draft opened with."""

    def __init__(self, draft_no: Optional[int] = None) -> None:
        self._draft_no = draft_no

    def is_mutation(self) -> bool:
        return False

    def apply(self, ctx: DurableContext) -> Tuple[bool, Optional[str]]:
        body = BodyContext.of(ctx)
        takes = takes_structured_specs(body.process_definition())
        if self._draft_no is None:
            return takes, None
        declared = body.reservations().declared_structured_spec(self._draft_no)
        return takes, None if declared is None else declared[0]


def require_structured_store(surface: str, probe: Any) -> None:
    """A noun or concept door on a store that takes no spec — ``NOT_RECOVERABLE`` before anything is judged."""
    takes, _ = probe(StructuredStoreProbe())
    if not takes:
        raise SurfaceRejection(surface, Refusal(case=NOT_TAKEN, values={"reason_tag": NOT_TAKEN}))


def structured_stage_refusal(probe: Any, stage_tag: str, draft_no: Optional[int] = None) -> Optional[Refusal]:
    """The bypass refusal of a generic door — *probe* runs a :class:`StructuredStoreProbe`.

    ``create_draft`` on the noun or concept stage goes to the kind's create door; an edited generic commit of a
    structured draft, or onto those stages, goes to the kind's edited commit with that draft. A store that takes no
    spec keeps its generic doors.
    """
    if stage_tag not in KIND_OF_STAGE and draft_no is None:
        return None
    takes, draft_kind = probe(StructuredStoreProbe(draft_no))
    kind = draft_kind or KIND_OF_STAGE.get(stage_tag)
    if not takes or kind is None:
        return None
    logger.info("generic door refused for a %s — stage %r, draft %s", kind, stage_tag, draft_no)
    return structured_door_refusal(kind, draft_no)


__all__ = ["CREATE_SHAPES", "KIND_OF_STAGE", "MODIFY_SHAPES", "NOT_TAKEN", "StructuredStoreProbe",
           "require_structured_store", "structured_registration_doors", "structured_spec_of",
           "structured_stage_refusal"]
