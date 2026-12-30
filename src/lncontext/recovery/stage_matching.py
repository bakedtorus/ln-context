"""StageMatching — 원본의 stage 를 대상의 정의에 맞춘다.

같음은 식별자로 가린다. 같은 식별자이고 뜻(chain·전이·성격·재귀)이 같으면 이름이 달라도 같은 stage 다. 뜻이 다르면 그
stage 를 쓰는 묶음이 보류되고, 다른 칸이 두 쪽의 이름으로 선다. 대상에 없는 chain 이 통째로 원본에 있으면 대상의 정의에
더해진다. 추측하지 않는 것은 둘이고 사람의 답을 기다린다: 식별자 꼴이 아닌 글자(옛 백업의 stage), 대상의 다른 stage 가
이미 쓴 이름.

답 하나는 대상의 stage 이름(그 stage 로 잇는다)이거나 ``new:<이름>``(그 이름의 새 stage)이다. 식별자가 있는 stage 는
다른 stage 로 잇지 않는다 — 서로 다른 stage 의 합치기는 이 모듈의 일이 아니다.

순수 모듈이다: 저장소도 파일도 모르고, 정의 둘과 글자와 답을 명시 인자로 받는다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from lncontext.body.retirement import Retirement
from lncontext.body.stage_chains import chains_of
from lncontext.body.stage_definition import (
    CustomText,
    StageDefinition,
    StageDefinitionError,
    StageRecord,
    check_stage_name,
    is_stage_id,
    new_stage_id,
)
from lncontext.body.stage_definition_change import FormerNames, change_faults, difference, unwritten_stages

logger = logging.getLogger(__name__)

NEW_STAGE_PREFIX = "new:"
# *nestings* 에서 뿌리를 부르는 글자 — stage 의 이름이 될 수 없다.
ROOT_WORD = ""
_PLACEHOLDER = re.compile(r"\{(stg_[0-9a-z]{10})\}")

QUESTION_WORD = "stage_word_unknown"
QUESTION_NAME_TAKEN = "stage_name_taken"
QUESTION_FAULT = "definition_fault"

# 뜻이 다른 칸의 이름 — 묶음의 보류가 싣는다.
FIELD_CHAIN = "chain"
FIELD_TRANSITIONS = "transitions"
FIELD_KIND = "kind"
FIELD_RECURSION = "recursion"
FIELD_CHAIN_PARTLY_HERE = "chain_partly_in_this_store"
FIELD_NOT_DEFINED = "not_defined_in_the_source"


@dataclass(frozen=True)
class StageAnswer:
    """사람의 답 하나 — 원본의 이름, 그것이 가리키는 식별자, 새로 들어올 때의 이름(잇기면 ``None``)."""

    source_word: str
    stage_id: str
    entry_name: Optional[str] = None


@dataclass(frozen=True)
class StageDifference:
    """같은 식별자인데 뜻이 다른 stage 하나 — 두 쪽의 이름과 다른 칸."""

    source_name: str
    target_name: Optional[str]
    fields: Tuple[Mapping[str, Any], ...]

    def as_dict(self) -> Dict[str, Any]:
        row: Dict[str, Any] = {"source_name_text": self.source_name, "fields": [dict(one) for one in self.fields]}
        if self.target_name is not None:
            row["stage_name"] = self.target_name
        return row


@dataclass(frozen=True)
class StageQuestion:
    """사람의 답을 기다리는 것 하나."""

    kind: str
    source_names: Tuple[str, ...]
    detail: str

    def as_dict(self) -> Dict[str, Any]:
        return {"kind_tag": self.kind, "source_names": list(self.source_names), "detail": self.detail}


@dataclass(frozen=True)
class StageMatch:
    """맞춤 하나 — 글자의 식별자, 뜻이 다른 stage, 열린 물음, 더해진 뒤의 정의."""

    definition: StageDefinition
    base_revision_no: int
    ids_by_word: Mapping[str, str] = field(default_factory=dict)
    differing: Mapping[str, StageDifference] = field(default_factory=dict)
    questions: Tuple[StageQuestion, ...] = ()
    change: Mapping[str, Any] = field(default_factory=dict)
    # 대상의 지금 정의에 없는 식별자의 이름 — 응답이 식별자 대신 적는다.
    entering_names: Mapping[str, str] = field(default_factory=dict)

    def adds(self) -> bool:
        return bool(self.change)


class AnswerRefused(Exception):
    """답 하나를 받지 않는다 — 어느 이름의 무엇이 왜."""

    def __init__(self, expected: Sequence[str], actual: str, detail: str) -> None:
        super().__init__(detail)
        self.expected = tuple(expected)
        self.actual = actual
        self.detail = detail


# ---------------------------------------------------------------- 맞춤


def match_stages(
    *,
    used: Iterable[str],
    nestings: Iterable[Tuple[str, str]],
    source: Optional[StageDefinition],
    target: StageDefinition,
    former: FormerNames,
    base_revision_no: int,
    answers: Mapping[str, StageAnswer],
) -> StageMatch:
    """*used* 는 범위가 쓰는 stage(식별자 또는 옛 글자), *nestings* 는 원본에서 본 (부모, 자식) 쌍이다."""
    ordered = sorted(set(used))
    words = [one for one in ordered if not is_stage_id(one)]
    ids_by_word = {word: answers[word].stage_id for word in words if word in answers}
    questions: List[StageQuestion] = []
    open_words = [word for word in words if word not in ids_by_word]
    if open_words:
        questions.append(StageQuestion(
            QUESTION_WORD, tuple(open_words),
            "the source names these stages by words that carry no identity; answer each with the name of a stage of "
            f"this store, or {NEW_STAGE_PREFIX}<name> for a new one",
        ))
    differing, entering = _identified([one for one in ordered if is_stage_id(one)], source, target)
    fresh = {
        word: answers[word] for word in words
        if word in answers and answers[word].entry_name is not None and target.stage(answers[word].stage_id) is None
    }
    coming = _entering_names(source, entering, fresh, answers)
    taken = _taken(coming, target, former)
    if taken:
        questions.append(StageQuestion(
            QUESTION_NAME_TAKEN, taken,
            f"another stage of this store has or had this name; answer each with {NEW_STAGE_PREFIX}<another name>",
        ))
    if taken or not coming:
        return StageMatch(target, base_revision_no, ids_by_word, differing, tuple(questions), {}, coming)
    after = _with_chains(target, source, entering, coming) if source is not None and entering else target
    if fresh:
        after = _with_words(after, fresh, nestings)
    standing = change_faults(target, target, former)
    questions.extend(
        StageQuestion(QUESTION_FAULT, one.names, f"{one.kind}: {one.detail}")
        for one in change_faults(target, after, former, frozenset(coming)) if one not in standing
    )
    return StageMatch(
        after, base_revision_no, ids_by_word, differing, tuple(questions), _change(target, after), coming,
    )


def _change(target: StageDefinition, after: StageDefinition) -> Dict[str, Any]:
    """미리 보기와 같은 꼴의 차이 — 어느 역할도 쓰지 않는 stage 가 함께 선다(역할은 원본에서 오지 않는다)."""
    unwritten = list(unwritten_stages(after))
    found = difference(target, after)
    return {**found, "unwritten_stages": unwritten} if unwritten else found


def _entering_names(
    source: Optional[StageDefinition], entering: Sequence[Tuple[str, ...]], fresh: Mapping[str, StageAnswer],
    answers: Mapping[str, StageAnswer],
) -> Dict[str, str]:
    """들어올 stage 의 식별자 → 들어올 이름 — 사람이 정한 이름이 먼저이고, 없으면 원본의 이름이다."""
    chosen = {one.stage_id: one.entry_name for one in answers.values() if one.entry_name is not None}
    coming: Dict[str, str] = {}
    if source is not None:
        for chain in entering:
            coming.update({one: chosen.get(one) or _name(source, one) for one in chain})
    coming.update({one.stage_id: str(one.entry_name) for one in fresh.values()})
    return coming


def _taken(coming: Mapping[str, str], target: StageDefinition, former: FormerNames) -> Tuple[str, ...]:
    """들어올 이름 가운데 대상의 다른 stage 가 지금 쓰거나 전에 썼거나, 들어올 것끼리 겹치는 이름."""
    here = {name: one for one, name in target.names_by_stage_id().items()}
    names = list(coming.values())
    return tuple(sorted({
        name for one, name in coming.items()
        if here.get(name, one) != one or former.stages.get(name, one) != one or names.count(name) > 1
    }))


def _identified(
    ids: Sequence[str], source: Optional[StageDefinition], target: StageDefinition,
) -> Tuple[Dict[str, StageDifference], Tuple[Tuple[str, ...], ...]]:
    """식별자를 가진 것들 — 뜻이 다른 것과, 통째로 들어올 chain."""
    differing: Dict[str, StageDifference] = {}
    entering: List[Tuple[str, ...]] = []
    chains = {} if source is None else _chain_by_id(source)
    here = set(target.stage_ids())
    for one in ids:
        if source is None or one not in chains:
            known = target.stage(one)
            differing[one] = StageDifference(
                "(unknown)" if known is None else known.name, None if known is None else known.name,
                ({"field_name": FIELD_NOT_DEFINED},),
            )
            continue
        chain = chains[one]
        if one in here:
            fields = _meaning_differences(one, source, target)
            if fields:
                differing[one] = StageDifference(_name(source, one), _name(target, one), fields)
        elif here.intersection(chain):
            differing[one] = StageDifference(_name(source, one), None, ({
                "field_name": FIELD_CHAIN_PARTLY_HERE,
                "source": _names(source, chain), "target": _names(target, [each for each in chain if each in here]),
            },))
        elif chain not in entering:
            entering.append(chain)
    return differing, tuple(entering)


def _chain_by_id(definition: StageDefinition) -> Dict[str, Tuple[str, ...]]:
    return {
        one: chain
        for chain in chains_of(definition.stage_ids(), definition.transitions) for one in chain
    }


def _meaning_differences(
    one: str, source: StageDefinition, target: StageDefinition,
) -> Tuple[Mapping[str, Any], ...]:
    """뜻의 네 칸 가운데 다른 것 — 값은 두 쪽의 이름이다."""
    there, here = source.stage(one), target.stage(one)
    assert there is not None and here is not None
    found: List[Mapping[str, Any]] = []
    chain_there, chain_here = _chain_by_id(source)[one], _chain_by_id(target)[one]
    if set(chain_there) != set(chain_here):
        found.append({"field_name": FIELD_CHAIN, "source": _names(source, chain_there), "target": _names(target, chain_here)})
    if set(source.transitions[one]) != set(target.transitions[one]):
        found.append({
            "field_name": FIELD_TRANSITIONS, "source": _names(source, source.transitions[one]),
            "target": _names(target, target.transitions[one]),
        })
    if there.kind != here.kind:
        found.append({"field_name": FIELD_KIND, "source": there.kind, "target": here.kind})
    if there.recursive != here.recursive:
        found.append({"field_name": FIELD_RECURSION, "source": there.recursive, "target": here.recursive})
    return tuple(found)


def _name(definition: StageDefinition, one: str) -> str:
    return definition.names_by_stage_id()[one]


def _names(definition: StageDefinition, ids: Iterable[str]) -> List[str]:
    return [_name(definition, one) for one in ids]


# ---------------------------------------------------------------- 더하기


def _with_chains(
    base: StageDefinition, source: StageDefinition, chains: Sequence[Tuple[str, ...]], names: Mapping[str, str],
) -> StageDefinition:
    """원본의 chain 을 통째로 더한 정의 — 성격·전이·재귀·신뢰 수준·물러남이 함께 온다. 역할은 오지 않는다."""
    coming: Set[str] = {one for chain in chains for one in chain}
    known = set(base.stage_ids()) | coming
    records = tuple(
        replace(one, name=names[one.stage_id], retirement=_retirement(one, known))
        for one in source.stages if one.stage_id in coming
    )
    transitions: Dict[str, Tuple[str, ...]] = dict(base.transitions)
    transitions.update({one: tuple(source.transitions[one]) for one in coming})
    transitions[base.root_id()] = (*base.transitions[base.root_id()], *(
        one for one in source.transitions[source.root_id()] if one in coming
    ))
    texts: Dict[str, CustomText] = dict(base.custom_texts)
    for one, text in source.custom_texts.items():
        if one not in coming:
            continue
        if set(_PLACEHOLDER.findall(text.text)) - known:
            logger.warning(
                "the text of stage %r of the source names a stage this store has not; the stage enters without it",
                _name(source, one),
            )
            continue
        texts[one] = text
    return replace(base, stages=(*base.stages, *records), transitions=transitions, custom_texts=texts)


def _retirement(one: StageRecord, known: Set[str]) -> Optional[Retirement]:
    """물러남의 근거 번호는 원본의 번호라 비우고, 갈 stage 는 이 저장소에 있을 때만 남는다."""
    if one.retirement is None:
        return None
    goes_to = one.retirement.goes_to
    return Retirement(None, goes_to if goes_to in known else None)


def _with_words(
    base: StageDefinition, fresh: Mapping[str, StageAnswer], nestings: Iterable[Tuple[str, str]],
) -> StageDefinition:
    """옛 글자의 새 stage — 전이는 원본에서 본 부모와 자식의 쌍이다. 뿌리의 자식이면 뿌리 아래 선다."""
    ids = {word: answer.stage_id for word, answer in fresh.items()}
    children: Dict[str, List[str]] = {one: [] for one in ids.values()}
    entries: List[str] = []
    for parent, child in sorted(set(nestings)):
        if child not in ids:
            continue
        if parent in ids:
            children[ids[parent]].append(ids[child])
        elif parent == ROOT_WORD and ids[child] not in entries:
            entries.append(ids[child])
    records = tuple(
        StageRecord(one.stage_id, str(one.entry_name), recursive=one.stage_id in children[one.stage_id])
        for one in fresh.values()
    )
    transitions: Dict[str, Tuple[str, ...]] = dict(base.transitions)
    transitions.update({one: tuple(listed) for one, listed in children.items()})
    transitions[base.root_id()] = (*base.transitions[base.root_id()], *entries)
    return replace(base, stages=(*base.stages, *records), transitions=transitions)


# ---------------------------------------------------------------- 답


def read_answers(
    given: Mapping[str, str],
    *,
    words: Iterable[str],
    source: Optional[StageDefinition],
    target: StageDefinition,
    standing: Mapping[str, StageAnswer],
) -> Tuple[StageAnswer, ...]:
    """받은 답 전부를 값으로 — 하나라도 틀리면 아무것도 받지 않고 :class:`AnswerRefused` 다.

    열쇠는 범위가 쓰는 옛 글자나, 대상에 없는 원본 stage 의 이름이다.
    """
    open_words = sorted({one for one in words if not is_stage_id(one)})
    here = {name: one for one, name in target.names_by_stage_id().items() if one != target.root_id()}
    strangers = {} if source is None else {
        one.name: one.stage_id for one in source.stages[1:] if target.stage(one.stage_id) is None
    }
    read: List[StageAnswer] = []
    for word, value in given.items():
        if word not in open_words and word not in strangers:
            raise AnswerRefused((*open_words, *sorted(strangers)), word, "no stage of the scope has this name to answer")
        if value.startswith(NEW_STAGE_PREFIX):
            name = value[len(NEW_STAGE_PREFIX):]
            _checked_name(name, value)
            before = standing.get(word)
            made = strangers.get(word) if word not in open_words else (
                before.stage_id if before is not None and before.entry_name is not None else new_stage_id()
            )
            read.append(StageAnswer(word, str(made), name))
            continue
        if word not in open_words:
            raise AnswerRefused(
                (f"{NEW_STAGE_PREFIX}<name>",), value,
                "this stage has an identity of its own, so it enters as itself; stages are not merged into one another",
            )
        if value not in here:
            raise AnswerRefused((*sorted(here), f"{NEW_STAGE_PREFIX}<name>"), value, "no stage of this store has this name")
        read.append(StageAnswer(word, here[value]))
    return tuple(read)


def _checked_name(name: str, value: str) -> None:
    try:
        check_stage_name(name)
    except StageDefinitionError as wrong:
        raise AnswerRefused((f"{NEW_STAGE_PREFIX}<name>",), value, str(wrong)) from wrong


__all__ = [
    "AnswerRefused",
    "NEW_STAGE_PREFIX",
    "QUESTION_FAULT",
    "QUESTION_NAME_TAKEN",
    "QUESTION_WORD",
    "ROOT_WORD",
    "StageAnswer",
    "StageDifference",
    "StageMatch",
    "StageQuestion",
    "match_stages",
    "read_answers",
]
