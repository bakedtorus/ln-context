"""Claude Code SessionStart 훅 — 조립기의 주입물을 stdout 평문으로.

과녁 일곱: **열린 잎이 주입에 실린다**(그래프 계산이라 임베더도 네트워크도 안
문다) · **최근 파일 접근 목록이 경로별 최신으로 실린다** · **그 목록은 행위별
절로 선다**(값을 줄마다 반복하지 않는다 — 값이 하나면 절도 하나) · **``resume``
은 주입하지 않는다**(전사 복원과 중복) · **모르는 source는 주입한다**(보류의
근거는 «중복» 관측 하나뿐이다) · **받은 source는 언제나 일지에 남는다**(이 무대의
실측 항목) · **평문이다**(JSON을 내면 중괄호가 대화에 눕는다).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pytest
from hook_stage import HookStage
from write_stage import BEHAVIOUR, CONCEPT, STRUCTURE

from lncontextservice.hooks import session_start
from lncontextservice.hooks.observed_path import (
    OP_READ,
    OP_TRIED_TO_PATCH,
    OP_WRITE,
    ObservedPath,
)
from lncontextservice.hooks.session_supply_notice import (
    BOUNDARY_NOTE,
    OPEN_WORK_HEADER,
    RECENT_HEADER,
)
from lncontext.interface_text import NOTICE_CONTEXT_EPOCH_CLEARED
from lncontextservice.mcp_description_cap import CAP_REQUIRED, CAP_VARIABLE


@pytest.fixture(autouse=True)
def _sufficient_description_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """이 파일의 과녁은 공급 본체다 — 상한 경고는 제 시험 파일이 따로 본다.

    시험 프로세스의 환경에 따라 경고가 붙었다 말았다 하면 «재료가 없으면 침묵한다»
    같은 과녁이 기계마다 다르게 판정된다.
    """
    monkeypatch.setenv(CAP_VARIABLE, str(CAP_REQUIRED))


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


SESSION = "cc-session-1"


def _run(stage: HookStage, source: str, session_id: str = SESSION) -> int:
    return session_start.run_hook(
        session_start.HOOK_NAME,
        session_start.handle,
        stage.payload(hook_event_name="SessionStart", source=source, session_id=session_id),
        namespace="claude",
    )


def test_열린_잎이_주입에_실린다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    concept = stage.plant("세션 연속 공급", CONCEPT)
    stage.plant("주입 골격", STRUCTURE, concept)

    assert _run(stage, "startup") == 0

    written = capsys.readouterr().out
    assert OPEN_WORK_HEADER in written
    assert "주입 골격" in written
    assert BOUNDARY_NOTE in written
    assert "hierarchy(todo)" not in written


SCOPE_TEXT = f"local/claude:{SESSION}"


def _mine(path: str, op: str, at: float, **fields: object) -> ObservedPath:
    """이 세션에 귀속된 관측 한 줄 — 훅이 찍는 것과 같은 꼴."""
    return ObservedPath(
        path, op, at, session_id=SESSION, host="claude", source_namespace="local", **fields,
    )


def _observe(stage: HookStage, *entries: ObservedPath) -> None:
    """관측 파일에만 적는다 — 저장소는 그대로 둔다(훅은 DB에 안 쓴다)."""
    sink = stage.store_dir / "observed_paths.jsonl"
    sink.write_text(
        "\n".join(
            json.dumps(entry.as_dict(), ensure_ascii=False)
            for entry in entries
        )
        + "\n",
        encoding="utf-8",
    )


def _recent_block(written: str) -> str:
    """주입 평문에서 목록 한 덩이 — 절 사이는 빈 줄이 아니라 줄바꿈이다."""
    tail = written.split(RECENT_HEADER, 1)[1]
    return tail.split("\n\n", 1)[0].strip("\n")


def test_최근_파일_접근_목록이_경로별_최신으로_실린다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    stage.plant("concept", CONCEPT)
    _observe(
        stage,
        _mine("/p/a.py", OP_WRITE, 1.0),
        _mine("/p/b.py", OP_WRITE, 2.0),
        _mine("/p/a.py", OP_WRITE, 3.0),
    )

    _run(stage, "startup")

    written = capsys.readouterr().out
    assert RECENT_HEADER in written
    # a.py는 두 번 만졌어도 한 줄이고, 최신이 먼저다.
    assert written.count("/p/a.py") == 1
    assert written.index("/p/a.py") < written.index("/p/b.py")


def test_값이_하나면_절도_하나다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """Codex 무대의 꼴 — 「이 아래는 전부 그것」을 절 이름이 한 번 말한다."""
    stage.plant("concept", CONCEPT)
    _observe(
        stage,
        _mine("/p/a.py", OP_TRIED_TO_PATCH, 1.0),
        _mine("/p/c.py", OP_TRIED_TO_PATCH, 2.0),
    )

    _run(stage, "startup")

    assert _recent_block(capsys.readouterr().out) == (
        f"  this session ({SCOPE_TEXT}):\n"
        "    tried to patch:\n"
        "      - /p/c.py\n"
        "      - /p/a.py"
    )


def test_값이_여럿이면_절도_여럿이고_차례가_결정론이다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """절의 차례는 어휘의 선언 순서 · 절 안의 차례는 경로별 최신 그대로다."""
    stage.plant("concept", CONCEPT)
    _observe(
        stage,
        _mine("/p/a.py", OP_READ, 1.0),
        _mine("/p/c.py", OP_TRIED_TO_PATCH, 2.0),
        _mine("/p/b.py", OP_READ, 3.0),
    )

    _run(stage, "startup")

    assert _recent_block(capsys.readouterr().out) == (
        f"  this session ({SCOPE_TEXT}):\n"
        "    read:\n"
        "      - /p/b.py\n"
        "      - /p/a.py\n"
        "    tried to patch:\n"
        "      - /p/c.py"
    )


def test_붙은_패치와_튕긴_패치가_섞이면_절이_둘_선다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """Codex 무대에서도 절이 갈린다 — 성공이 확인된 것만 «씀» 쪽에 선다."""
    stage.plant("concept", CONCEPT)
    _observe(
        stage,
        _mine("/p/bounced.txt", OP_TRIED_TO_PATCH, 1.0),
        _mine("/p/landed.txt", OP_WRITE, 2.0),
    )

    _run(stage, "startup")

    assert _recent_block(capsys.readouterr().out) == (
        f"  this session ({SCOPE_TEXT}):\n"
        "    write:\n"
        "      - /p/landed.txt\n"
        "    tried to patch:\n"
        "      - /p/bounced.txt"
    )


def test_목록이_비면_이_세션에_기록이_없다고_명시한다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """빈 현재 자료는 명시한다 — 절 이름은 서지 않는다."""
    stage.plant("concept", CONCEPT)

    _run(stage, "startup")

    written = capsys.readouterr().out
    assert OPEN_WORK_HEADER in written
    assert _recent_block(written) == f"  this session ({SCOPE_TEXT}): no file accesses recorded yet"


def test_다른_세션과_옛_줄은_별도_구획으로_참고_표시된다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """A 의 관측이 먼저, B 는 참고, 귀속 없는 옛 줄은 미확인 — 현재 이력처럼 대체하지 않는다."""
    stage.plant("concept", CONCEPT)
    _observe(
        stage,
        ObservedPath("/p/old.py", OP_READ, 1.0, session_id="v2-session"),
        ObservedPath(
            "/p/theirs.py", OP_WRITE, 2.0, session_id="cc-session-2", host="claude",
            source_namespace="local",
        ),
        _mine("/p/mine.py", OP_READ, 3.0),
    )

    _run(stage, "startup")

    assert _recent_block(capsys.readouterr().out) == (
        f"  this session ({SCOPE_TEXT}):\n"
        "    read:\n"
        "      - /p/mine.py\n"
        "  other sessions of this store (reference observations, not this session):\n"
        "    session claude:cc-session-2 (source local):\n"
        "      write:\n"
        "        - /p/theirs.py\n"
        "  legacy observations (session origin unverified):\n"
        "    session v2-session (unverified):\n"
        "      read:\n"
        "        - /p/old.py"
    )


def test_세션_키가_없으면_최근_접근은_범위_미확인으로만_답한다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """빈 ID 로는 어느 세션의 것인지 모른다 — 공통 지도와 고지만 공급한다."""
    stage.plant("concept", CONCEPT)
    _observe(stage, _mine("/p/mine.py", OP_READ, 3.0))

    _run(stage, "startup", session_id="")

    written = capsys.readouterr().out
    assert OPEN_WORK_HEADER in written
    assert "/p/mine.py" not in written
    assert "scope unconfirmed" in written


def test_resume은_주입하지_않는다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """전사 복원이 옛 주입까지 되살리므로 다시 넣으면 겹겹이 쌓인다."""
    stage.plant("concept", CONCEPT)

    assert _run(stage, "resume") == 0

    assert capsys.readouterr().out == ""
    assert "withheld" in stage.journal_text()


def test_모르는_source도_주입한다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """보류의 근거는 «중복» 관측 하나뿐이다 — 없는 근거로 공급을 끊지 않는다."""
    stage.plant("concept", CONCEPT)

    _run(stage, "처음보는값")

    assert OPEN_WORK_HEADER in capsys.readouterr().out
    assert "first sighting of SessionStart source" in stage.journal_text()


@pytest.mark.parametrize(
    "source", ["startup", "clear", "compact", "resume"]
)
def test_받은_source는_언제나_일지에_남는다(
    stage: HookStage, source: str
) -> None:
    """«컴팩션 직후 어느 source가 오는가»는 이 무대의 실측 항목이다."""
    stage.plant("concept", CONCEPT)

    _run(stage, source)

    assert f"source={source!r}" in stage.journal_text()


def test_compact는_재공급과_같은_기점에서_기실림_장부를_리셋한다(
    stage: HookStage,
) -> None:
    """모델이 접은 순간 reserve의 ``already_presented`` 기억도 새로 시작한다."""
    stage.plant("concept", CONCEPT)
    ledger = stage.bound_ledger("claude", SESSION)
    ledger.record(41, 1)

    _run(stage, "compact")

    notices = ledger.refreshed()
    assert len(notices) == 1
    # 「장부에서 본문 N건을 걷었다」는 이제 종류 한 칸과 그 계수다.
    assert notices[0].kind == NOTICE_CONTEXT_EPOCH_CLEARED
    assert notices[0].value("bodies_dropped") == 1
    assert ledger.size() == 0


def test_startup도_물리적인_새_epoch라_기실림_장부를_리셋한다(
    stage: HookStage,
) -> None:
    """서버가 세션보다 오래 살면 새 세션도 옛 대화의 장부를 직접 끊어야 한다."""
    stage.plant("concept", CONCEPT)
    ledger = stage.bound_ledger("claude", SESSION)
    ledger.record(41, 1)

    _run(stage, "startup")

    notices = ledger.refreshed()
    assert len(notices) == 1
    # 「장부에서 본문 N건을 걷었다」는 이제 종류 한 칸과 그 계수다.
    assert notices[0].kind == NOTICE_CONTEXT_EPOCH_CLEARED
    assert notices[0].value("bodies_dropped") == 1
    assert ledger.size() == 0


def test_resume은_기존_epoch라_기실림_장부를_보존한다(
    stage: HookStage,
) -> None:
    """전사를 되가져온 자리에서 장부만 비우면 같은 전문을 다시 싣는다."""
    stage.plant("concept", CONCEPT)
    ledger = stage.bound_ledger("claude", SESSION)
    ledger.record(41, 1)

    _run(stage, "resume")

    assert ledger.refreshed() == ()
    assert ledger.size() == 1


def test_다른_세션의_compact는_내_장부를_비우지_않는다(stage: HookStage) -> None:
    """epoch 는 세션의 것이다 — 옛 전역 표식의 «무해한 과잉»이 사라진다."""
    stage.plant("concept", CONCEPT)
    mine = stage.bound_ledger("claude", SESSION, "ctx-a")
    other = stage.bound_ledger("claude", "cc-session-2", "ctx-b")
    mine.record(41, 1)
    other.record(41, 1)

    _run(stage, "compact", session_id="cc-session-2")

    assert mine.refreshed() == () and mine.size() == 1
    assert len(other.refreshed()) == 1 and other.size() == 0


def test_세션_키가_없으면_epoch를_알리지_않고_일지에_그_사실이_남는다(
    stage: HookStage,
) -> None:
    """빈 ID 를 공용 세션에 모으지 않는다 — 조용한 폴백이 아니라 일지의 문장이다."""
    stage.plant("concept", CONCEPT)
    ledger = stage.bound_ledger("claude", SESSION)
    ledger.record(41, 1)

    _run(stage, "compact", session_id="")

    assert ledger.refreshed() == () and ledger.size() == 1
    assert "no session key" in stage.journal_text()


def test_평문이다_JSON이_아니다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    stage.plant("concept", CONCEPT)

    _run(stage, "startup")

    written = capsys.readouterr().out.strip()
    assert written
    with pytest.raises(ValueError):
        json.loads(written)


def test_완료_주장을_싣지_않는다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """거짓 확신이 검증을 막는다 — 지도는 열린 것만 나른다."""
    concept = stage.plant("concept", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    stage.plant("동작", BEHAVIOUR, design)

    _run(stage, "startup")

    written = capsys.readouterr().out
    assert "done" not in written


def test_실을_재료가_없으면_침묵한다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """머리글만 내면 세션마다 «아무것도 없다»가 한 덩이씩 쌓인다."""
    assert _run(stage, "startup") == 0

    assert capsys.readouterr().out == ""
    assert "stayed silent" in stage.journal_text()


def test_저장소가_없으면_조용히_나간다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()

    code = session_start.run_hook(
        session_start.HOOK_NAME,
        session_start.handle,
        json.dumps({"cwd": str(bare), "source": "startup"}),
    )

    assert code == 0
    assert capsys.readouterr().out == ""


def test_임베더도_네트워크도_안_문다(
    stage: HookStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """지도는 그래프 계산이다 — 소켓이 열리면 그 자리에서 터진다."""
    import socket

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("훅이 네트워크를 열었다 — 지도는 계산이어야 한다")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    stage.plant("concept", CONCEPT)

    assert _run(stage, "startup") == 0
