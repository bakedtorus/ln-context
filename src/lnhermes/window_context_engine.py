"""WindowContextEngine — 호스트의 ``ContextEngine`` 자리에 앉는 **어댑터 하나**.

하는 일은 번역뿐이다: 호스트가 «지금 압축해야 하나»와 «이 창을 다시 써라»를 물으면
:class:`~lncontext.window.compression_engine.WindowCompressionEngine` 에 그대로
넘기고, 그 답을 돌려준다. 압축의 지식은 여기 한 줄도 없다 — 있으면 그 지식은
호스트 없이 시험할 수 없는 자리에 갇힌다.

★**호스트가 부르는 시그니처가 계약이다.** ``force``·``focus_topic`` 처럼 우리가
안 쓰는 인자도 **그대로 받는다**: 호스트는 키워드로 부르는데, 시그니처가 안 맞으면
``TypeError`` 가 나고 호스트는 그것을 «이 엔진은 못 쓴다»로 읽어 **내장 압축기로
조용히 되돌아간다**(앞 세대가 겪은 자리). 안 쓰는 인자를 받는 것은 관용이 아니라
계약이다.

★**압축 실패를 삼키지 않는다.** 주입(:class:`~lnhermes.cold_start_supply.
ColdStartSupply`)은 실패해도 턴이 살아야 하므로 삼키지만, 이쪽은 다르다 — 여기서
예외를 삼키고 원본을 그대로 돌려주면 «압축이 도는데 창이 안 줄어드는» 상태가
정상처럼 보인다. 호스트에는 자기 폴백이 있고, 우리 몫은 실패를 **크게**
드러내는 것이다.

★**세션 상태는 스칼라뿐이다.** 창도 대화도 보관하지 않는다(보관하면 그 사본이
호스트의 진짜 창과 갈리고, 갈린 사실은 아무 데도 안 적힌다). 그래서 ``compress`` 는
받은 열만 보고, ``on_session_end`` 는 찢을 상태가 없다.

★**저장소를 열지는 않는다 — 자리만 정한다.** ``on_session_start`` 에서 이 세션의
실행위치를 한 번 물어 «어느 저장소에 붙는가»를 계산해 사본에 박는다(:mod:`~lnhermes.
session_store`). 그 계산은 경로 산술과 파일 존재 확인이 전부이고, 연결도 임베더도
여기서 안 선다 — 실제로 여는 것은 표면 캐시의 일이다(:mod:`~lnhermes.
surface_registry`). 이 자리에 그 답이 사는 이유는 **호스트가 세션 사실을 넘기는
자리가 여기 하나**이기 때문이다: 훅은 싱글턴에 한 번 등록되고, 살아 있는 사본을
받는 것은 이 메서드뿐이다.

★**그 자리를 읽는 문 하나는 여기서 꽂는다 — 창 압축의 항목 좌표 포트다**
(:mod:`~lnhermes.item_coordinate_store_port`). 세션 시작은 여전히 자리만 정하고,
그 포트도 경로만 쥔 채 선다 — 연결은 압축이 좌표를 물을 때 **그 호출 안에서**
열리고 닫힌다. 저장소가 부재였다면 압축 직전에 도구의 문과 같은 규율로 부재만
다시 해석한다.

★**실 무대의 미지수는 이 어댑터가 출처를 붙여 창 엔진으로 넘긴다.**
이 자리는 호스트 사실(실모델 토크나이저의 계수·훅 발화 시점·호스트가 넘기는 인자)과
창 패키지의 계산(내부 계수기·주입 문면)을 **동시에 보는 유일한 층**이라, 둘의
어긋남을 잴 수 있는 자리도 여기뿐이다. 그래서 «실 hermes 무대에서 다시 재야 하는»
항목들(호스트 토큰 출처·세션 끝 훅의 발화 주기·주입의 휘발성)을 사람 손의 별도 측정으로 미루지
않고 **실사용 로그가 답을 쌓게** 한다. 눈금 환산 자체는 창 패키지가 맡는다 —
외부값과 내부 계수를 동시에 가진 그 한 자리에서 제거·잔존 목표를 함께 바꿔야
두 저울이 다시 갈리지 않는다.

★**로그 한 줄 = 관측된 사실을 평문으로.** 내부 코드명·설계 방백(«상태는
찢지 않는다»·«재기만 한다» 류의 괄호 자기 정당화)·도크 참조·수식 기호는 **도크의
몫이지 로그의 몫이 아니다** — 로그를 읽는 사람은 이 코드의 설계 이력을 모르고, 그
낱말들은 그에게 아무것도 안 알려 주면서 정작 관측된 값을 가린다. 로그에 남는 것은
«무엇을 재서 얼마였나»와, 독자가 다음 줄을 기다릴지 정하는 반복 정책(«처음 두 번만
기록» 류)뿐이다. 같은 사실을 두 줄에 적지도 않는다 — 저장소의 상세는
:mod:`~lnhermes.session_store` 가 제 줄로 적으므로 이 층은 유무만 말한다.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional

from agent.context_engine import ContextEngine  # type: ignore[import-not-found]

from lncontextservice.hooks.session_supply_notice import FRAME as SUPPLY_FRAME
from lncontext.window.compression_engine import (
    CompressionAudit,
    WindowCompressionEngine,
)
from lncontext.window.hermes_message_formatter import HermesMessageFormatter
from lncontext.window.item_coordinate_port import (
    ItemCoordinatePort,
    UnavailableItemCoordinatePort,
)
from lncontext.window.window_config import WindowConfig
from lnhermes.cold_start_supply import ColdStartSupply
from lnhermes.host_facts import resolve_context_length, resolve_host_cwd
from lnhermes.item_coordinate_store_port import StoreItemCoordinatePort
from lnhermes.session_registry import MAX_TRACKED_SESSIONS, SessionRegistry
from lnhermes.session_store import SessionStore, resolve_session_store

logger = logging.getLogger(__name__)

# 호스트 설정이 엔진을 고르는 이름 — 앞 세대와 **같다**. 0.3 은 그 플러그인의
# 계승이지 병립이 아니라(둘이 한 자리에 서지 않는다), 이름을 바꾸면 «ln_context 를
# 쓰라»고 적어 둔 호스트 설정이 조용히 내장 압축기로 떨어진다.
ENGINE_NAME = "ln_context"

# ``on_session_end`` 를 크게 말하는 횟수(:meth:`WindowContextEngine.
# on_session_end`). 둘인 이유는 «간격»이 답이기 때문이다 — 한 줄로는 주기를 못
# 읽고, 셋째 줄은 첫 둘이 이미 말한 것을 되풀이한다.
_END_ANNOUNCED_TIMES = 2

# 관측이 본문을 읽는 한 자리. 포맷터는 **무상태**라(:mod:`~lncontext.window.
# message_formatter` 의 도크) 프로세스 하나면 족하고, 여기서 ``content`` 칸을
# 직접 여는 대신 이것을 쓰는 이유는 스키마 지식의 자리가 포트이기 때문이다 —
# content 가 파트 리스트로 오는 경우를 관측만 따로 틀리게 읽으면 안 된다.
_SHAPE = HermesMessageFormatter()

# deepcopy 때 **다시 세우는** 칸들(:meth:`WindowContextEngine.__deepcopy__`).
# ``_end_counts`` 가 여기 있는 이유: dict 를 그대로 옮기면 부모와 사본이 **한 표를
# 공유**해(얕은 사본) 사본의 첫 발화가 부모의 횟수를 이어받는다 — 관측이 관측
# 대상을 섞는다.
# ``_registered_as`` 가 여기 있는 이유: 사본은 부모의 ``_session_id`` 스칼라를
# 물려받지만 부모의 **등록**까지 물려받으면, 제 세션을 시작하기 전의 사본이 부모의
# 식별로 세션 표에 재등록해 부모의 훅을 가로챈다(:meth:`WindowContextEngine.
# _reclaim_route`).
_REBUILT = frozenset({
    "_window", "_supply", "_end_counts", "_pending_compression_audit",
    "_registered_as",
})


class WindowContextEngine(ContextEngine):  # type: ignore[misc]  # 호스트 기반
    """호스트 창 ↔ 창 압축 엔진의 번역기. 저장소도 네트워크도 안 문다."""

    def __init__(self, config: Optional[WindowConfig] = None) -> None:
        super().__init__()
        # ★**YAML 노브 로더를 안 만든다**: 배선 없는 기능에 노브가 없듯, 아직
        # 아무도 안 넘기는 설정에 로더도 없다(:mod:`~lncontext.window.
        # window_config` 의 도크). 기본값 한 벌로 서고, 조정이 필요해지는 날
        # 그 필요가 노브의 자리를 정한다.
        self._config = config if config is not None else WindowConfig()
        # 세션이 아직 없으니 붙을 저장소도 없다 — 좌표는 «불가», 부류는 그래도
        # 답한다(:meth:`_settle_port` 가 세션 시작에서 실물로 갈아 끼운다).
        self._port: ItemCoordinatePort = UnavailableItemCoordinatePort(
            SessionStore.unopened().statement()
        )
        self._window = WindowCompressionEngine(self._config, port=self._port)
        self._supply = ColdStartSupply()

        self._session_id: Optional[str] = None
        # 이 인스턴스가 **스스로** 세션 표에 등록한 식별 — ``on_session_start`` 만
        # 적고, 축출 뒤 재등록(:meth:`_reclaim_route`)은 이 값으로만 한다.
        self._registered_as: Optional[str] = None
        # 이 세션이 붙은 저장소 — ``on_session_start`` 가 정한다(그 전엔 «모른다»).
        # 도구의 문이 session_id 로 이 사본을 되찾아 이 값을 읽는다.
        self._store = SessionStore.unopened()
        # 그 저장소를 정할 때 쓴 **이 세션의 실행위치**. 부재를 다시 해석할 때
        # 호스트에게 지금 다시 묻지 않고 이 값을 쓴다
        # (:meth:`store_for_call` — 호스트의 «지금 자리»는 게이트웨이 전역이라
        # 도구 호출 시점에는 다른 세션의 자리일 수 있다).
        self._cwd = ""
        self._model = ""
        self._base_url = ""
        self._provider = ""

        # 호스트-모델 사실. 0 = «아직 모른다» — 그 상태에서 압축은 발동하지 않는다
        # (:meth:`~lncontext.window.window_config.WindowConfig.needs_compression`).
        self.context_length = 0
        self._synchronize_host_policy()

        self.last_prompt_tokens = 0
        self.last_completion_tokens = 0
        self.last_total_tokens = 0
        self.compression_count = 0
        # 압축 직후 다음 provider 응답의 prompt_tokens와 잇기 위한 한 칸.
        # 대화나 본문은 들지 않고 숫자 좌표만 잠깐 쥔다.
        self._pending_compression_audit: Optional[
            tuple[int, CompressionAudit]
        ] = None

        # ``on_session_end`` 가 세션마다 몇 번 왔나 — **관측 전용 계수**다
        # (:meth:`on_session_end` 의 도크). 세션 표와 **같은 상한 규율**을 쓴다:
        # 장수명 프로세스에서 세션 키는 계속 늘어나므로 무한히 자라면 안 된다.
        self._end_counts: Dict[str, int] = {}

        logger.info("lnhermes: the engine is up (no session yet)")

    # ------------------------------------------------------------------ 정체

    @property
    def name(self) -> str:
        return ENGINE_NAME

    # ------------------------------------------------------------------ 사본

    def __deepcopy__(self, memo: Dict[int, Any]) -> "WindowContextEngine":
        """에이전트마다 하나씩 나는 **격리된 사본** — 살아 있는 부품은 새로 센다.

        호스트는 에이전트마다 이 엔진을 deepcopy 한다(자식의 모델 변경이 부모의
        스칼라를 흔들지 않게). ★그 복제가 **실패하면 호스트는 내장 압축기로 조용히
        되돌아간다** — 앞 세대는 내부의 ``threading.RLock`` 때문에 그렇게 통째로
        꺼졌다. 그래서 여기서는 부품을 복제하지 **않고 새로 세운다**: 복제 가능성이
        우리 부품의 내부 사정에 걸리지 않게.

        스칼라(모델·창 크기·토큰 계수기)는 불변값이라 그대로 옮긴다 — 그것이
        호스트가 원한 격리의 전부다. epoch 문면 장부(:class:`~lnhermes.
        cold_start_supply.ColdStartSupply`)는 **물려주지 않는다**: 사본이 부모의
        epoch를 물려받으면 서브에이전트가 제 시작 좌표를 조립하지 않는다.

        ★**붙은 저장소는 스칼라 쪽이다 — 물려준다.** 사본은 부모와 같은
        프로젝트에서 나므로(서브에이전트는 같은 실행위치에 산다) 그 자리가 이미
        참이고, 물려주지 않으면 사본의 ``on_session_start`` 가 오기 전에 온 도구
        호출이 «저장소 없음»으로 답한다 — 있는 저장소를 없다고 답하는 것은 그
        결핍이 어디에도 안 적히는 자리다. 사본의 세션이 실제로 시작되면 그 자리에서
        **다시 계산돼** 덮인다.

        ★**좌표 포트도 그 저장소와 함께 물려준다.** 포트가 쥔 것은 경로와 부류
        표뿐이라(:mod:`~lnhermes.item_coordinate_store_port`) 사본과 나눠 써도
        서로의 상태를 흔들 칸이 없고, 안 물려주면 사본의 첫 압축이 있는 저장소를
        두고 «좌표 층 무동작»으로 돈다.
        """
        del memo  # 순환이 없다 — 스칼라만 옮기고 부품은 새로 센다.
        twin = self.__class__.__new__(self.__class__)
        twin.__dict__.update(
            {
                key: value
                for key, value in self.__dict__.items()
                if key not in _REBUILT
            }
        )
        twin._window = WindowCompressionEngine(self._config, port=self._port)
        twin._supply = ColdStartSupply()
        twin._end_counts = {}
        twin._pending_compression_audit = None
        twin._registered_as = None
        return twin

    # ------------------------------------------------------------------ 세션

    def on_session_start(self, session_id: str, **kwargs: Any) -> None:
        """세션의 모델 사실과 **붙을 저장소**를 정하고, 사본을 세션 표에 등록한다.

        ★**받은 인자의 «키 목록»을 로그에 싣는다 — 값은 안 싣는다.** 호스트가 이
        자리에 실제로 무엇을 넘기는지는 문서가 아니라 실행이 답하는 것이고
        (우리가 읽는 ``model``·``context_length``·``base_url``·``provider`` 말고
        무엇이 더 오는지 아무도 안 적어 뒀다), 그 답이 «다음에 무엇을 읽을 수
        있나»를 정한다. 값을 안 싣는 이유는 미지의 칸에 무엇이 담겨 올지 우리가
        모르기 때문이다 — 키는 유한한 어휘지만 값은 아니다.

        ★**저장소는 «있음/없음»만 적는다**: 어디에 붙었나·왜 없나는 :mod:`~lnhermes.
        session_store` 가 바로 앞줄에 제 줄로 적는다. 그 문장을 이 줄에도 끼우면
        «저장소 저장소가 없다 — …» 로 겹치고(실 로그 확정), 부재 사유가 길어질수록
        이 줄의 id·model·창 크기가 뒤로 밀려 안 읽힌다.
        """
        previous_session_id = self._session_id or ""
        self._session_id = session_id
        model = str(kwargs.get("model") or "")
        # 모델이 **실제로 바뀌었나**는 덮어쓰기 전에 계산한다.
        model_changed = bool(model) and model != self._model
        if model:
            self._model = model
            self._base_url = str(kwargs.get("base_url") or "")
            self._provider = str(kwargs.get("provider") or "")

        self._settle_context_length(kwargs.get("context_length"), model_changed)
        self._synchronize_host_policy()
        self._settle_store()
        self._settle_port()
        self._supply.begin_epoch(
            session_id, str(kwargs.get("boundary_reason") or ""),
            previous_session_id=str(kwargs.get("old_session_id") or previous_session_id),
        )

        logger.info(
            "lnhermes: session start id=%s model=%s context_length=%d · "
            "store %s · argument keys %s",
            session_id,
            self._model,
            self.context_length,
            "present" if self._store.found() else "absent",
            ", ".join(sorted(kwargs)) or "(none)",
        )
        # 싱글턴에 한 번 등록된 훅이 이 **살아 있는 사본**을 되찾는 길
        # (:mod:`~lnhermes.session_registry`). 거절되면 표가 제 줄로 크게 말하고,
        # 이 사본은 다음 호스트 호출에서 다시 선다.
        self._registered_as = session_id or None
        _REGISTRY.remember(session_id, self)

    def _reclaim_route(self) -> None:
        """축출됐다면 **제 식별과 제 사본으로** 세션 표에 다시 선다.

        훅은 ``session_id`` 만 쥐고 있어 축출된 사본을 스스로 찾을 수 없지만,
        호스트는 이 사본의 메서드를 직접 부른다(매 턴 ``on_session_end``·응답
        계수·압축 판정). 그 자리마다 여기를 지나 다음 훅이 이 사본을 되찾게 한다.
        같은 세션에 더 새로 등록된 사본이 있으면 덮지 않는다
        (:meth:`~lnhermes.session_registry.SessionRegistry.reclaim`).
        """
        if self._registered_as:
            _REGISTRY.reclaim(self._registered_as, self)

    def _settle_context_length(
        self, explicit: Any, model_changed: bool
    ) -> None:
        """창 크기를 정한다 — 명시값 > (미해석이거나 모델이 바뀌면) 재해석 > 보존.

        ★**아는 값을 무조건 덮지 않는다**: 호스트는 ``update_model`` 로 자기
        설정(커스텀 제공자의 실제 창 등)을 먼저 꽂아 줄 수 있는데, 모델 메타데이터
        조회는 그 경로를 **못 본다**. 무조건 재해석하면 그 좋은 값을 일반 기본값으로
        갈아 끼운다(앞 세대 실측).
        """
        if isinstance(explicit, int) and not isinstance(explicit, bool):
            if explicit > 0:
                self.context_length = explicit
                return
        if self.context_length > 0 and not model_changed:
            logger.debug(
                "lnhermes: keeping the window size %d (no explicit value, "
                "same model)",
                self.context_length,
            )
            return
        resolved = resolve_context_length(
            self._model, self._base_url, self._provider
        )
        if resolved > 0:
            self.context_length = resolved
            return
        logger.warning(
            "lnhermes: the window size could not be settled (model=%s) — "
            "compaction does not fire until the window size is known",
            self._model or "(unset)",
        )

    def _settle_store(self) -> None:
        """이 세션이 붙을 저장소를 **한 번** 정한다 — 부재도 결과다.

        발견은 :mod:`~lnhermes.session_store` 가 진다(CC 훅·MCP 서버와 같은 한
        벌 · 워크트리 해소 포함). 여기서 하는 일은 «언제 묻나»뿐이고, 그 답은
        세션 시작 한 번이다 — 매 호출마다 물으면 파일시스템 걷기가 **저장소가
        있는 정상 상태에도** 도구 호출마다 붙는다. 부재로 끝난 경우만 도구 호출이
        다시 묻는다(:meth:`store_for_call` — 저장소는 세션 도중에 설 수 있다).

        ★**이 세션의 실행위치도 함께 남긴다**: 재해석이 쓸 자리이고, 호스트의
        «지금 어디냐»는 게이트웨이 전역이라 나중에 다시 물으면 다른 세션의 답이
        올 수 있다.

        ★**예외를 안 올린다**: 이 자리가 터지면 세션 시작 전체가 터지고, 그러면
        창 재작성과 주입까지 함께 죽는다. 저장소를 못 정한 것은 도구의 문 하나가
        «저장소 없음»으로 답하는 사실이지 플러그인이 못 서는 사실이 아니다.
        """
        self._settle_store_at(resolve_host_cwd())

    def _settle_store_at(self, cwd: str) -> None:
        """이 실행위치를 세션의 자리로 박고 그 자리의 저장소를 정한다 — 예외 없음."""
        self._cwd = cwd
        try:
            self._store = resolve_session_store(cwd)
        except Exception as failed:  # noqa: BLE001 — _settle_store 도크의 그 자리다.
            logger.exception(
                "lnhermes: settling the session store failed — this "
                "session's tools answer with store-absent, while window "
                "rewriting and injection stay alive"
            )
            self._store = SessionStore.missing(
                f"settling the session store failed — {failed}"
            )

    def follow_host_location(self) -> bool:
        """턴 스레드에서 호스트의 자리를 다시 묻고, 옮겼으면 따라간다.

        세션 도중 workspace 를 바꾸거나 세션 시작에 자리를 못 물었으면, 박힌
        자리로는 그 세션이 지금 선 프로젝트의 저장소에 닿지 못한다. 그래서 매 턴
        한 번 묻고, 비지 않은 답이 박힌 자리와 다르면 그 자리로 저장소와 좌표
        포트를 다시 정한다. 빈 답은 «모른다»라 박힌 자리를 그대로 둔다(강등 없음).
        도구 호출은 이 자리를 읽기만 한다 — 도구는 다른 스레드에서 돌 수 있다.
        """
        current = resolve_host_cwd()
        if not current or current == self._cwd:
            return False
        previous = self._cwd
        self._settle_store_at(current)
        self._settle_port()
        logger.info(
            "lnhermes: session %s moved from %s to %s — %s",
            self._session_id,
            previous or "(unknown)",
            current,
            self._store.statement(),
        )
        return True

    def _settle_port(self) -> None:
        """정해진 저장소 자리에 **창 압축의 좌표 포트**를 꽂는다.

        저장소가 있으면 실물(:class:`~lnhermes.item_coordinate_store_port.
        StoreItemCoordinatePort`)이고, 없으면 «사유를 쥔 불가»다 — 그 사유는
        저장소 부재의 그 문장 그대로라, 창이 «왜 좌표 층이 무동작인가»를 물으면
        도구의 거절과 **같은 말**을 받는다.

        ★**창 엔진을 다시 세운다**: 포트는 생성자가 받는 것이고 압축마다 바꾸는
        칸이 아니다(체인의 자리마다 같은 포트를 봐야 한 압축의 판정이 갈리지
        않는다). 엔진은 무상태에 가까워 다시 세우는 값이 싸다.

        ★**여기서 예외를 안 올린다**: 포트를 못 세운 것은 좌표 층이 무동작하는
        사실이지 세션이 못 서는 사실이 아니다 — :meth:`_settle_store` 와 같은
        규율이고, 올리면 창 재작성과 주입까지 함께 죽는다.
        """
        try:
            if not self._store.found():
                self._port = UnavailableItemCoordinatePort(self._store.statement())
            else:
                self._port = StoreItemCoordinatePort(self._store)
        except Exception as failed:  # noqa: BLE001 — 도크의 그 자리다.
            logger.exception(
                "lnhermes: the node coordinate port could not be built — "
                "this session's compaction runs without the coordinate layer"
            )
            self._port = UnavailableItemCoordinatePort(
                "the node coordinate port could not be built — "
                f"{failed}"
            )
        self._window = WindowCompressionEngine(self._config, port=self._port)

    def store(self) -> SessionStore:
        """세션 시작이 정한 저장소 — **그 시점의 값 그대로**(재해석 없음)."""
        return self._store

    def coordinate_port(self) -> ItemCoordinatePort:
        """지금 창 엔진이 쥔 좌표 포트 — 시험과 진단이 읽는다."""
        return self._port

    def store_for_call(self) -> SessionStore:
        """도구 호출이 라우팅에 읽는 저장소 — **부재면 지금 다시 해석한다**.

        ★**부재는 캐시하면 안 되는 사실이다.** 부재 고지의 목적이 «세션 중에
        에이전트가 사용자와 합의하고 저장소를 세우는 것»(:mod:`~lnhermes.
        project_founding`)이라, 세워짐이라는 사건은 **이 세션 밖에서** 온다.
        세션 시작에 박아 둔 부재를 그대로 읽으면 방금 세운 저장소를 두고도 다음
        세션까지 «없다»로 답한다 — 자기가 시킨 일을 자기가 못 보는 자리다.

        ★**있음(found)은 그대로 캐시한다**: 있던 저장소가 사라지는 것은 이
        재해석이 다룰 사건이 아니다(그 자리는 조립이 크게 실패한다). 두 방향을
        다 열면 도구 호출마다 파일시스템을 걷게 되는데, 그 비용은 정상 상태에
        붙는다.

        ★**비용**: 발견은 경로 산술과 파일 존재 확인이 전부다(연결도 임베더도
        안 선다 · :mod:`~lnhermes.session_store`). 부재 갈래는 뿌리까지 걷는
        가장 긴 경우지만 그것도 ``stat`` 몇 번이고, 무엇보다 **부재인 동안에만**
        붙는다 — 저장소가 서는 순간 이 값은 캐시되어 걷기가 멈춘다.

        ★**호스트에게 «지금 어디냐»를 다시 묻지 않는다**: 그 물음은 게이트웨이
        전역이라(:func:`~lnhermes.host_facts.resolve_host_cwd`) 도구 호출 시점의
        답이 이 세션의 자리라는 보장이 없다. 세션 시작이 받아 둔 **이 세션의**
        실행위치로 다시 해석한다 — 강등하지 않는 것과 같은 규율이다.
        """
        if self._store.found() or not self._cwd:
            return self._store
        try:
            again = resolve_session_store(self._cwd)
        except Exception:  # noqa: BLE001 — 위 도크의 그 자리다.
            logger.exception(
                "lnhermes: re-resolving the store of session %r failed — "
                "answering with the absence settled at session start",
                self._session_id,
            )
            return self._store
        if not again.found():
            return self._store
        logger.info(
            "lnhermes: the store of session %s came up mid-session — %s",
            self._session_id,
            again.statement(),
        )
        self._store = again
        return again

    def update_model(
        self,
        model: str,
        context_length: int,
        base_url: str = "",
        api_key: object = "",
        provider: str = "",
        api_mode: str = "",
    ) -> None:
        """호스트가 엔진을 고른 직후 모델·창 크기를 꽂는다(첫 압축 전에 온다).

        문턱·목표비는 **안 건드린다** — 그것은
        :meth:`configure_compression` 으로 받은 정책의 몫이다.
        """
        del api_key, api_mode  # 계약상 받되 우리는 안 쓴다(모듈 도크).
        if model:
            self._model = model
        if base_url:
            self._base_url = base_url
        if provider:
            self._provider = provider
        if context_length > 0:
            self.context_length = context_length
            self._synchronize_host_policy()
            logger.debug(
                "lnhermes: update_model model=%s context_length=%d",
                model,
                context_length,
            )

    def configure_compression(self, policy: Mapping[str, Any]) -> None:
        """Hermes가 이미 읽고 정규화한 공통 압축 정책을 받는다.

        플러그인이 YAML을 다시 읽지 않는다. 호스트와 플러그인이 각자 키 목록을
        유지하면 0.2의 ``threshold``/``threshold_percent`` 사고가 되살아나므로,
        호스트가 계약에 있는 키만 골라 이 문으로 한 번 넘긴다.
        """
        self._config = WindowConfig.from_mapping(policy)
        # 정책이 바뀌어도 **붙은 저장소는 그대로**다 — 포트를 안 물려주면 정책
        # 한 줄이 좌표 층을 조용히 끈다.
        self._window = WindowCompressionEngine(self._config, port=self._port)
        self._synchronize_host_policy()
        logger.info(
            "lnhermes: compaction policy received — threshold=%.3f "
            "target_ratio=%.3f protect_first=%d protect_last=%d "
            "hygiene_limit=%d",
            self._config.threshold,
            self._config.target_ratio,
            self._config.protect_first_n,
            self._config.protect_last_n,
            self._config.hygiene_hard_message_limit,
        )

    def _synchronize_host_policy(self) -> None:
        """호스트의 사전 판정·표시가 읽는 파생값을 같은 설정에 맞춘다."""
        self.threshold_percent = self._config.threshold
        self.threshold_tokens = (
            int(self.context_length * self._config.threshold)
            if self.context_length > 0 else 0
        )
        self.protect_first_n = self._config.protect_first_n
        self.protect_last_n = self._config.protect_last_n

    def on_session_end(
        self,
        session_id: str,
        messages: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> None:
        """세션 경계 seam — **아무것도 찢지 않는다**.

        ★앞 세대 실측: 이 이름은 «세션의 끝»이라고 말하지만, 훅으로 등록된
        경우 호스트는 이것을 **매 턴**(``run_conversation`` 한 번 = 유저 메시지
        하나) 끝에 쏜다. v0.2 는 여기서 세션 표의 항목을 지웠다가 첫 턴이 끝나는
        순간 라우팅이 끊겨 축적이 조용히 죽었다. 그래서 이 자리는 **상태를 안
        건드린다** — 누수 방어는 세션 표의 상한이 진다.

        지금 여기서 할 일이 하나도 없는 것은 우연이 아니다: 이 어댑터는 세션 동안
        아무것도 쌓지 않으므로 마지막에 흘려보낼 것도 없다.

        ★**그러나 «언제 오나»는 여전히 승계한 실측일 뿐이라 이 자리가 스스로 잰다.**
        세션당 발화 횟수를 세어 **처음 두 번만 INFO**로 올린다: 한 번뿐이면 이름
        그대로 세션의 끝이고, 첫 턴 직후 둘째가 붙으면 매 턴이다 — 그 **간격**이
        답이고, 두 줄이면 간격이 보인다. 셋째부터는 debug 로 흐른다(매 턴이라면
        떠드는 만큼 로그가 잠긴다).

        ★세는 것 말고 하는 일은 **더하는 쪽** 하나다: 이 사본이 세션 표에서
        축출돼 있으면 제 식별로 다시 선다(:meth:`_reclaim_route`). 지우는 일은
        여전히 없다.
        """
        del messages, kwargs
        self._reclaim_route()
        count = self._count_session_end(session_id)
        if count <= _END_ANNOUNCED_TIMES:
            logger.info(
                "lnhermes: on_session_end call #%d (session %s) — an "
                "observation of whether this hook arrives every turn or only "
                "at session end (only the first two are recorded)",
                count,
                session_id,
            )
            return
        logger.debug(
            "lnhermes: on_session_end call #%d (session %s)",
            count,
            session_id,
        )

    def _count_session_end(self, session_id: str) -> int:
        """이 세션의 ``on_session_end`` 발화 번호 — 표는 상한 안에서 산다.

        키가 비어 오는 자리(호스트가 세션 id 를 안 주는 경우)는 빈 키 하나로
        접힌다 — :class:`~lnhermes.cold_start_supply.ColdStartSupply` 의 장부와
        같은 규율이다.
        """
        key = session_id or ""
        count = self._end_counts.get(key, 0) + 1
        self._end_counts[key] = count
        while len(self._end_counts) > MAX_TRACKED_SESSIONS:
            self._end_counts.pop(next(iter(self._end_counts)))
        return count

    def session_end_count(self, session_id: str) -> int:
        """이 세션의 ``on_session_end`` 발화 수 — 시험과 진단이 읽는다.

        축출된 세션(상한 밖으로 밀린 것)은 0이다. 그 0 은 «안 왔다»가 아니라
        «표가 더는 안 센다»는 뜻이고, 그래서 그 세션이 다시 오면 첫 두 번이 다시
        크게 적힌다 — 관측의 상한은 관측을 되돌리지 정확성을 위조하지 않는다.
        """
        return self._end_counts.get(session_id or "", 0)

    # ------------------------------------------------------------------ 압축

    def should_compress(self, prompt_tokens: int = 0) -> bool:
        """지금 압축해야 하는가 — 문턱 판단은 **설정이** 한다.

        호스트가 토큰 수를 안 주면 마지막 응답이 보고한 프롬프트 토큰으로 답한다.
        창 크기를 아직 모르면(0) 언제나 «아니오»다.
        """
        self._reclaim_route()
        tokens = prompt_tokens or self.last_prompt_tokens
        source = "call argument" if prompt_tokens > 0 else (
            "last provider usage" if self.last_prompt_tokens > 0 else "no value"
        )
        trigger = int(self.context_length * self._config.threshold)
        decision = bool(
            self._window.needs_compression(tokens, self.context_length)
        )
        logger.info(
            "lnhermes: compaction verdict — input %d(%s) · window %d · "
            "trigger line %d (threshold=%.3f) · decision=%s",
            tokens,
            source,
            self.context_length,
            trigger,
            self._config.threshold,
            "compress" if decision else "keep",
        )
        return decision

    def compress(
        self,
        messages: List[Dict[str, Any]],
        current_tokens: int = 0,
        focus_topic: str = "",
        force: bool = False,
        token_source: str = "",
    ) -> List[Dict[str, Any]]:
        """창을 다시 쓴다 — 계산만 한다(생성 모델도 네트워크도 안 문다).

        ``force``·``focus_topic`` 은 압축 판정을 바꾸지는 않는다: 호스트는 이미
        «압축한다»를 정하고 부르고, 이 엔진은 불리면 언제나 예산에 따라 돈다.
        다만 두 값의 존재는 요청 경위로 로그에 남는다. ``focus_topic`` 이
        가리키던 v0.2 의 화제 그래프는 0.3 에 없다(창을 접는 판정은 전부
        계산이다).
        """
        if not messages:
            return []
        self._reinterpret_absent_store()
        if current_tokens > 0:
            actual_tokens = current_tokens
            source = token_source or "host_unspecified"
        else:
            actual_tokens = self.last_prompt_tokens
            source = token_source or (
                "provider_usage_cached" if actual_tokens > 0 else "none"
            )
        request_reason = "manual_force" if force else "host_request"
        if focus_topic:
            request_reason += "+focus_supplied"
        if self._pending_compression_audit is not None:
            pending_no, _ = self._pending_compression_audit
            logger.warning(
                "lnhermes: a new compaction starts before the next real "
                "usage count for compaction #%d arrived — the earlier audit "
                "tail is closed with no measurement received",
                pending_no,
            )
            self._pending_compression_audit = None
        result = self._window.compress(
            messages,
            context_length=self.context_length,
            actual_tokens=actual_tokens,
            token_source=source,
            request_reason=request_reason,
        )
        self.compression_count += 1
        audit = self._window.last_audit()
        if audit is not None:
            self._pending_compression_audit = (self.compression_count, audit)
        logger.info(
            "lnhermes: compaction #%d — request=%s · %d->%d messages "
            "(window %d · external[%s] %d) · waiting for the next provider "
            "prompt measurement · %s",
            self.compression_count,
            request_reason,
            len(messages),
            len(result),
            self.context_length,
            source,
            actual_tokens,
            self._window.last_manifest().summary(),
        )
        self._observe_supply_residue(messages)
        return result

    def _reinterpret_absent_store(self) -> None:
        """압축 직전 — **부재만** 다시 해석하고, 포트가 그 저장소와 어긋나면 꽂는다.

        도구의 문과 **같은 규율**이다(:meth:`store_for_call` — 부재는 캐시하면
        안 되는 사실이고, 있음은 그대로 캐시한다). 세션 중에 사용자와 합의해
        저장소를 세운 자리에서, 도구는 바로 그 저장소에 쓰는데 압축만 «없다»로
        도는 어긋남을 막는다.

        ★**«저장소가 섰나»가 아니라 «포트가 그 저장소를 보나»를 묻는다**: 세션
        도중에 선 저장소를 **도구 호출이 먼저** 볼 수 있고(같은 재해석이 그
        문에도 있다), 그때 저장소 칸만 갱신되고 포트는 부재인 채로 남는다.
        저장소 칸을 눈금으로 쓰면 그 자리에서 좌표 층이 조용히 계속 꺼져 있다.

        ★**이미 맞는 자리에는 아무 일도 안 한다**: 재해석의 비용(경로 산술과
        파일 존재 확인)도 포트 재조립도 정상 상태의 압축마다 붙지 않는다.
        """
        if not self._store.found() and not self.store_for_call().found():
            return
        if self._port_sees(self._store):
            return
        self._settle_port()
        logger.info(
            "lnhermes: just before compaction the node coordinate port was "
            "attached to this session's store — %s",
            self._store.statement(),
        )

    def _port_sees(self, store: SessionStore) -> bool:
        """지금 포트가 **그 저장소**를 보고 있는가 — 경로가 눈금이다."""
        port = self._port
        return (
            isinstance(port, StoreItemCoordinatePort)
            and port.database_path() == store.database_path
        )

    def update_from_response(self, usage: Dict[str, Any]) -> None:
        """응답의 토큰 계수를 받는다 — 다음 ``should_compress``/``compress`` 의 재료.

        여기 실린 ``prompt_tokens`` 는 **실 모델 토크나이저**가 센 값이고, 창
        패키지의 계수기는 글자 수로 추정한다(``char/4``). 두 눈금의 어긋남을
        어디서 결속할지는 창 패키지 안쪽의 결정이다(:mod:`lnhermes` 도크의
        ``_token_scale`` 항) — 어댑터는 **잰 값을 그대로** 넘기고, 그 어긋남이
        실제로 얼마인지는 :meth:`_observe_token_scale` 이 압축마다 적는다.
        """
        self._reclaim_route()
        self.last_prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        self.last_completion_tokens = int(
            usage.get("completion_tokens", 0) or 0
        )
        self.last_total_tokens = int(usage.get("total_tokens", 0) or 0)
        logger.debug(
            "lnhermes: tokens prompt=%d completion=%d total=%d",
            self.last_prompt_tokens,
            self.last_completion_tokens,
            self.last_total_tokens,
        )
        self._close_compression_audit()

    def _close_compression_audit(self) -> None:
        """압축 결과 추정과 그 뒤 첫 provider prompt 실측을 한 줄로 잇는다."""
        pending = self._pending_compression_audit
        if pending is None or self.last_prompt_tokens <= 0:
            return
        compression_no, audit = pending
        estimated = audit.estimated_external_output()
        estimate_delta = (
            self.last_prompt_tokens - estimated if estimated > 0 else 0
        )
        target_delta = (
            self.last_prompt_tokens - audit.external_target
            if audit.external_target > 0 else 0
        )
        logger.info(
            "lnhermes: first real usage after compaction #%d — provider "
            "prompt=%d · external estimate right after compaction=%s · "
            "estimate delta=%s · external remaining target=%s · target "
            "delta=%s · internal_estimator=%s · the estimate covers the compacted messages while "
            "real usage may include system and tool text",
            compression_no,
            self.last_prompt_tokens,
            str(estimated) if estimated > 0 else "none",
            f"{estimate_delta:+d}" if estimated > 0 else "not computed",
            (
                str(audit.external_target)
                if audit.external_target > 0 else "none"
            ),
            (
                f"{target_delta:+d}"
                if audit.external_target > 0 else "not computed"
            ),
            audit.internal_estimator,
        )
        self._pending_compression_audit = None

    # ------------------------------------------------------------------ 관측

    def _observe_supply_residue(self, messages: List[Dict[str, Any]]) -> None:
        """system 주입 문면이 전사로 **샜나** — 있으면 말하고, 없으면 침묵한다.

        현행 호스트는 문면을 이번 API 사본의 system prompt에만 두므로 전사에
        나타나면 안 된다. 남아 있다면 구형 user-message 운반으로 시작한 세션이거나
        호스트 경계가 퇴행한 것이다. 압축기는 주입 문면과 호스트의 열을 동시에
        보는 자리라 이 누출을 여기서 드러낸다.

        문면은 :data:`~lncontextservice.hooks.session_supply_notice.FRAME` 상수를
        **그대로 물어** 찾는다 — 여기에 같은 문자열을 다시 타이핑하면 저쪽 한
        글자가 바뀌는 날 이 관측은 조용히 0을 세기 시작한다.
        """
        residue = sum(
            1
            for msg in messages
            if isinstance(msg, dict) and SUPPLY_FRAME in _SHAPE.content_text(msg)
        )
        if residue == 0:
            return
        logger.warning(
            "lnhermes: %d system-prompt injection texts remain in the "
            "transcript — either residue of the old user-message carrier or "
            "a regression of the host boundary",
            residue,
        )

    # ------------------------------------------------------------------ 주입

    def supply_for_turn(
        self, session_id: str, is_first_turn: Optional[bool] = None
    ) -> Optional[str]:
        """새 epoch에서 조립한 system 문면을 epoch 동안 그대로 되돌린다.

        턴의 첫 자리라 세션의 자리를 먼저 따라간다(:meth:`follow_host_location`).
        """
        self.follow_host_location()
        return self._supply.text_for(session_id, is_first_turn)

    def supply_targets_system_prompt(self, session_id: str) -> bool:
        """방금 공급한 문면이 system-prompt 권한을 요구하는가."""
        return self._supply.targets_system_prompt(session_id)

    # ------------------------------------------------------------------ 라우팅

    @classmethod
    def registry(cls) -> "SessionRegistry[WindowContextEngine]":
        """세션 표 — 시험과 진단이 읽는다(프로세스 전역 하나)."""
        return _REGISTRY


# 프로세스 전역 세션 표 하나. 클래스 밖에 두는 이유: :func:`copy.deepcopy` 는
# 인스턴스의 ``__dict__`` 만 훑으므로 이 표는 사본마다 갈라지지 않는다 — 훅이
# 되찾아야 하는 것은 «어느 사본이든 그 세션의 것»이라 표는 하나여야 한다.
_REGISTRY: "SessionRegistry[WindowContextEngine]" = SessionRegistry()


__all__ = ["ENGINE_NAME", "WindowContextEngine"]
