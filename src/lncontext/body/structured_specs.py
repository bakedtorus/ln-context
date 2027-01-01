"""The structured specs of a noun and of a concept.

A noun names one term with its definition; singular and plural are separate nodes and a plural may point at its
singular noun. A concept states one verb of one or more subject nouns, of zero or more object nouns (an intransitive
verb has none), each part with qualifying conditions, a reason in prose that must be written, and premises as
sentences or as existing nodes. A spec is checked when it is made, has one canonical JSON text, and renders the node's
summary and body the same way every time. Making a concept spec keeps reading every stored row, old ones too; what a
new write may not say any more is judged apart, by :meth:`ConceptSpec.validate_for_write`.

Pure leaf: the standard library only, and nothing of lncontext imports back into a spec's rules.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

KIND_NOUN = "noun"
KIND_CONCEPT = "concept"
SPEC_KINDS = (KIND_NOUN, KIND_CONCEPT)
NUMBER_SINGULAR = "singular"
NUMBER_PLURAL = "plural"
NUMBER_TAGS = (NUMBER_SINGULAR, NUMBER_PLURAL)
# What the verb of a newly written concept may hold: one word, in whatever language it is written.
CONCEPT_VERB_MAX_CHARS = 30
# The Unicode categories no character of it may have (punctuation, symbols, control and format, separators), but for
# the hyphen of a word like «pre-sign»; the Korean araea is a letter to Unicode and is written as a middle dot.
_VERB_FORBIDDEN_CATEGORIES = ("P", "S", "C", "Z")
_VERB_HYPHEN = "-"
_ARAEA = "\u318d"


class StructuredSpecError(ValueError):
    """A spec that cannot stand — the message names the field and what it held, and :attr:`argument_name` the field
    (without a list index), so a door can name the argument to fix."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.argument_name = message.split(" ", 1)[0].split("[", 1)[0]


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StructuredSpecError(f"{name} must be non-blank text, not {value!r}")
    return value


def _optional_text(name: str, value: Any) -> Optional[str]:
    return None if value is None else _text(name, value)


def _texts(name: str, values: Any) -> Tuple[str, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise StructuredSpecError(f"{name} must be a list of texts, not {values!r}")
    return tuple(_text(f"{name}[{index}]", one) for index, one in enumerate(values))


def _number(name: str, value: Any) -> int:
    if type(value) is not int or value < 1:
        raise StructuredSpecError(f"{name} must be a positive node number, not {value!r}")
    return value


def _numbers(name: str, values: Any, *, at_least: int = 0) -> Tuple[int, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise StructuredSpecError(f"{name} must be a list of node numbers, not {values!r}")
    numbers = tuple(_number(f"{name}[{index}]", one) for index, one in enumerate(values))
    if len(set(numbers)) != len(numbers):
        raise StructuredSpecError(f"{name} names a node twice: {list(numbers)}")
    if len(numbers) < at_least:
        raise StructuredSpecError(f"{name} needs at least {at_least} node number(s), not {list(numbers)}")
    return numbers


def _canonical(document: Mapping[str, Any]) -> str:
    return json.dumps(document, sort_keys=True, ensure_ascii=False)


def _document(text: str, kind: str) -> Dict[str, Any]:
    try:
        document = json.loads(text)
    except (TypeError, ValueError) as wrong:
        raise StructuredSpecError(f"the {kind} spec is no JSON text: {wrong}") from wrong
    if not isinstance(document, dict):
        raise StructuredSpecError(f"the {kind} spec must be a JSON object, not {document!r}")
    return document


@dataclass(frozen=True)
class NounSpec:
    """One term and its definition; a plural may name its singular noun."""

    term_text: str
    number_tag: str
    definition_text: str
    singular_noun_no: Optional[int] = None

    def __post_init__(self) -> None:
        _text("term_text", self.term_text)
        _text("definition_text", self.definition_text)
        if self.number_tag not in NUMBER_TAGS:
            raise StructuredSpecError(f"number_tag must be one of {list(NUMBER_TAGS)}, not {self.number_tag!r}")
        if self.number_tag == NUMBER_SINGULAR and self.singular_noun_no is not None:
            raise StructuredSpecError(
                f"singular_noun_no must be absent on a singular noun, not {self.singular_noun_no!r}")
        if self.singular_noun_no is not None:
            _number("singular_noun_no", self.singular_noun_no)

    def to_dict(self) -> Dict[str, Any]:
        return {"term_text": self.term_text, "number_tag": self.number_tag, "definition_text": self.definition_text,
                "singular_noun_no": self.singular_noun_no}

    def to_json(self) -> str:
        return _canonical(self.to_dict())

    @classmethod
    def from_json(cls, text: str) -> "NounSpec":
        document = _document(text, KIND_NOUN)
        unknown = set(document) - {"term_text", "number_tag", "definition_text", "singular_noun_no"}
        if unknown:
            raise StructuredSpecError(f"the noun spec has unknown fields {sorted(unknown)}")
        return cls(document.get("term_text"), document.get("number_tag"),  # type: ignore[arg-type]
                   document.get("definition_text"), document.get("singular_noun_no"))  # type: ignore[arg-type]

    def render_summary(self) -> str:
        return f"{self.term_text} ({self.number_tag})"

    def render_body(self) -> str:
        lines = [f"Term: {self.term_text}", f"Number: {self.number_tag}", f"Definition: {self.definition_text}"]
        if self.singular_noun_no is not None:
            lines.append(f"Singular: [{self.singular_noun_no}]")
        return "\n".join(lines)


_CONCEPT_FIELDS = ("subject_noun_nos", "object_noun_nos", "verb_text", "reason_text", "subject_qualifier_texts",
                   "object_qualifier_texts", "verb_qualifier_texts", "reason_node_nos", "assumption_texts",
                   "assumption_node_nos", "source_text")


@dataclass(frozen=True)
class ConceptSpec:
    """One verb of one or more subject nouns and zero or more object nouns, with its reason and its premises."""

    subject_noun_nos: Tuple[int, ...]
    object_noun_nos: Tuple[int, ...]
    verb_text: str
    reason_text: str
    subject_qualifier_texts: Tuple[str, ...] = field(default=())
    object_qualifier_texts: Tuple[str, ...] = field(default=())
    verb_qualifier_texts: Tuple[str, ...] = field(default=())
    reason_node_nos: Tuple[int, ...] = field(default=())
    assumption_texts: Tuple[str, ...] = field(default=())
    assumption_node_nos: Tuple[int, ...] = field(default=())
    source_text: Optional[str] = None

    def __post_init__(self) -> None:
        set_ = object.__setattr__
        set_(self, "subject_noun_nos", _numbers("subject_noun_nos", self.subject_noun_nos, at_least=1))
        set_(self, "object_noun_nos", _numbers("object_noun_nos", self.object_noun_nos))
        _text("verb_text", self.verb_text)
        _text("reason_text", self.reason_text)
        for name in ("subject_qualifier_texts", "object_qualifier_texts", "verb_qualifier_texts", "assumption_texts"):
            set_(self, name, _texts(name, getattr(self, name)))
        for name in ("reason_node_nos", "assumption_node_nos"):
            set_(self, name, _numbers(name, getattr(self, name)))
        _optional_text("source_text", self.source_text)

    def validate_for_write(self) -> None:
        """Refuse what a new write may not say — a stored row is never judged by this.

        The source is required and the verb is a single word; premises may be sentences, nodes or both.
        """
        if self.source_text is None:
            raise StructuredSpecError("source_text is required on new concept writes")
        _check_single_word_verb(self.verb_text)

    def to_dict(self) -> Dict[str, Any]:
        return {name: list(value) if isinstance(value, tuple) else value
                for name, value in ((one, getattr(self, one)) for one in _CONCEPT_FIELDS)}

    def to_json(self) -> str:
        return _canonical(self.to_dict())

    @classmethod
    def from_json(cls, text: str) -> "ConceptSpec":
        document = _document(text, KIND_CONCEPT)
        unknown = set(document) - set(_CONCEPT_FIELDS)
        if unknown:
            raise StructuredSpecError(f"the concept spec has unknown fields {sorted(unknown)}")
        listed = {name: document.get(name, []) for name in _CONCEPT_FIELDS if name not in
                  ("verb_text", "reason_text", "source_text")}
        return cls(verb_text=document.get("verb_text"),  # type: ignore[arg-type]
                   reason_text=document.get("reason_text"),  # type: ignore[arg-type]
                   source_text=document.get("source_text"), **listed)

    def render_summary(self, noun_names: Mapping[int, str]) -> str:
        """«subjects verb objects» — a noun without a name in *noun_names* is its number."""
        parts = [_names(self.subject_noun_nos, noun_names), self.verb_text]
        if self.object_noun_nos:
            parts.append(_names(self.object_noun_nos, noun_names))
        return " ".join(parts)

    def render_body(self, noun_names: Mapping[int, str]) -> str:
        lines = [f"Subject: {_listed(self.subject_noun_nos, noun_names)}"]
        lines += [f"Subject condition: {one}" for one in self.subject_qualifier_texts]
        lines.append(f"Verb: {self.verb_text}")
        lines += [f"Verb condition: {one}" for one in self.verb_qualifier_texts]
        if self.object_noun_nos:
            lines.append(f"Object: {_listed(self.object_noun_nos, noun_names)}")
        lines += [f"Object condition: {one}" for one in self.object_qualifier_texts]
        lines.append(f"Reason: {self.reason_text}")
        if self.reason_node_nos:
            lines.append("Reason nodes: " + ", ".join(f"[{one}]" for one in self.reason_node_nos))
        lines += [f"Assumption: {one}" for one in self.assumption_texts]
        if self.assumption_node_nos:
            lines.append("Assumption nodes: " + ", ".join(f"[{one}]" for one in self.assumption_node_nos))
        if self.source_text is not None:
            lines.append(f"Source: {self.source_text}")
        return "\n".join(lines)


def _check_single_word_verb(verb_text: str) -> None:
    """One short word without punctuation, judged composed (NFC) so a decomposed syllable counts as one character.

    Blanks around the word are refused like those inside it: the spec keeps the text as it was sent.
    """
    verb = unicodedata.normalize("NFC", verb_text)
    if len(verb) > CONCEPT_VERB_MAX_CHARS:
        raise StructuredSpecError(
            f"verb_text must be one short verb (at most {CONCEPT_VERB_MAX_CHARS} characters), not {len(verb)}")
    if any(ch.isspace() for ch in verb):
        raise StructuredSpecError(
            "verb_text must be a single word with no spaces; put qualifiers in verb_qualifier_texts")
    if any(_separates(ch) for ch in verb):
        raise StructuredSpecError("verb_text must be one plain verb without punctuation or clause separators")


def _separates(ch: str) -> bool:
    """Whether *ch* is punctuation or any other mark that could join two words into one."""
    return ch != _VERB_HYPHEN and (unicodedata.category(ch)[0] in _VERB_FORBIDDEN_CATEGORIES or ch == _ARAEA)


def _name(number: int, noun_names: Mapping[int, str]) -> str:
    return noun_names.get(number) or f"[{number}]"


def _names(numbers: Tuple[int, ...], noun_names: Mapping[int, str]) -> str:
    return ", ".join(_name(one, noun_names) for one in numbers)


def _listed(numbers: Tuple[int, ...], noun_names: Mapping[int, str]) -> str:
    return ", ".join(f"{_name(one, noun_names)} [{one}]" for one in numbers)


def spec_of(kind_tag: str, spec_json: str) -> "NounSpec | ConceptSpec":
    """The spec a stored row holds — an unknown kind is :class:`StructuredSpecError`."""
    if kind_tag == KIND_NOUN:
        return NounSpec.from_json(spec_json)
    if kind_tag == KIND_CONCEPT:
        return ConceptSpec.from_json(spec_json)
    raise StructuredSpecError(f"kind_tag must be one of {list(SPEC_KINDS)}, not {kind_tag!r}")


__all__ = ["CONCEPT_VERB_MAX_CHARS", "KIND_CONCEPT", "KIND_NOUN", "NUMBER_PLURAL", "NUMBER_SINGULAR",
           "NUMBER_TAGS", "SPEC_KINDS", "ConceptSpec", "NounSpec", "StructuredSpecError", "spec_of"]
