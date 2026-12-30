"""이름의 입구와 출구 — 문이 식별자를 주고받지 않는다."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

import pytest

from lncontext.body.stage_id import StageId
from lncontextservice.surface.stage_name_doors import STAGE_ARGUMENTS, StageNameDoors
from lncontextservice.surface.stage_names import NameTable, StageNames

# The answers here carry an id inside a body on purpose.
pytestmark = pytest.mark.ids_in_text

CONCEPT, NOTE = "stg_0000000001", "stg_0000000002"
NAMES = StageNames(NameTable({CONCEPT: "concept", NOTE: "memo"}, former={"note": NOTE, "idea": "stg_0000000009"}))


class _Surface:
    """부른 요청을 적고 식별자가 든 봉투를 답하는 표면."""

    def __init__(self) -> None:
        self.calls: List[Mapping[str, Any]] = []
        self.plain = 7

    def _answer(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        self.calls.append(payload)
        return {
            "ok": True,
            "result": {
                "stage_tag": StageId(CONCEPT), "by_stage": {StageId(NOTE): 2},
                "rows": [{"next": (StageId(NOTE),)}], "body_text": f"the id is {CONCEPT}", "node_no": 3,
            },
        }

    create_draft = modify_and_commit_draft = modify_and_commit_draft_as_verdict = _answer
    move_leaf_to_other_stage = retrieve_nodes = get_subtree = declare_roles = get_nodes = _answer

    def work_ledger_doors(self) -> "_Surface":
        return self

    def accepts_writes(self) -> bool:
        return True


@pytest.fixture
def surface() -> _Surface:
    return _Surface()


@pytest.fixture
def doors(surface: _Surface) -> Any:
    return StageNameDoors(surface, lambda: NAMES)


def _sent(door: str, name: str) -> Dict[str, Any]:
    argument = STAGE_ARGUMENTS[door]
    return {argument: [name] if argument == "stage_names" else name, "parent_no": 1}


def test_the_six_doors_that_take_a_stage() -> None:
    assert sorted(STAGE_ARGUMENTS) == [
        "create_draft", "get_subtree", "modify_and_commit_draft",
        "modify_and_commit_draft_as_verdict", "move_leaf_to_other_stage", "retrieve_nodes",
    ]


@pytest.mark.parametrize("door", sorted(STAGE_ARGUMENTS))
def test_a_name_goes_in_as_its_id_and_ids_come_out_as_names(door: str, doors: Any, surface: _Surface) -> None:
    answer = getattr(doors, door)(_sent(door, "memo"))
    sent = surface.calls[0][STAGE_ARGUMENTS[door]]
    assert (sent if isinstance(sent, str) else sent[0]) == NOTE
    assert surface.calls[0]["parent_no"] == 1
    assert answer["result"] == {
        "stage_tag": "concept", "by_stage": {"memo": 2}, "rows": [{"next": ("memo",)}],
        "body_text": f"the id is {CONCEPT}", "node_no": 3,
    }


@pytest.mark.parametrize("door", sorted(STAGE_ARGUMENTS))
@pytest.mark.parametrize(
    "given, expected, saying",
    [
        (NOTE, ["concept", "memo"], "form of a stage id"),
        ("note", ["memo"], "earlier name"),
        ("idea", ["concept", "memo"], "not the name of a stage"),  # its stage is no longer in the definition
        ("nothing", ["concept", "memo"], "not the name of a stage"),
    ],
)
def test_what_is_not_a_name_now_is_refused_and_nothing_is_called(
    door: str, given: str, expected: List[str], saying: str, doors: Any, surface: _Surface
) -> None:
    answer = getattr(doors, door)(_sent(door, given))
    assert answer["ok"] is False and surface.calls == []
    fault = answer["rejection"]["faults"][0]
    assert answer["rejection"]["tool"] == door
    assert fault["code"] == "FIX_ARGUMENT" and fault["argument_name"] == STAGE_ARGUMENTS[door]
    assert fault["expected"] == expected and saying in fault["manual_text"]
    assert fault["actual"] == ([given] if STAGE_ARGUMENTS[door] == "stage_names" else given)
    # The name the refusal gives is taken.
    assert getattr(doors, door)(_sent(door, fault["expected"][-1]))["ok"] is True


def test_one_wrong_name_among_several_refuses_the_whole_call(doors: Any, surface: _Surface) -> None:
    answer = doors.retrieve_nodes({"query_text": "x", "stage_names": ["memo", "nothing"]})
    assert answer["rejection"]["faults"][0]["actual"] == ["nothing"]
    assert surface.calls == []


@pytest.mark.parametrize("value", [3, None, "", "  ", [1], {"a": 1}])
def test_a_value_of_the_wrong_kind_is_left_to_the_shape(value: Any, doors: Any, surface: _Surface) -> None:
    doors.create_draft({"stage_name": value})
    assert surface.calls == [{"stage_name": value}]


def test_a_door_that_takes_no_stage_is_only_named_on_the_way_out(doors: Any, surface: _Surface) -> None:
    assert doors.get_nodes({"node_nos": [1]})["result"]["stage_tag"] == "concept"
    assert surface.calls == [{"node_nos": [1]}]


def test_inner_doors_and_plain_answers_pass_through(doors: Any) -> None:
    assert doors.work_ledger_doors().get_nodes({})["result"]["stage_tag"] == "concept"
    assert doors.accepts_writes() is True
    assert doors.plain == 7


def test_one_call_uses_one_reading_of_the_names(surface: _Surface) -> None:
    readings: List[int] = []

    def names() -> StageNames:
        readings.append(1)
        return NAMES

    StageNameDoors(surface, names).create_draft({"stage_name": "memo"})
    assert len(readings) == 1
