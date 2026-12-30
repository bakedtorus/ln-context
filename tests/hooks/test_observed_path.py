"""관측 한 줄의 값과 그 묶기 — 행위 값 셋 · 옛 줄 · 절의 결정론.

과녁 넷: **행위 값 셋이 전부 저장·복원된다**(``read``·``write``·``tried to
patch``) · **모르는 값은 loud 거절이다**(조용히 중립으로 눕으면 그 파일이 무슨
어휘를 쥔 건지 아무도 모른다) · **옛 줄이 그대로 읽힌다**(``op="write"`` 로 이미
누운 관측이 저장소에 많다 — 값이 늘었다고 그 이력이 깨지면 안 된다) · **묶기는
결정론이다**(절의 차례 = 어휘의 선언 순서 · 절 안의 차례 = 받은 열의 차례).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lncontextservice.hooks.observed_path import (
    OPERATIONS,
    OP_READ,
    OP_READ_CANDIDATE,
    OP_TRIED_TO_PATCH,
    OP_WRITE,
    ObservedPath,
    grouped_by_operation,
)

# 이 저장소의 실 관측 파일 — **읽기 전용 재료**다. 옛 줄이 실제로 누워 있는
# 자리라, 값이 늘어난 뒤에도 그 전량이 읽히는지를 여기서 잰다.
_REAL_OBSERVATIONS = (
    Path(__file__).resolve().parents[2] / ".ln_context" / "observed_paths.jsonl"
)


def test_행위_값은_셋이고_차례가_표시_차례다() -> None:
    """어휘가 절의 차례를 진다 — 결과를 말하는 둘이 먼저, 시도가 뒤."""
    assert OPERATIONS == (OP_READ, OP_WRITE, OP_TRIED_TO_PATCH, OP_READ_CANDIDATE)
    assert OP_TRIED_TO_PATCH == "tried to patch"


@pytest.mark.parametrize("op", list(OPERATIONS))
def test_값_셋이_전부_저장되고_복원된다(op: str) -> None:
    observed = ObservedPath("/p/a.py", op, 1.0)

    document = json.loads(json.dumps(observed.as_dict()))

    assert document["op"] == op
    assert ObservedPath.from_dict(document) == observed


def test_모르는_값은_그_자리에서_거절된다() -> None:
    """조용한 폴백이 없다 — 어휘 밖의 값은 관측이 아니다."""
    with pytest.raises(ValueError, match="unknown observation operation"):
        ObservedPath("/p/a.py", "patched", 1.0)
    with pytest.raises(ValueError, match="unknown observation operation"):
        ObservedPath.from_dict({"path": "/p/a.py", "op": "", "at": 1.0})


def test_옛_줄은_그대로_읽힌다() -> None:
    """``op="write"`` 로 이미 누운 관측 — 값이 늘어도 그 이력은 안 깨진다."""
    legacy = {"path": "/p/a.py", "op": "write", "at": 1.0}

    assert ObservedPath.from_dict(legacy).op == OP_WRITE


def test_candidate_metadata_roundtrips_without_transcript_copy() -> None:
    one = ObservedPath(
        "/a.py",
        OP_READ_CANDIDATE,
        1.0,
        session_id="s",
        turn_id="t",
        tool_use_id="c",
        tool_name="Bash",
        outcome="failure",
        evidence="literal command operand",
    )
    data = one.as_dict()
    assert data["version"] == 2
    assert "command" not in data and "tool_response" not in data
    assert ObservedPath.from_dict(data) == one
    with pytest.raises(ValueError, match="version"):
        ObservedPath.from_dict({**data, "version": 99})


@pytest.mark.skipif(
    not _REAL_OBSERVATIONS.exists(),
    reason="이 체크아웃에는 실 관측 파일이 없다(부재이지 실패가 아니다)",
)
def test_이_저장소의_실_관측_파일이_전량_읽힌다() -> None:
    """실물로 잰다 — 옛 줄이 실제로 누워 있는 자리는 여기 하나다(읽기만 한다)."""
    seen = set()
    for line in _REAL_OBSERVATIONS.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        seen.add(ObservedPath.from_dict(json.loads(line)).op)

    assert OP_WRITE in seen  # 옛 줄이 실제로 있다 — 없으면 이 시험은 아무것도 안 잰다.
    assert seen <= set(OPERATIONS)


def test_빈_열은_묶음이_없다() -> None:
    """절은 «있는 것»으로만 선다 — 빈 절 이름이 서면 그것이 잡음이다."""
    assert grouped_by_operation(()) == ()


def test_값이_하나면_묶음도_하나다() -> None:
    """Codex 무대의 꼴 — 모든 줄이 같은 값이라 절 하나가 그것을 한 번 말한다."""
    observed = (
        ObservedPath("/p/a.py", OP_TRIED_TO_PATCH, 2.0),
        ObservedPath("/p/b.py", OP_TRIED_TO_PATCH, 1.0),
    )

    grouped = grouped_by_operation(observed)

    assert grouped == ((OP_TRIED_TO_PATCH, observed),)


def test_절의_차례는_어휘의_선언_순서다() -> None:
    """받은 차례가 아니라 어휘가 정한다 — 같은 입력이 같은 출력을 낸다."""
    observed = (
        ObservedPath("/p/c.py", OP_TRIED_TO_PATCH, 3.0),
        ObservedPath("/p/b.py", OP_WRITE, 2.0),
        ObservedPath("/p/a.py", OP_READ, 1.0),
    )

    grouped = grouped_by_operation(observed)

    assert [op for op, _ in grouped] == [OP_READ, OP_WRITE, OP_TRIED_TO_PATCH]


def test_절_안의_차례는_받은_열_그대로다() -> None:
    """그 차례가 «경로별 최신»이라 여기서 다시 정렬하면 뜻이 사라진다."""
    observed = (
        ObservedPath("/p/a.py", OP_READ, 3.0),
        ObservedPath("/p/b.py", OP_TRIED_TO_PATCH, 2.0),
        ObservedPath("/p/c.py", OP_READ, 1.0),
    )

    grouped = dict(grouped_by_operation(observed))

    assert [one.path for one in grouped[OP_READ]] == ["/p/a.py", "/p/c.py"]
