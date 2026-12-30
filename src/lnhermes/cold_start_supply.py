"""ColdStartSupply — context epoch마다 플러그인 설명서를 안정되게 내는 자리.

hermes 는 매 턴 ``pre_llm_call`` 을 쏘고, 우리는 그 자리에서 물리적인 새 세션과
compact 뒤의 가상 새 세션마다 플러그인 스킬 전문을 한 번 읽은 뒤 **그
epoch의 모든 턴에 같은 바이트를** 돌려준다.

★**Hermes warm-up에는 계산 좌표 전문을 싣지 않는다.** 좌표와 «인사에는 좌표를
말하지 말라»는 계약을 같은 system prompt에 두어도 Qwen이 구체적인 항목·개수를
자발적으로 답하는 실측이 반복됐다. 권한이나 문장 순서로 닫을 수 없는 조합이다.
따라서 이 무대는 도구 사용 설명서 전체를 미리 주고, 현재 좌표는 사용자가 계속하기·
기록 보기·문서화를 실제로 요청했을 때 플러그인 도구가 계산한다. CC 훅의 좌표 공급은
그 호스트의 별도 표면에 그대로 남는다.

★**조립·표식은 epoch마다 한 번, 운반은 매 턴이다.** 호스트의
``target=system_prompt`` 는 주입물을 영속 전사에는 쓰지 않지만 API의 system
prompt에는 싣는다. 첫 턴에만 싣고 다음 턴에 빼면 prompt prefix가 바뀌므로 캐시가
깨지고, 응답 경계도 사라진다. 그래서 저장소와 스킬을 한 번만 읽어 만든 문면을
epoch가 끝날 때까지 그대로 재사용한다. compact는 새 epoch라 그 경계에서만 다시
조립한다.

★**대화에서는 빈 시작이라는 사실 하나만 읽는다.** 앞 세대
Hermes의 ``pre_llm_call`` 에는 대화 이력이 안 왔지만, 현행 호스트는 이력과 함께
계산한 ``is_first_turn`` 을 준다. 본문은 읽지 않고 이 boolean을 물리 시작과
resume를 가르는 경계 사실로만 쓴다. 저장소에서는 붙을 자리가 있다는 사실만 읽고
내용은 warm-up 재료로 삼지 않는다.

★**저장소가 없으면 «없다 + 세우는 한 줄»을 낸다 — 침묵하지 않는다.** 부재는
실패가 아니라 상태이지만(:mod:`~lncontext.store.store_discovery` 와 같은 결),
그 상태를 아무 데도 안 말하면 프로세스 로그에만 남는다 — 세션의 에이전트는
아무것도 못 보고 사람은 로그를 안 읽으므로, 그 프로젝트는 **누구도 초기화할 수
없는** 자리가 된다(실측: hermes 첫 실 세션). loud 의 자리는 행위자가 보는
표면이다. 문면은 :mod:`~lnhermes.project_founding` 이 나른다.

★**주입물 둘은 화행으로 갈린다.** 저장소가 있으면 스킬의 **전체 설명서**이고,
부재하면 «이번 답변 말미에 이렇게 물어라 · 동의하면 이 한 줄을 실행한다»는
**설치 지시**다. 설치 지시는 system 계약으로 지속하지 않고 첫 턴 user-message
표면에 한 번만 둔다.

★**그 지시에 조건을 달지 않는 이유와, 그래도 안 조르는 이유**: 조건절(«필요해지면»)
은 «지금은 아직 그때가 아니다»를 언제나 참으로 만들어 무기한 유예를 허용한다 —
실측에서 문면이 정상 배달됐는데도 에이전트가 침묵한 자리가 그것이다(:mod:`~lnhermes.
project_founding` 도크). 부재 고지는 좌표·실행 계약과 달리 system-prompt 계약이
아니므로 등록층이 기존 user-message 표면으로 한 번만 운반한다.

★**실행위치를 못 얻은 갈래는 여전히 침묵한다.** 저장소 부재는 «이 프로젝트를
아직 안 세웠다»이지만, 실행위치 부재는 «세울 그 프로젝트가 어디인지 모른다»이다 —
그 세션에는 명령을 실행할 자리가 없으므로 «세워라»가 지시가 못 된다(그리고
``os.getcwd`` 로 강등하면 남의 프로젝트를 세우라고 시키게 된다).

★**부재 고지에는 일지가 없다.** :class:`~lncontextservice.hooks.hook_journal.HookJournal`
은 저장소 **옆**에 눕는데 그 저장소가 없는 자리다. 없는 곳에 파일을 만들지 않고
(빈 저장소를 짓지 않는다) 프로세스 로그로만 남긴다 — 정상 상태라 INFO 다.

★**실패는 절대 턴을 죽이지 않는다 — 그러나 조용하지도 않다.** 삼킨 것은 프로세스
로거와 저장소 옆 일지(:class:`~lncontextservice.hooks.hook_journal.HookJournal`) 양쪽에
남는다. 일지가 함께 필요한 이유: 이 실패의 원인은 대개 «그 저장소의 사정»이라
저장소 옆에 있어야 다음 사람이 찾는다.

★**실패해도 epoch는 소비한다.** 성공했을 때만 표시하면 저장소 없는 프로젝트에서
**매 턴 발견 스윕**이 붙는다(cwd 부터 위로 올라가는 파일 탐색). 실패는 대개
지속적이므로 재시도의 값이 비용보다 작다 — 대신 그 한 번이 크게 적힌다.
"""

from __future__ import annotations

import logging
import threading
import uuid
import time
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_site import HookSite, site_from_payload_cwd
from lncontextservice.surface.session_state import SessionKey
from lncontext.store.store_discovery import discover_store
from lncontextservice.caller_names import HERMES_NAMESPACE
from lnhermes.host_facts import resolve_host_cwd
from lnhermes.plugin_skill import warm_up_manual
from lnhermes.project_founding import founding_notice
from lnhermes.session_registry import MAX_TRACKED_SESSIONS
from lnhermes.warm_up_notice import HermesWarmUpNotice

logger = logging.getLogger(__name__)

# 일지에 찍히는 이 무대의 이름 — CC 훅들과 **같은 파일**에 다른 이름으로 눕는다
# (``.ln_context/hooks.log.<slot>``). 한 파일인 이유는 «이 저장소에 무엇이 언제 주입됐나»가
# 한 줄기로 읽혀야 하기 때문이고, 이름이 다른 이유는 어느 무대의 일인지가 줄마다
# 갈려야 하기 때문이다.
STAGE_NAME = "hermes_pre_llm_call"

EPOCH_SESSION_START = "session_start"
EPOCH_COMPRESSION = "compression"
EPOCH_RESUME = "transcript_resume"

_PROBE_FIRST_TURN = "probe_first_turn"
_FORCED_SUPPLY = "forced_supply"
_CONSUMED = "consumed"


class ColdStartSupply:
    """context epoch당 한 번 조립하고, system 문면은 매 턴 같은 바이트로 낸다.

    이름은 기존 import 호환을 위해 남았다. 수명 단위는 더 이상 세션 id가 아니라
    모델이 실제로 보는 문맥 한 벌이다.
    """

    def __init__(
        self,
        cwd_resolver: Optional[Callable[[], str]] = None,
        site_finder: Optional[Callable[[str], Optional[HookSite]]] = None,
        cap: int = MAX_TRACKED_SESSIONS,
    ) -> None:
        self._cwd_resolver = cwd_resolver
        self._site_finder = site_finder
        self._cap = max(1, cap)
        self._lock = threading.Lock()
        # 세션별 현재 epoch 문. 값은 «첫 호출 확인 대기 / 강제 공급 대기 / 소비»다.
        # dict 의 삽입 순서는 상한 축출 순서이기도 하다.
        self._epochs: Dict[str, str] = {}
        # 회전형 compression 의 인계 — 새 session_id → (옛 session_id, 경계 사건 ID).
        # 호스트가 이전 ID 를 준 경우에만 서고, 공급 소비점에서 계보로 기록한다.
        self._handoffs: Dict[str, Tuple[str, str]] = {}
        # 조립이 끝난 system-prompt 문면. epoch 안에서는 byte-identical하게 돌려준다.
        # 부재 고지는 이 캐시에 넣지 않아 기존 user-message 1회 계약을 지킨다.
        self._epoch_texts: Dict[str, str] = {}

    # --------------------------------------------------------------- 경계

    def begin_epoch(
        self, session_id: str, boundary_reason: str = "", previous_session_id: str = "",
    ) -> bool:
        """호스트 경계를 epoch 대기로 번역한다 — 알 수 없는 원인은 재무장하지 않는다.

        원인이 없으면 물리 세션의 후보라 첫 ``pre_llm_call.is_first_turn`` 이
        fresh와 resume를 확정한다. ``compression`` 은 호스트가 압축 성공 뒤에만
        보내므로 다음 호출의 이력 모양과 무관하게 공급한다. *previous_session_id*
        가 있고 새 ID 와 다르면(회전형) 그 인계를 경계 사건 ID 와 함께 기억한다.
        """
        key = session_id or ""
        if boundary_reason == EPOCH_COMPRESSION and previous_session_id and (
            previous_session_id != key and key
        ):
            with self._lock:
                self._handoffs[key] = (previous_session_id, uuid.uuid4().hex)
        if not boundary_reason:
            with self._lock:
                self._remember_locked(key, _PROBE_FIRST_TURN)
            logger.info(
                "lnhermes: context epoch armed — cause=%s session=%s",
                EPOCH_SESSION_START,
                key or "(none)",
            )
            return True
        if boundary_reason == EPOCH_COMPRESSION:
            with self._lock:
                self._remember_locked(key, _FORCED_SUPPLY)
            logger.info(
                "lnhermes: context epoch re-armed — cause=%s session=%s",
                boundary_reason,
                key or "(none)",
            )
            return True
        with self._lock:
            self._remember_locked(key, _CONSUMED)
        logger.warning(
            "lnhermes: unknown context boundary cause=%r session=%s — "
            "withholding rather than guessing that it is a duplicate supply",
            boundary_reason,
            key or "(none)",
        )
        return False

    # ------------------------------------------------------------------ 문면

    def text_for(
        self, session_id: str, is_first_turn: Optional[bool] = None
    ) -> Optional[str]:
        """새 epoch는 조립하고, 소비된 epoch는 같은 system 문면을 되돌린다."""
        key = session_id or ""
        cause = self._claim_epoch(session_id, is_first_turn)
        if cause is None:
            with self._lock:
                return self._epoch_texts.get(key)
        text, persistent = self._assembled(cause, session_id)
        if text and persistent:
            with self._lock:
                self._epoch_texts[key] = text
        return text

    def _assembled(self, cause: str, session_id: str = "") -> tuple[Optional[str], bool]:
        """자리를 찾아 조립기를 부른다 — **무슨 일이 있어도 예외를 안 낸다**."""
        journal: Optional[HookJournal] = None
        try:
            cwd = self._cwd()
            if not cwd:
                logger.info(
                    "lnhermes: the working directory could not be asked "
                    "for, so the injection is skipped (no fallback to "
                    "getcwd — it can open another project's store)"
                )
                return None, False
            site = self._site(cwd, session_id)
            if site is None:
                notice = self._absence_notice(cwd)
                logger.info(
                    "lnhermes: there is no ln-context store under %s — the "
                    "first-turn injection carries the absence notice: %s",
                    cwd,
                    notice or "(silent: the command could not be assembled)",
                )
                return notice or None, False
            journal = site.journal(STAGE_NAME)
            if cause != EPOCH_RESUME:
                self._stamp_epoch(site, journal, cause)
            if cause == EPOCH_COMPRESSION:
                self._record_handoff(site, journal, session_id)
            text = HermesWarmUpNotice(warm_up_manual()).text()
            if cause == EPOCH_COMPRESSION and text:
                # 새 문맥은 역할을 다시 선언한다 — 앞 역할을 알리는 줄을 다른 호스트의 재공급과 같이 싣는다.
                role_line = self._role_line(site, journal, session_id)
                if role_line:
                    text = f"{text}\n\n{role_line}"
            if not text:
                journal.note(
                    f"pre_llm_call context_epoch={cause} — stayed silent, "
                    "no material to carry"
                )
                return None, False
            journal.note(
                f"pre_llm_call context_epoch={cause} — supplied the "
                f"response boundary, {len(text)} characters"
            )
            return text, True
        except Exception as failed:  # noqa: BLE001 — 도크의 그 자리다.
            logger.exception(
                "lnhermes: injection assembly failed context_epoch=%s — "
                "this turn continues without an injection",
                cause,
            )
            if journal is not None:
                journal.failure(
                    "pre_llm_call injection assembly failed "
                    f"context_epoch={cause}",
                    failed,
                )
            return None, False

    @staticmethod
    def _role_line(site: HookSite, journal: HookJournal, session_id: str) -> str:
        """압축 뒤 역할 줄 — 이 세션에 적힌 쓰기 집합을 «앞 역할»로 알린다.

        압축이 새 session id 를 주면 계보 기록(:meth:`_record_handoff`)이 앞 세션의 역할을 새 세션에 먼저 옮긴다.
        세션 운용 파일의 그 칸을 읽는다. 앞 역할이 없으면 줄을
        싣지 않는다 — 다시 선언하라는 안내는 첫 쓰기의 거절이 나른다. 읽지 못하면 줄 없이 가고 일지에 남긴다.
        """
        from lncontextservice.hooks.warm_supply import role_line, standing_role_names

        try:
            state = site.session_state() if session_id else None
            previous = (
                () if state is None
                else state.recorded_role_ids_for(SessionKey(HERMES_NAMESPACE, session_id).text())
            )
            names = standing_role_names(site.database_path(), previous)
            return role_line(names) if names else ""
        except Exception as failed:  # noqa: BLE001 — 역할 줄이 공급을 막지 않는다.
            journal.failure("the role line after compression could not be read", failed)
            logger.error("lnhermes: the role line after compression could not be read — %s", failed)
        return ""

    def _record_handoff(self, site: HookSite, journal: HookJournal, session_id: str) -> None:
        """회전형 compression 의 인계를 계보로 — 검증된 이전·새 ID 와 경계 사건만."""
        with self._lock:
            handoff = self._handoffs.pop(session_id or "", None)
        if handoff is None:
            return
        previous, event_id = handoff
        try:
            outcome = site.record_lineage(
                SessionKey(HERMES_NAMESPACE, previous), event_id, "compact"
            )
        except Exception as failed:  # noqa: BLE001 — 계보 실패는 공급을 막지 않는다.
            journal.failure("the session lineage could not be recorded", failed)
            return
        journal.note(
            f"session lineage {previous} -> {session_id} (event {event_id}) — {outcome}"
        )

    @staticmethod
    def _stamp_epoch(site: HookSite, journal: HookJournal, cause: str) -> bool:
        """주입과 같은 소비점에서 표면의 본문·지도 노출 세대도 새로 연다.

        저장소 옆 표식을 찍는 것은 자리가 진다(:meth:`~lncontextservice.hooks.hook_site.HookSite.mark_context_epoch`).
        """
        if site.mark_context_epoch(time.time(), cause):
            journal.note(
                f"context epoch cause={cause} — exposure epoch announced "
                "(reset point for the already-shown ledger of create_draft "
                "and retrieve_nodes)"
            )
            return True
        journal.note(
            f"context epoch cause={cause} — the exposure epoch mark could "
            "not be stamped (the supply continues, but the already-shown "
            "ledger of create_draft and retrieve_nodes may not be cleared)"
        )
        return False

    # ------------------------------------------------------------------ 장부

    def _claim_epoch(
        self, session_id: str, is_first_turn: Optional[bool]
    ) -> Optional[str]:
        """이 호출이 새 epoch를 소비하는가 — 아니면 ``None``.

        ``session_id`` 가 비어 오는 경우(호스트가 안 주는 자리)는 **한 세션으로**
        접힌다: 빈 키 하나가 그 자리를 대표하므로 매 턴 주입되는 일이 없다.
        """
        key = session_id or ""
        with self._lock:
            state = self._epochs.get(key)
            if state is None:
                # 구형 호스트·직접 시험은 on_session_start를 거치지 않을 수 있다.
                self._remember_locked(key, _PROBE_FIRST_TURN)
                state = _PROBE_FIRST_TURN
            if state == _CONSUMED:
                return None
            # 조립보다 먼저 소비한다. 동시 pre_llm_call 둘도 조립 하나로 접힌다.
            self._epochs[key] = _CONSUMED
        if state == _PROBE_FIRST_TURN and is_first_turn is False:
            logger.info(
                "lnhermes: context epoch contract restored — cause=%s "
                "session=%s is_first_turn=false (no reset of the coordinate "
                "or exposure ledgers)",
                EPOCH_RESUME,
                key or "(none)",
            )
            return EPOCH_RESUME
        cause = (
            EPOCH_COMPRESSION if state == _FORCED_SUPPLY else EPOCH_SESSION_START
        )
        logger.info(
            "lnhermes: context epoch consumed — cause=%s session=%s "
            "is_first_turn=%s",
            cause,
            key or "(none)",
            "unknown" if is_first_turn is None else str(is_first_turn).lower(),
        )
        return cause

    def _remember_locked(self, key: str, state: str) -> None:
        """잠금 안에서 epoch 상태를 되박고 장수명 프로세스의 상한을 지킨다."""
        self._epoch_texts.pop(key, None)
        self._epochs.pop(key, None)
        self._epochs[key] = state
        while len(self._epochs) > self._cap:
            evicted = next(iter(self._epochs))
            self._epochs.pop(evicted)
            self._epoch_texts.pop(evicted, None)

    def targets_system_prompt(self, session_id: str) -> bool:
        """이 session의 현 epoch 문면이 system-prompt 운반 대상인가."""
        with self._lock:
            return (session_id or "") in self._epoch_texts

    def claimed(self) -> int:
        """추적 중인 세션 수 — 시험과 진단이 읽는다."""
        with self._lock:
            return len(self._epochs)

    # ------------------------------------------------------------------ 자리

    def _cwd(self) -> str:
        """실행위치 — 주입된 해석자가 있으면 그것, 없으면 호스트에게 묻는다.

        ★**모듈 전역을 호출 시점에 읽는다**: 생성자에서 함수를 붙들면 시험이
        모듈 전역을 갈아 끼워도 이미 붙든 것이 돈다. 대역은 두 길로 들어온다 —
        생성자 주입(직접 부르는 시험)과 전역 교체(등록된 훅을 통째로 부르는 시험).
        """
        if self._cwd_resolver is not None:
            return self._cwd_resolver()
        return resolve_host_cwd()

    @staticmethod
    def _absence_notice(cwd: str) -> str:
        """부재의 첫 턴 고지 — 세우는 제안이거나, 표식 불량이면 git 수리 문장.

        발견을 한 번 더 부르는 이유는 자리 찾기가 «없음»의 사유를 값으로 돌려주지
        않기 때문이다(그 seam 은 ``None`` 하나다). 깨진 워크트리에 «세울까요»를
        묻는 것은 별도 기록을 권하는 일이라 그 자리만 사유로 가른다.
        """
        resolution = discover_store(Path(cwd))
        if not resolution.found() and resolution.repair_first():
            return resolution.statement()
        return founding_notice(cwd)

    def _site(self, cwd: str, session_id: str = "") -> Optional[HookSite]:
        """이 실행위치의 저장소 — 발견 경로는 훅·서버와 **완전히 같다**.

        세션 식별자를 함께 넘기므로 epoch 알림이 그 세션의 문맥 하나만 비운다(hermes 는 세션 = 문맥).
        """
        if self._site_finder is not None:
            return self._site_finder(cwd)
        # Hermes 는 프로필 홈을 쓰지 않는다 — 상기 정책의 전역 층도 없다.
        return site_from_payload_cwd(
            cwd, session_id, namespace=HERMES_NAMESPACE, global_reminder_policy=False,
        )
