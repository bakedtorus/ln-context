"""식별자의 게이트 — 나가는 값의 감시가 실제로 잡는가, 판정 모듈이 이름 상수를 import 하지 않는가."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any, Dict, Mapping

import pytest
from stage_id_gate import leaked, watch

from lncontext.body.stage_id import StageId
from lncontextservice.surface.stage_name_doors import StageNameDoors
from lncontextservice.surface.stage_names import NameTable, StageNames

CONCEPT = "stg_kbcpaq0f31"
SRC = Path(__file__).resolve().parents[2] / "src"


class _Surface:
    """식별자를 글자로 흘리는 표면과, 값 객체로 나르는 표면."""

    def retrieve_nodes(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return {"ok": True, "result": {"stage_tag": str(StageId(CONCEPT)), "role": "role_skmsmb8zgz"}}

    def get_nodes(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return {"ok": True, "result": {"stage_tag": StageId(CONCEPT)}}


@pytest.mark.ids_in_text
def test_the_gate_catches_an_id_that_lost_its_type(monkeypatch: pytest.MonkeyPatch) -> None:
    found = watch(monkeypatch)
    doors = StageNameDoors(_Surface(), lambda: StageNames(NameTable({CONCEPT: "concept"})))
    doors.get_nodes({})
    assert found == []
    doors.retrieve_nodes({})
    assert found == [f"retrieve_nodes: {['role_skmsmb8zgz', CONCEPT]}"]


def test_an_id_is_seen_as_a_word_of_its_own() -> None:
    assert leaked("in (stg_kbcpaq0f31)") == [CONCEPT]
    assert leaked("stg_short and my_stg_kbcpaq0f31x") == []


# 이름을 값으로 쥘 수 있는 자리 — 제품의 첫 이름을 정하는 곳과, 이름으로 적던 옛 파일을 읽는 곳뿐이다.
_NAMES_LIVE_IN = {"lncontext/body/product_stages.py", "lncontext/body/domain_definition.py"}


def test_no_other_module_imports_the_name_of_a_stage() -> None:
    importers = set()
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module == "lncontext.interface_text":
                if any(one.name.startswith("STAGE_") for one in node.names):
                    importers.add(path.relative_to(SRC).as_posix())
    assert importers == _NAMES_LIVE_IN
