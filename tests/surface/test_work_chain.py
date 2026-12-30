"""get_work_chain_omitting_bodies_in_context on a real store.

* the chain of one node and of two nodes that share an axis: the order, each text once, the nodes asked for last;
* a superseded and an older cited revision stand as their own items; a citation off the design stages keeps its number;
* the first call gives every body, the second none; a body search gave only the beginning of is given whole, a new
  revision is given, another caller has its own context; without a known session every body goes out and none is noted;
* a compaction empties what the context knows, between calls and between pieces; the pieces' counts add up;
* the refusals: off the work axis, not current, how many, neither argument, an altered and a late cursor.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, INTEGRATION, REFLECTION, STRUCTURE, SurfaceStage, before_the_body_cap
from test_upstream_report import add_revision, cite, parts

from lncontext.body.work_chain_reading import WorkChainReading
from lncontext.interface_text import REFUSAL_FIX_ARGUMENT, REFUSAL_START_OVER
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.delivered_bodies import DeliveredBodies, SuspendedEpochs
from lncontextservice.surface.work_chain import WorkChains


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _chain(stage: SurfaceStage, name: str = "하나", body_chars: int = 0) -> Dict[str, int]:
    found: Dict[str, int] = {}
    parent: Optional[int] = None
    with before_the_body_cap():
        for tag in (CONCEPT, STRUCTURE, BEHAVIOUR, IMPLEMENTATION):
            body = f"{name}의 {tag} 본문" + tag[0] * body_chars
            planted = stage.plant(f"{name}의 {tag}", tag, parent, body=body)
            assert planted["ok"], planted
            parent = int(planted["result"]["node_no"])
            found[tag] = parent
    return found


def _ask(stage: SurfaceStage, **payload: Any) -> Dict[str, Any]:
    answer = stage.read.get_work_chain_omitting_bodies_in_context(payload)
    assert answer["ok"], answer
    return answer["result"]


def _pieces(stage: SurfaceStage, node_nos: List[int], char_max: int) -> List[Dict[str, Any]]:
    pieces = [_ask(stage, node_nos=node_nos, char_max=char_max)]
    while "next_cursor_text" in pieces[-1]:
        pieces.append(_ask(stage, cursor_text=pieces[-1]["next_cursor_text"], char_max=char_max))
    return pieces


def _bodies(pieces: List[Dict[str, Any]]) -> Dict[Tuple[int, int], str]:
    joined: Dict[Tuple[int, int], str] = {}
    for piece in pieces:
        for item in piece["items"]:
            if item["body_state"] == "whole":
                key = (item["node_no"], item["revision_ordinal"])
                assert item["body_offset"] == len(joined.get(key, ""))
                joined[key] = joined.get(key, "") + item["body_text"]
    return joined


def _known(answer: Dict[str, Any]) -> List[int]:
    return [item["node_no"] for item in answer["items"] if item["body_state"] == "shown_this_lifetime"]


def _retire(stage: SurfaceStage, node_no: int, parent: int, implementation: int) -> int:
    """A successor of *node_no* under *parent*, on a reflection written for it before; the successor's number."""
    integration = stage.number_of("대체의 시험", INTEGRATION, implementation)
    reason = stage.number_of("대체의 까닭", REFLECTION, integration)
    successor = stage.number_of("후계", STRUCTURE, parent)
    body = stage.read.get_nodes({"node_nos": [node_no]})["result"]["entries"][0]["item"]["body_text"]
    answer = stage.write.supersede_node_by_newer_leaf({
        "node_no": node_no, "leaf_no": successor, "target_expected_body_text": body,
        "successor_expected_body_text": stage.body_of(successor), "reason_no": reason})
    assert answer["ok"], answer
    return successor


def _fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    return dict(answer["rejection"]["faults"][0])


def _compact(stage: SurfaceStage, at: float = 9_999_999_999.0) -> None:
    CompactionMark.beside(str(stage.assembly.database_path())).stamp(at)


# ---------------------------------------------------------------- the selection and the order


def test_the_chain_of_one_node_goes_from_the_decision_down_to_the_node(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    answer = _ask(stage, node_nos=[chain[IMPLEMENTATION]])
    assert [item["node_no"] for item in answer["items"]] == list(chain.values())
    assert answer["complete_flag"] is True and answer["item_count"] == answer["sent_count"] == 4
    concept = answer["items"][0]
    assert (concept["stage_tag"], concept["revision_ordinal"], concept["body_state"]) == (CONCEPT, 1, "whole")
    assert concept["body_text"] == f"하나의 {CONCEPT} 본문" and concept["current_parent_no"] == stage.generation()
    assert answer["items"][-1]["current_parent_no"] == chain[BEHAVIOUR]


def test_two_nodes_of_one_axis_stand_once_and_last_in_the_order_given(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    second = stage.number_of("둘째 동작", BEHAVIOUR, chain[STRUCTURE])
    stage.new_reading_context()
    answer = _ask(stage, node_nos=[second, chain[BEHAVIOUR]])
    assert [item["node_no"] for item in answer["items"]] == [chain[CONCEPT], chain[STRUCTURE], second, chain[BEHAVIOUR]]
    # One of the nodes asked for stands on the other's axis: it stays among the nodes asked for.
    assert [item["node_no"] for item in _ask(stage, node_nos=[chain[STRUCTURE], chain[BEHAVIOUR]])["items"]] == [
        chain[CONCEPT], chain[STRUCTURE], chain[BEHAVIOUR]]


def test_the_text_of_a_closing_node_comes_after_the_texts_it_stands_on(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    integration = stage.number_of("시험", INTEGRATION, chain[IMPLEMENTATION])
    reflection = stage.number_of("반성", REFLECTION, integration)
    stage.new_reading_context()
    answer = _ask(stage, node_nos=[reflection])
    assert [item["node_no"] for item in answer["items"]] == [chain[CONCEPT], chain[STRUCTURE], chain[BEHAVIOUR], reflection]


def test_citations_one_step_the_older_revision_the_superseded_and_what_is_outside(stage: SurfaceStage) -> None:
    ground = _chain(stage, "근거")
    chain = _chain(stage)
    citing = cite(stage, "인용한 구조", STRUCTURE, chain[CONCEPT], [ground[STRUCTURE], ground[IMPLEMENTATION]])
    add_revision(stage, ground[STRUCTURE], "modify", "고친 근거")
    behaviour = stage.number_of("인용 아래 동작", BEHAVIOUR, citing)
    stage.new_reading_context()
    answer = _ask(stage, node_nos=[behaviour])
    listed = [(item["node_no"], item["revision_ordinal"]) for item in answer["items"]]
    assert listed == [(chain[CONCEPT], 1), (ground[STRUCTURE], 1), (ground[STRUCTURE], 2), (citing, 1), (behaviour, 1)]
    outside = next(item for item in answer["items"] if item["node_no"] == citing)
    assert outside["cited_outside_scope_nos"] == [ground[IMPLEMENTATION]]
    successor = _retire(stage, ground[STRUCTURE], ground[CONCEPT], chain[IMPLEMENTATION])
    after = _ask(stage, node_nos=[behaviour])
    retired = [item for item in after["items"] if item["node_no"] == ground[STRUCTURE]]
    assert retired and all(item["successor_no"] == successor for item in retired)


# ---------------------------------------------------------------- what the context knows


def test_the_first_call_gives_every_body_and_the_second_none(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    first = _ask(stage, node_nos=[chain[BEHAVIOUR]])
    assert _known(first) == [] and (first["known_count"], first["sent_count"]) == (0, 3)
    second = _ask(stage, node_nos=[chain[BEHAVIOUR]])
    assert _known(second) == [chain[CONCEPT], chain[STRUCTURE], chain[BEHAVIOUR]]
    assert (second["known_count"], second["sent_count"], second["item_count"]) == (3, 0, 3)
    assert all("body_text" not in item and item["summary_text"] for item in second["items"])
    # The node below shares the axis: its axis goes out as numbers, itself with its body.
    below = _ask(stage, node_nos=[chain[IMPLEMENTATION]])
    assert _known(below) == [chain[CONCEPT], chain[STRUCTURE], chain[BEHAVIOUR]]
    assert _bodies([below]) == {(chain[IMPLEMENTATION], 1): f"하나의 {IMPLEMENTATION} 본문"}


def test_a_revision_search_cut_is_given_whole_and_a_new_revision_is_given(stage: SurfaceStage) -> None:
    chain = _chain(stage, body_chars=5000)
    stage.new_reading_context()
    ledger = stage.read._delivered  # noqa: SLF001 — the search's own record, made directly
    ledger.record(chain[CONCEPT], 1, whole=False)
    assert ledger.remembers(chain[CONCEPT], 1) and not ledger.remembers_whole(chain[CONCEPT], 1)
    answer = _ask(stage, node_nos=[chain[CONCEPT]])
    assert _known(answer) == [] and answer["items"][0]["body_text"].endswith("c" * 100)
    assert _known(_ask(stage, node_nos=[chain[CONCEPT]])) == [chain[CONCEPT]]
    add_revision(stage, chain[CONCEPT], "modify", "고친 본문")
    changed = _ask(stage, node_nos=[chain[CONCEPT]])
    assert _bodies([changed]) == {(chain[CONCEPT], 2): "고친 본문"}


def test_a_body_read_by_number_is_known_and_the_folding_of_the_search_does_not_change(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    stage.read.get_nodes({"node_nos": [chain[CONCEPT]]})
    assert _known(_ask(stage, node_nos=[chain[STRUCTURE]])) == [chain[CONCEPT]]
    ledger = stage.read._delivered  # noqa: SLF001 — what the search folds by is the subject
    assert not ledger.remembers(chain[STRUCTURE], 1), "a chain's text is read, not shown by a search"


def test_another_caller_has_its_own_context(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    ctx = parts(stage).read_ctx
    chains = {name: WorkChains(WorkChainReading(ctx), b"k", lambda: 0.0, 60.0, "store", DeliveredBodies())
              for name in ("one", "other")}
    assert chains["one"].first([chain[CONCEPT]], 20_000)["sent_count"] == 1
    assert chains["one"].first([chain[CONCEPT]], 20_000)["known_count"] == 1
    assert chains["other"].first([chain[CONCEPT]], 20_000)["sent_count"] == 1


def test_without_a_known_session_every_body_goes_out_and_none_is_noted(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    ledger = DeliveredBodies(SuspendedEpochs())
    ledger.refreshed()
    chains = WorkChains(WorkChainReading(parts(stage).read_ctx), b"k", lambda: 0.0, 60.0, "store", ledger)
    for _ in range(2):
        answer = chains.first([chain[BEHAVIOUR]], 20_000)
        assert (answer["known_count"], answer["sent_count"]) == (0, 3)


def test_a_compaction_gives_the_bodies_again_and_says_so(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    _ask(stage, node_nos=[chain[BEHAVIOUR]])
    _ask(stage, node_nos=[chain[BEHAVIOUR]])
    _compact(stage)
    answer = stage.read.get_work_chain_omitting_bodies_in_context({"node_nos": [chain[BEHAVIOUR]]})
    assert "context_epoch_cleared" in [one["kind_tag"] for one in answer.get("notices", ())]
    assert (answer["result"]["known_count"], answer["result"]["sent_count"]) == (0, 3)


# ---------------------------------------------------------------- the pieces


@pytest.mark.parametrize("char_max", [1000, 1500, 4000])
def test_the_pieces_are_the_chain_and_their_counts_add_up(stage: SurfaceStage, char_max: int) -> None:
    chain = _chain(stage, body_chars=700)
    extra = stage.number_of("둘째 동작", BEHAVIOUR, chain[STRUCTURE])
    stage.new_reading_context()
    stage.read.get_nodes({"node_nos": [chain[STRUCTURE]]})
    pieces = _pieces(stage, [chain[IMPLEMENTATION], extra], char_max)
    assert all(len(str(piece)) <= char_max * 2 for piece in pieces)
    assert sum(piece["known_count"] + piece["sent_count"] for piece in pieces) == pieces[0]["item_count"] == 5
    assert sum(piece["known_count"] for piece in pieces) == 1
    bodies = _bodies(pieces)
    assert set(bodies) == {(chain[one], 1) for one in (CONCEPT, BEHAVIOUR, IMPLEMENTATION)} | {(extra, 1)}
    assert bodies[(chain[CONCEPT], 1)] == f"하나의 {CONCEPT} 본문" + "c" * 700
    assert [piece["complete_flag"] for piece in pieces] == [False] * (len(pieces) - 1) + [True]
    # Every body that went out to its end is known now, also the ones cut over two pieces.
    assert _ask(stage, node_nos=[chain[IMPLEMENTATION], extra])["sent_count"] == 0


def test_a_body_not_read_to_its_end_is_not_known(stage: SurfaceStage) -> None:
    chain = _chain(stage, body_chars=700)
    stage.new_reading_context()
    first = _ask(stage, node_nos=[chain[IMPLEMENTATION]], char_max=1200)
    assert first["items"][-1]["continued_flag"] is True
    cut = first["items"][-1]["node_no"]
    again = _ask(stage, node_nos=[chain[IMPLEMENTATION]], char_max=20_000)
    assert cut not in _known(again) and cut in [key[0] for key in _bodies([again])]


def test_a_compaction_between_two_pieces_is_said_on_the_next(stage: SurfaceStage) -> None:
    chain = _chain(stage, body_chars=700)
    stage.new_reading_context()
    stage.read.get_nodes({"node_nos": [chain[CONCEPT]]})
    first = _ask(stage, node_nos=[chain[IMPLEMENTATION]], char_max=1200)
    assert _known(first) == [chain[CONCEPT]]
    _compact(stage)
    answer = stage.read.get_work_chain_omitting_bodies_in_context(
        {"cursor_text": first["next_cursor_text"], "char_max": 20_000})
    assert "context_epoch_cleared" in [one["kind_tag"] for one in answer.get("notices", ())]
    assert chain[CONCEPT] not in [item["node_no"] for item in answer["result"]["items"]], "asked again from the first call"
    assert _known(answer["result"]) == []


def test_a_closing_node_s_text_waits_for_its_axis_in_the_context(stage: SurfaceStage) -> None:
    chain = _chain(stage, body_chars=700)
    integration = stage.number_of("시험", INTEGRATION, chain[IMPLEMENTATION])
    reflection = stage.number_of("반성", REFLECTION, integration)
    stage.new_reading_context()
    pieces = [_ask(stage, node_nos=[reflection], char_max=1200)]
    while "next_cursor_text" in pieces[-1]:
        last_cursor = pieces[-1]["next_cursor_text"]
        pieces.append(_ask(stage, cursor_text=last_cursor, char_max=1200))
    assert pieces[-1]["complete_flag"] is True and (reflection, 1) in _bodies(pieces)
    _compact(stage)
    answer = stage.read.get_work_chain_omitting_bodies_in_context({"cursor_text": last_cursor, "char_max": 1200})
    held = next(item for item in answer["result"]["items"] if item["node_no"] == reflection)
    assert held["body_state"] == "axis_first" and "body_text" not in held
    assert answer["result"]["complete_flag"] is False
    assert [one["node_nos"] for one in answer["notices"] if one["kind_tag"] == "reflection_axis_first"] == [[reflection]]
    # Asked again from the first call, the axis goes out and the text after it.
    again = _pieces(stage, [reflection], 20_000)
    assert again[-1]["complete_flag"] is True and (reflection, 1) in _bodies(again)


# ---------------------------------------------------------------- the refusals


def test_the_refusals_give_nothing(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    ask = stage.read.get_work_chain_omitting_bodies_in_context
    off = _fault(ask({"node_nos": [chain[CONCEPT], stage.generation()]}))
    assert (off["code"], off["argument_name"], off["reason_tag"], off["node_no"]) == (
        REFUSAL_FIX_ARGUMENT, "node_nos", "not_work_stage", stage.generation())
    _retire(stage, chain[STRUCTURE], chain[CONCEPT], chain[IMPLEMENTATION])
    for number in (chain[STRUCTURE], 999_999):
        gone = _fault(ask({"node_nos": [number]}))
        assert (gone["argument_name"], gone["reason_tag"], gone["node_no"]) == ("node_nos", "node_not_current", number)
    for wrong in ([], [chain[CONCEPT], chain[CONCEPT]], list(range(1, 10))):
        assert _fault(ask({"node_nos": wrong}))["argument_name"] == "node_nos"
    assert _fault(ask({}))["argument_name"] == "node_nos"
    assert _fault(ask({"cursor_text": "nonsense.sig"}))["argument_name"] == "cursor_text"


def test_a_late_cursor_starts_over_and_one_of_another_lifetime_is_unknown(stage: SurfaceStage) -> None:
    chain = _chain(stage, body_chars=700)
    now = [0.0]
    ctx = parts(stage).read_ctx
    chains = WorkChains(WorkChainReading(ctx), b"k", lambda: now[0], 60.0, "store")
    cursor = chains.first([chain[IMPLEMENTATION]], 1200)["next_cursor_text"]
    from lncontextservice.surface.surface_rejection import SurfaceRejection

    other = WorkChains(WorkChainReading(ctx), b"k", lambda: now[0], 60.0, "store")
    with pytest.raises(SurfaceRejection) as unknown:
        other.next(cursor, 1200)
    assert unknown.value.refusal().case == "upstream_cursor_unknown_report"
    now[0] = 61.0
    with pytest.raises(SurfaceRejection) as late:
        chains.next(cursor, 1200)
    assert (late.value.refusal().case, late.value.code()) == ("report_expired", REFUSAL_START_OVER)


def test_a_role_is_not_asked_for(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.write.declare_roles({"role_names": []})
    assert _ask(stage, node_nos=[chain[CONCEPT]])["item_count"] == 1
