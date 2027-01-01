"""``get_nodes`` carries the current revision's structured spec as ``noun_spec`` or ``concept_spec``.

The spec rows are laid inside the test straight into the store (the doors that write them are the next drop's), for
the current revision of a noun and of a concept; a node without a row, and a node whose row is for an older revision,
carry no spec field.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import CONCEPT, SurfaceStage

from lncontext.body.schema import ROOT_ITEM_NO, STRUCTURED_SPEC_TABLE
from lncontext.body.structured_specs import KIND_CONCEPT, NUMBER_SINGULAR, ConceptSpec, NounSpec, StructuredSpecError

NOUN = NounSpec("사용자", NUMBER_SINGULAR, "가입한 사람 하나")


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "specs.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _lay(stage: SurfaceStage, node_no: int, kind: str, spec_json: str, *, older: bool = False) -> None:
    path = stage.assembly.database_path()
    assert path is not None
    connection = sqlite3.connect(path)
    try:
        with connection:
            (ordinal,) = connection.execute("SELECT MAX(ordinal) FROM item_revision WHERE item_no = ?",
                                            (node_no,)).fetchone()
            connection.execute(f"INSERT INTO {STRUCTURED_SPEC_TABLE} VALUES (?, ?, ?, ?)",
                               (node_no, ordinal + 1 if older else ordinal, kind, spec_json))
    finally:
        connection.close()


def _items(stage: SurfaceStage, *numbers: int) -> Dict[int, Dict[str, Any]]:
    answer = stage.read.get_nodes({"node_nos": list(numbers)})
    assert answer["ok"], answer
    return {entry["node_no"]: entry["item"] for entry in answer["result"]["entries"]}


def test_a_noun_and_a_concept_carry_their_specs_and_an_older_node_carries_none(stage: SurfaceStage) -> None:
    stage.declare("designer")
    # 명사는 그 전용 문으로 서고 그 문이 명세를 눕힌다.
    noun = stage.noun("사용자", definition="가입한 사람 하나", parent=ROOT_ITEM_NO)
    concept = stage.number_of("사용자 탈퇴", CONCEPT)
    plain = stage.number_of("명세 없는 컨셉", CONCEPT)
    stale = stage.number_of("옛 판의 명세만 있는 컨셉", CONCEPT)
    spec = ConceptSpec((noun,), (), "탈퇴한다", "계정을 지울 길이 필요하다", assumption_texts=("가입이 끝났다",))
    _lay(stage, concept, KIND_CONCEPT, spec.to_json())
    _lay(stage, stale, KIND_CONCEPT, spec.to_json(), older=True)
    items = _items(stage, noun, concept, plain, stale)
    assert items[noun]["noun_spec"] == NOUN.to_dict() and "concept_spec" not in items[noun]
    assert items[concept]["concept_spec"] == spec.to_dict() and "noun_spec" not in items[concept]
    for number in (plain, stale):
        assert "noun_spec" not in items[number] and "concept_spec" not in items[number]
    # The spec is a first-class object, not text to parse.
    assert items[concept]["concept_spec"]["subject_noun_nos"] == [noun]


def test_a_concept_row_stored_before_the_write_rules_still_reads_whole(stage: SurfaceStage) -> None:
    """옛 행은 새 쓰기가 거절하는 없는 출처와 여러 절의 긴 동사를 담고, 전제 문장도 담는다."""
    stage.declare("designer")
    noun = stage.noun("사용자", definition="가입한 사람 하나", parent=ROOT_ITEM_NO)
    concept = stage.number_of("옛 규약의 컨셉", CONCEPT)
    old = ConceptSpec((noun,), (), "직접 수행하며 외부 포트를 열어 각 구성요소를 배선하고 외부 릴레이 클라이언트·고립 내장 모드의 "
                      "이분법을 제거한다", "옛 이유", assumption_texts=("옛 전제 문장",))
    with pytest.raises(StructuredSpecError):
        old.validate_for_write()
    _lay(stage, concept, KIND_CONCEPT, old.to_json())
    read = _items(stage, concept)[concept]["concept_spec"]
    assert read == old.to_dict()
    assert (read["assumption_texts"], read["source_text"]) == (["옛 전제 문장"], None)
