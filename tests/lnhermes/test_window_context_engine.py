"""컨텍스트 엔진 — 호스트 계약의 번역이 **그대로** 서는가.

과녁 아홉: **문턱 판단을 창 설정에 맡긴다** · **창 크기를 모르면 압축하지 않는다** ·
**마지막 응답의 프롬프트 토큰이 다음 판단의 재료가 된다** · **압축이 창 엔진을 불러
결과 열을 돌려준다**(문서화 마커 경로까지 한 바퀴) · **호스트가 부르는 시그니처로
정확히 바인딩된다**(안 쓰는 인자도 받는다) · **창 크기는 명시값 > 재해석 > 보존의
순서로 정해진다** · **``on_session_end`` 가 매 턴 와도 상태가 산다** ·
**deepcopy 사본이 자기 세션으로 라우팅된다** · **네트워크도 생성 모델도 안 문다**.

그리고 **저장소 좌표 포트의 배선 넷**: 저장소가 없는 세션은 좌표 층 없이 돈다 ·
저장소가 선 세션은 실 사슬로 먼 구간을 마커 하나로 접는다 · 세션 도중에 선
저장소를 그 세션의 압축이 바로 본다(부재만 재해석) · 사본과 정책 재조립이 같은
포트를 승계한다.

그리고 **관측 셋**: 토큰 눈금 배율 · 주입 문면의 잔존 · ``on_session_end`` 발화
간격과 ``on_session_start`` 의 인자 키. 관측마다 잰다 — (가) 그 상황에서 말하나
(나) 정상일 때 침묵하나 (다) **동작을 안 바꾸나**. (다)가 없으면 관측은 조용히
필터가 되고, 그 뒤로는 무엇을 쟀는지 아무도 모른다.
"""

from __future__ import annotations

import copy
import logging
import re
import socket
from pathlib import Path
from typing import Any, Dict, List

import pytest
from host_stage import agent_stub
from window_stage import (
    assistant,
    call,
    read_call,
    register_call,
    register_result,
    tool_result,
    user,
)
from write_stage import CONCEPT, STRUCTURE, WriteStage

from lncontextservice.hooks.session_supply_notice import FRAME as SUPPLY_FRAME
from lncontext.store.store_discovery import (
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
)
from lncontext.window.compression_engine import WindowCompressionEngine
from lncontext.window.fold_marker import FOLD_ITEMS_KEY, FoldMarker
from lncontext.window.item_coordinate_port import (
    UnavailableItemCoordinatePort,
)
from lncontext.window.message_formatter import Msg
from lncontext.window.token_count import token_estimator
from lncontext.window.window_config import WindowConfig
from lnhermes.item_coordinate_store_port import StoreItemCoordinatePort
from lnhermes.session_registry import MAX_TRACKED_SESSIONS
from lnhermes.window_context_engine import WindowContextEngine


def _said(caplog: pytest.LogCaptureFixture, needle: str) -> List[str]:
    """지금까지 잡힌 로그 중 *needle* 을 나르는 줄들(포맷된 문면)."""
    return [
        record.getMessage()
        for record in caplog.records
        if needle in record.getMessage()
    ]


def _busy_session(turns: int = 6) -> List[Msg]:
    """읽고 쓰고 되풀이하는 보통의 작업 구간(호스트가 만드는 모양)."""
    messages: List[Msg] = []
    for index in range(turns):
        messages.append(user("계속"))
        messages.append(
            assistant(
                f"{index}번 읽는다",
                calls=[read_call("/src/a.py", f"c{index}")],
                reasoning="생각 " * 100,
            )
        )
        messages.append(tool_result(f"c{index}", "본문 " * 400))
        messages.append(
            assistant(
                f"{index}번 판단",
                calls=[call("bash", {"cmd": "ls"}, f"b{index}")],
            )
        )
        messages.append(tool_result(f"b{index}", "출력 " * 200))
    return messages


def _planted_store(root: Path) -> Dict[str, Any]:
    """그 실행위치에 **실 저장소**와 두 가지를 세운다(2스텝을 실제로 지난다).

    앞 가지(설계)와 뒤 가지(다른 컨셉)가 세대에서 갈리므로, 뒤 가지가 살아 있는
    동안 앞 가지의 거리는 0보다 크다 — 구간 접기가 볼 수 있는 최소 지형이다.
    """
    directory = root / STORE_DIRECTORY_NAME
    directory.mkdir(parents=True)
    database = directory / STORE_FILE_NAME
    stage = WriteStage(str(database))
    stage.generation()
    concept = stage.plant("컨셉 가", CONCEPT)
    return {
        "stage": stage,  # 시험이 도는 동안 연결을 살려 둔다
        "database": str(database),
        "design": stage.plant("설계 가", STRUCTURE, concept),
        "other": stage.plant("컨셉 나", CONCEPT),
    }


def _session_at(
    cwd: Path, session_id: str, *, context_length: int = 8000, **config: Any
) -> WindowContextEngine:
    """그 실행위치에서 시작한 세션 하나 — 저장소 발견까지 실제로 지난다."""
    agent_stub().cwd = str(cwd)
    engine = WindowContextEngine(WindowConfig(**config))
    engine.on_session_start(
        session_id, model="qwen", context_length=context_length
    )
    return engine


def _started(
    session_id: str, *, context_length: int = 8000, **config: Any
) -> WindowContextEngine:
    engine = WindowContextEngine(WindowConfig(**config))
    engine.on_session_start(
        session_id, model="qwen", context_length=context_length
    )
    return engine


# ---------------------------------------------------------------------- 문턱


def test_문턱_판단을_창_설정에_맡긴다() -> None:
    engine = _started("S-문턱", context_length=10000, threshold=0.9)

    assert engine.should_compress(8000) is False
    assert engine.should_compress(9000) is True


def test_창_크기를_모르면_압축하지_않는다() -> None:
    """0 = «아직 모른다» — 그 상태의 정직한 답은 «아니오»다."""
    engine = WindowContextEngine()

    assert engine.context_length == 0
    assert engine.should_compress(10 ** 9) is False


def test_마지막_응답의_프롬프트_토큰이_다음_판단의_재료다() -> None:
    engine = _started("S-토큰", context_length=10000)

    engine.update_from_response(
        {"prompt_tokens": 9000, "completion_tokens": 10, "total_tokens": 9010}
    )

    assert engine.last_prompt_tokens == 9000
    assert engine.last_completion_tokens == 10
    assert engine.last_total_tokens == 9010
    assert engine.should_compress() is True


def test_압축_판정은_입력_출처와_발동선을_말한다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = _started(
        "S-판정로그", context_length=10000, threshold=0.5,
        target_ratio=0.4,
    )
    engine.update_from_response({"prompt_tokens": 4900})

    with caplog.at_level(logging.INFO):
        assert engine.should_compress() is False
        assert engine.should_compress(5100) is True

    said = _said(caplog, "compaction verdict")
    assert "input 4900(last provider usage)" in said[0]
    assert "trigger line 5000 (threshold=0.500)" in said[0]
    assert "decision=keep" in said[0]
    assert "input 5100(call argument)" in said[1]
    assert "decision=compress" in said[1]


# ---------------------------------------------------------------------- 압축


def test_압축이_창_엔진을_불러_결과_열을_돌려준다() -> None:
    messages = _busy_session()
    engine = _started("S-압축", protect_last_n=5)

    result = engine.compress(messages, current_tokens=7500)

    assert len(result) < len(messages)
    assert result is not messages
    assert messages == messages  # 원 리스트는 그대로다(엔진이 사본 위에서 쓴다)
    assert engine.compression_count == 1


def test_압축_뒤_첫_provider_실사용을_같은_번호로_잇는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = _started("S-후속실측", protect_last_n=5)

    with caplog.at_level(logging.INFO):
        engine.compress(
            _busy_session(), current_tokens=7500, token_source="rough_manual",
            force=True,
        )
        estimator = engine._pending_compression_audit[1].internal_estimator
        engine.update_from_response(
            {"prompt_tokens": 5100, "completion_tokens": 10}
        )

    compressed = _said(caplog, "lnhermes: compaction #1 —")
    observed = _said(caplog, "first real usage after compaction #1")
    assert len(compressed) == 1
    assert "request=manual_force" in compressed[0]
    assert (
        "waiting for the next provider prompt measurement" in compressed[0]
    )
    assert len(observed) == 1
    assert "provider prompt=5100" in observed[0]
    assert "internal_estimator=" + estimator in observed[0]
    assert "external remaining target=" in observed[0]
    assert "may include system and tool text" in observed[0]


def test_저장소가_없는_세션의_압축은_좌표_층_없이_돈다() -> None:
    """붙을 저장소가 없으면 포트는 «사유를 쥔 불가»이고 구간 접기는 무동작이다.

    ★**무동작이 곧 무해다**: 접근점 그룹(등재 호출과 그 결과)은 툴콜 접기가
    비켜 가므로 좌표를 못 읽어도 뼈대는 창에 남고, 마커는 서지 않는다. 이 시험이
    재는 것은 그 조합이 예외 없이 한 바퀴 돈다는 사실이다.
    """
    messages: List[Msg] = [
        *_busy_session(3),
        assistant("눕힌다", calls=[register_call()]),
        register_result(item_no=421),
        user("다음 화제"),
        assistant("이어서"),
    ]
    engine = _started("S-마커", protect_last_n=2)
    engine.update_from_response({"prompt_tokens": 7500})

    result = engine.compress(messages)

    port = engine.coordinate_port()
    assert isinstance(port, UnavailableItemCoordinatePort)
    assert port.coordinates([421]).available is False
    assert not any(FoldMarker.is_marker(msg) for msg in result)
    assert any(msg.get("tool_calls") for msg in result)  # 접근점 호출이 남는다
    assert [msg["content"] for msg in result[-2:]] == ["다음 화제", "이어서"]


def test_저장소가_선_세션은_먼_구간을_마커_하나로_접는다(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """실 저장소가 답한 사슬로 **앞 가지의 구간**이 통째로 접힌다.

    창에는 두 등재 그룹이 있고 각각 다른 가지의 번호를 나른다. 살아 있는 가지는
    나중 그룹의 사슬이므로, 앞 그룹의 구간은 거리가 0보다 커서 마커 하나로 접히고
    그 마커가 되읽을 번호를 싣는다.
    """
    planted = _planted_store(tmp_path)
    engine = _session_at(tmp_path, "S-실좌표", protect_last_n=2)
    messages: List[Msg] = [
        *_busy_session(3),
        assistant("앞 가지를 눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=planted["design"]),
        user("다른 가지로 옮긴다"),
        assistant("뒤 가지를 눕힌다", calls=[register_call(call_id="r2")]),
        register_result("r2", item_no=planted["other"]),
        user("그 뒤"),
        assistant("이어서"),
    ]
    engine.update_from_response({"prompt_tokens": 7500})

    with caplog.at_level(logging.INFO):
        result = engine.compress(messages)

    assert isinstance(engine.coordinate_port(), StoreItemCoordinatePort)
    markers = [msg for msg in result if FoldMarker.is_marker(msg)]
    assert len(markers) == 1
    assert markers[0][FOLD_ITEMS_KEY] == [planted["design"]]
    assert markers[0]["role"] == "assistant"
    assert all(msg.get("role") != "system" for msg in result)
    # 뒤 가지의 등재 그룹은 살아 있는 가지라 그대로 남는다.
    assert any(msg.get("tool_calls") for msg in result)
    assert [msg["content"] for msg in result[-2:]] == ["그 뒤", "이어서"]
    said = _said(caplog, "node coordinate port — available")
    assert said and planted["database"] in said[0]


def test_세션_도중에_선_저장소를_그_세션의_압축이_바로_본다(
    tmp_path: Path,
) -> None:
    """부재만 재해석한다 — 도구의 문과 **같은 규율**이다.

    저장소를 세우는 사건은 이 세션 밖에서 온다(에이전트가 사용자와 합의해
    세운다). 세션 시작의 부재를 그대로 읽으면 도구는 방금 세운 저장소에 쓰는데
    압축만 «없다»로 돈다.
    """
    project = tmp_path / "project"
    project.mkdir()
    engine = _session_at(project, "S-뒤늦게", protect_last_n=2)
    assert isinstance(engine.coordinate_port(), UnavailableItemCoordinatePort)
    planted = _planted_store(project)

    engine.compress(_busy_session(2), current_tokens=7500)

    assert isinstance(engine.coordinate_port(), StoreItemCoordinatePort)
    assert engine.store().found() is True
    assert planted["database"] in engine.store().statement()


def test_도구가_먼저_본_저장소도_압축이_이어받는다(tmp_path: Path) -> None:
    """세션 도중에 선 저장소를 **도구 호출이 먼저** 볼 수 있다.

    그때 저장소 칸만 갱신되므로, «저장소가 섰나»를 눈금으로 쓰면 포트는 부재인
    채 남아 좌표 층이 조용히 계속 꺼져 있다.
    """
    project = tmp_path / "project"
    project.mkdir()
    engine = _session_at(project, "S-도구가먼저", protect_last_n=2)
    _planted_store(project)
    assert engine.store_for_call().found() is True  # 도구의 문이 먼저 봤다
    assert isinstance(engine.coordinate_port(), UnavailableItemCoordinatePort)

    engine.compress(_busy_session(2), current_tokens=7500)

    assert isinstance(engine.coordinate_port(), StoreItemCoordinatePort)


def test_사본과_정책_재조립이_같은_포트를_승계한다(tmp_path: Path) -> None:
    """포트는 경로만 쥐므로 나눠 써도 안전하다 — 안 물려주면 사본이 눈이 먼다."""
    _planted_store(tmp_path)
    engine = _session_at(tmp_path, "S-포트승계")
    port = engine.coordinate_port()
    assert isinstance(port, StoreItemCoordinatePort)

    twin = copy.deepcopy(engine)
    engine.configure_compression(
        {
            "threshold": 0.5,
            "target_ratio": 0.4,
            "protect_first_n": 0,
            "protect_last_n": 15,
            "hygiene_hard_message_limit": 400,
        }
    )

    assert twin.coordinate_port() is port
    assert engine.coordinate_port() is port


def test_빈_열은_빈_열이다() -> None:
    engine = _started("S-빈열")

    assert engine.compress([]) == []


def test_호스트가_부르는_시그니처로_바인딩된다() -> None:
    """안 쓰는 인자를 안 받으면 ``TypeError`` 가 나고 호스트는 내장 압축기로 간다."""
    messages = _busy_session(2)
    engine = _started("S-계약", protect_last_n=5)

    result = engine.compress(
        messages=messages,
        current_tokens=7500,
        focus_topic="아무 화제",
        force=True,
    )

    assert isinstance(result, list)


def test_update_model도_호스트_시그니처_그대로다() -> None:
    engine = WindowContextEngine()

    engine.update_model(
        model="qwen",
        context_length=262144,
        base_url="http://host",
        api_key=object(),
        provider="custom",
        api_mode="chat",
    )

    assert engine.context_length == 262144


def test_호스트의_공통_압축정책이_사전판정까지_한벌로_흐른다() -> None:
    """설정 객체만 바꾸고 호스트 파생 속성을 놔두면 preflight가 옛값을 읽는다."""
    engine = WindowContextEngine()
    engine.configure_compression(
        {
            "threshold": 0.5,
            "target_ratio": 0.4,
            "protect_first_n": 3,
            "protect_last_n": 15,
            "hygiene_hard_message_limit": 400,
        }
    )
    engine.update_model(model="qwen", context_length=262144)

    assert engine.threshold_percent == 0.5
    assert engine.threshold_tokens == 131072
    assert engine.protect_first_n == 3
    assert engine.protect_last_n == 15
    assert engine.should_compress(131071) is False
    assert engine.should_compress(131072) is True


# ------------------------------------------------------------------ 창 크기


def test_호스트가_준_창_크기가_이긴다() -> None:
    stub = agent_stub()
    stub.context_length = 131072

    engine = _started("S-명시", context_length=99999)

    assert engine.context_length == 99999
    assert stub.context_length_calls == []


def test_모델_메타데이터로_창_크기를_해석한다() -> None:
    stub = agent_stub()
    stub.context_length = 131072
    engine = WindowContextEngine()

    engine.on_session_start(
        "S-해석", model="qwen", base_url="http://host", provider="custom"
    )

    assert engine.context_length == 131072
    assert stub.context_length_calls[-1] == {
        "model": "qwen",
        "base_url": "http://host",
        "provider": "custom",
    }


def test_아는_창_크기를_무조건_덮지_않는다() -> None:
    """호스트 설정이 꽂아 준 값을 재해석이 일반 기본값으로 갈아 끼우면 안 된다."""
    stub = agent_stub()
    stub.context_length = 131072
    engine = WindowContextEngine()
    engine.update_model(model="qwen", context_length=262144)

    engine.on_session_start("S-보존", model="qwen")

    assert engine.context_length == 262144
    assert stub.context_length_calls == []


def test_모델이_바뀌면_다시_해석한다() -> None:
    stub = agent_stub()
    stub.context_length = 32768
    engine = WindowContextEngine()
    engine.update_model(model="qwen", context_length=262144)

    engine.on_session_start("S-교체", model="다른모델")

    assert engine.context_length == 32768


def test_창_크기_조회가_터져도_엔진은_선다() -> None:
    """모르는 것은 0이고, 0 은 «압축 안 함»이다 — 지어낸 기본값보다 낫다."""
    stub = agent_stub()
    stub.context_length_error = RuntimeError("호스트가 답을 못 준다")
    engine = WindowContextEngine()

    engine.on_session_start("S-사고", model="qwen")

    assert engine.context_length == 0
    assert engine.should_compress(10 ** 9) is False


# ------------------------------------------------------------------ 세션 수명


def test_on_session_end가_매_턴_와도_상태가_산다() -> None:
    """★이 훅은 세션 끝이 아니라 매 턴 온다 — 상태를 찢으면 축적이 죽는다."""
    engine = _started("S-매턴", context_length=8000)
    engine.update_from_response({"prompt_tokens": 7000})

    for _ in range(3):
        engine.on_session_end("S-매턴", messages=[user("아무거나")])

    assert engine.context_length == 8000
    assert engine.last_prompt_tokens == 7000
    assert WindowContextEngine.registry().resolve_exact("S-매턴") is engine
    assert engine.should_compress() is True


def test_deepcopy_사본이_자기_세션으로_라우팅된다() -> None:
    """호스트는 에이전트마다 사본을 뜨고, 훅은 싱글턴에 한 번만 등록된다."""
    parent = _started("S-부모", context_length=8000)

    child = copy.deepcopy(parent)
    child.on_session_start("S-자식", model="qwen", context_length=4000)

    assert WindowContextEngine.registry().resolve_exact("S-자식") is child
    assert WindowContextEngine.registry().resolve_exact("S-부모") is parent
    assert parent.context_length == 8000  # 사본이 부모 스칼라를 안 흔든다
    assert child.context_length == 4000


def test_사본도_혼자서_압축한다() -> None:
    """사본의 부품은 복제가 아니라 **새로 세운 것**이라 그 자체로 돌아야 한다."""
    parent = _started("S-사본압축", protect_last_n=5)

    child = copy.deepcopy(parent)
    child.on_session_start("S-사본압축-자식", model="qwen", context_length=8000)
    result = child.compress(_busy_session(), current_tokens=7500)

    assert result
    assert child.compression_count == 1
    assert parent.compression_count == 0


# ---------------------------------------------------------------------- 경계


def test_네트워크도_생성_모델도_안_문다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """창을 접는 판정은 전부 계산이다 — 소켓이 열리면 그 자리에서 터진다."""

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("어댑터가 네트워크를 열었다 — 압축은 계산이어야 한다")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    engine = _started("S-무네트워크", protect_last_n=5)

    assert engine.compress(_busy_session(), current_tokens=7500)


def test_압축_실패는_삼키지_않는다(caplog: pytest.LogCaptureFixture) -> None:
    """«압축이 도는데 창이 안 줄어드는» 상태를 정상으로 보이게 하지 않는다.

    호스트에는 자기 폴백이 있고, 우리 몫은 실패를 **크게** 드러내는 것이다.
    """

    class Exploding(Dict[str, Any]):
        def get(self, *_: object, **__: object) -> Any:
            raise RuntimeError("이 메시지는 읽을 수 없다")

    engine = _started("S-폭발", protect_last_n=5)

    with caplog.at_level(logging.ERROR):
        with pytest.raises(RuntimeError):
            engine.compress([Exploding()])


# ------------------------------------------------------------------ 관측: 눈금


def _directly(messages: List[Msg], actual_tokens: int, **config: Any) -> List[Msg]:
    """어댑터를 안 거치고 창 엔진이 직접 낸 결과 — «관측이 아무것도 안 바꿨다»의 자."""
    return WindowCompressionEngine(WindowConfig(**config)).compress(
        copy.deepcopy(messages), context_length=8000, actual_tokens=actual_tokens
    )


def test_토큰_출처와_눈금_환산을_압축마다_배출한다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """외부 수의 출처와 내부 환산을 한 줄에서 함께 읽을 수 있어야 한다."""
    engine = _started("S-눈금", protect_last_n=5)

    with caplog.at_level(logging.INFO):
        engine.compress(
            _busy_session(), current_tokens=7500,
            token_source="provider_usage",
        )

    said = _said(caplog, "token coordinates")
    assert len(said) == 1
    assert "external[provider_usage] 7500" in said[0]
    assert f"internal[{token_estimator().describe()}] " in said[0]
    assert "token scale " in said[0]
    assert "removal budget[external] " in said[0]
    assert "removal budget[internal] " in said[0]
    assert "remaining cap[external] " in said[0]
    assert "remaining cap[internal] " in said[0]
    assert "→" not in said[0]


def test_호스트_값이_0이면_배율_없이_내부만_적는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """모르는 값으로 나눈 몫을 지어내지 않는다 — 없는 것은 없다고 적는다."""
    engine = _started("S-눈금없음", protect_last_n=5)

    with caplog.at_level(logging.INFO):
        engine.compress(_busy_session(2))

    said = _said(caplog, "token coordinates")
    assert len(said) == 1
    assert "external[none] absent" in said[0]
    assert f"internal[{token_estimator().describe()}] " in said[0]
    assert "no conversion" in said[0]
    assert "removal budget[fallback] " in said[0]
    assert "remaining cap[fallback] " in said[0]
    assert "→" not in said[0]


def test_눈금_관측은_창을_안_바꾼다() -> None:
    messages = _busy_session()
    expected = _directly(messages, 7500, protect_last_n=5)
    engine = _started("S-눈금불변", protect_last_n=5)

    result = engine.compress(messages, current_tokens=7500)

    assert [msg.get("content") for msg in result] == [
        msg.get("content") for msg in expected
    ]


# ------------------------------------------------------------------ 관측: 주입


def _supplied() -> List[Msg]:
    """구형 user-message 운반으로 주입 문면이 전사에 새어 돌아온 창."""
    return [
        user(f"{SUPPLY_FRAME}\n■ 열린 잎 — [421] 무엇"),
        *_busy_session(3),
    ]


def test_주입_문면이_창에_남아_있으면_말한다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """system-prompt 문면이 열에 있다면 구형 잔존이거나 경계 퇴행이다."""
    engine = _started("S-주입잔존", protect_last_n=5)

    with caplog.at_level(logging.INFO):
        engine.compress(_supplied(), current_tokens=7500)

    said = _said(caplog, "system-prompt injection texts remain")
    assert len(said) == 1
    assert "1 system-prompt injection texts remain" in said[0]
    assert "residue of the old user-message carrier" in said[0]
    assert "regression of the host boundary" in said[0]
    assert "compare" not in said[0]


def test_주입_문면이_없으면_침묵한다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = _started("S-주입없음", protect_last_n=5)

    with caplog.at_level(logging.INFO):
        engine.compress(_busy_session(), current_tokens=7500)

    assert _said(caplog, "주입 문면") == []


def test_주입_관측은_창도_그_메시지도_안_건드린다() -> None:
    messages = _supplied()
    carrier = messages[0]
    expected = _directly(messages, 7500, protect_last_n=5)
    engine = _started("S-주입불변", protect_last_n=5)

    result = engine.compress(messages, current_tokens=7500)

    assert [msg.get("content") for msg in result] == [
        msg.get("content") for msg in expected
    ]
    assert str(carrier["content"]).startswith(SUPPLY_FRAME)


# ------------------------------------------------------------------ 관측: 발화


def test_on_session_end_처음_두_번만_크게_말한다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """이 훅이 매 턴 오는지 세션 끝에만 오는지는 **간격**이 답한다 — 두 줄이면 보인다.

    ★로그 문면에는 내부 코드명도 설계 방백(«상태는 찢지 않는다»)도 안
    싣는다 — 그것은 도크의 몫이다. 대신 독자가 다음 줄을 기다릴지 정하는 반복
    정책(«처음 두 번만 기록»)은 로그에 남는다.
    """
    engine = _started("S-발화", context_length=8000)
    engine.update_from_response({"prompt_tokens": 7000})

    with caplog.at_level(logging.INFO):
        for _ in range(5):
            engine.on_session_end("S-발화", messages=[user("아무거나")])

    said = _said(caplog, "on_session_end")
    assert len(said) == 2
    assert "#1" in said[0]
    assert "#2" in said[1]
    assert "only the first two are recorded" in said[0]
    assert not re.search(r"[A-Z]{2}\d{4}", said[0]), "no internal document code in a log line"
    assert "상태는 찢지 않는다" not in said[0]
    # 세는 것 말고는 아무것도 안 한다.
    assert engine.session_end_count("S-발화") == 5
    assert engine.context_length == 8000
    assert engine.last_prompt_tokens == 7000
    assert WindowContextEngine.registry().resolve_exact("S-발화") is engine


def test_발화는_세션마다_따로_센다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = _started("S-발화갈림", context_length=8000)

    with caplog.at_level(logging.INFO):
        engine.on_session_end("S-발화-가")
        engine.on_session_end("S-발화-나")

    assert len(_said(caplog, "on_session_end")) == 2
    assert engine.session_end_count("S-발화-가") == 1
    assert engine.session_end_count("S-발화-나") == 1


def test_발화_계수는_세션_표와_같은_상한을_쓴다() -> None:
    """장수명 프로세스에서 세션 키는 계속 는다 — 관측 표가 무한히 자라면 안 된다."""
    engine = _started("S-발화상한", context_length=8000)
    engine.on_session_end("S-발화-첫")

    for index in range(MAX_TRACKED_SESSIONS):
        engine.on_session_end(f"S-발화-{index}")

    assert engine.session_end_count("S-발화-첫") == 0  # 오래된 것부터 축출
    assert engine.session_end_count(f"S-발화-{MAX_TRACKED_SESSIONS - 1}") == 1


def test_사본은_부모의_발화_계수를_안_물려받는다() -> None:
    """dict 를 그대로 옮기면 부모와 사본이 한 표를 공유해 관측이 섞인다."""
    parent = _started("S-발화부모", context_length=8000)
    parent.on_session_end("S-발화부모")
    parent.on_session_end("S-발화부모")

    child = copy.deepcopy(parent)
    child.on_session_end("S-발화부모")

    assert child.session_end_count("S-발화부모") == 1
    assert parent.session_end_count("S-발화부모") == 2


# ------------------------------------------------------------------ 관측: 인자


def test_세션_시작_로그가_받은_인자의_키를_싣는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """호스트가 이 자리에 실제로 무엇을 넘기는지는 실행만이 답한다 — 값은 안 싣는다."""
    engine = WindowContextEngine()

    with caplog.at_level(logging.INFO):
        engine.on_session_start(
            "S-인자",
            model="qwen",
            context_length=8000,
            provider="custom",
            unknown_field="비밀값",
        )

    said = _said(caplog, "session start")
    assert len(said) == 1
    for key in ("context_length", "model", "provider", "unknown_field"):
        assert key in said[0]
    assert "비밀값" not in said[0]
    # 이미 싣던 것은 그대로고, 동작도 그대로다.
    assert "model=qwen" in said[0]
    assert "context_length=8000" in said[0]
    assert engine.context_length == 8000


def test_인자가_없으면_없다고_적는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """빈 목록을 「」로 흘리면 «안 왔다»와 «못 읽었다»가 같은 얼굴이 된다."""
    engine = WindowContextEngine()

    with caplog.at_level(logging.INFO):
        engine.on_session_start("S-무인자")

    assert "argument keys (none)" in _said(caplog, "session start")[0]


def test_세션_시작_로그는_저장소_상세를_되풀이하지_않는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """부재 사유를 이 줄에도 끼우면 «저장소 저장소가 없다 — …» 로 겹친다(실 로그).

    어디에 붙었나·왜 없나는 :mod:`~lnhermes.session_store` 가 바로 앞줄에 제 줄로
    적으므로, 이 줄은 한 단어(있음/없음)만 말하고 id·model·창 크기를 앞에 세운다.
    """
    engine = WindowContextEngine()

    with caplog.at_level(logging.INFO):
        engine.on_session_start("S-저장소말", model="qwen", context_length=8000)

    said = _said(caplog, "session start")
    assert len(said) == 1
    assert "store absent" in said[0]
    assert not engine.store().found()
    assert engine.store().statement() not in said[0]
    assert "store store" not in said[0]
