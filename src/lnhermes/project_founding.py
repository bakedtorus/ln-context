"""project_founding — 부재에 붙는 **세우는 한 줄**과 그 한 줄을 쓰는 화행.

★**왜 이 모듈이 있나**: hermes 에서 «저장소가 없다»를 만나는 자리는 둘이다 —
도구를 두드렸을 때의 거절(:mod:`~lnhermes.session_store` 의 부재 문면이 빈 표면
서버를 통해 그대로 흐른다)과 세션 첫 턴의 주입(:mod:`~lnhermes.
cold_start_supply`). 두 자리가 각자 «이렇게 세워라»를 적으면 그중 하나가 반드시
낡는다. 낱말도 명령도 여기 한 벌만 둔다.

★**명령은 다시 짓지 않는다** — :class:`~lninstallbase.locations.
InstallerLocations` 의 :meth:`~lninstallbase.locations.
InstallerLocations.project_command` 를 그대로 부른다. 그 함수가 프로젝트 명령
문면의 SSOT 이고, 부재 상태로 선 MCP 서버의 거절도 **같은 것**을 읽는다
(:func:`~lncontextservice.surface.mcp_server._project_command`). 여기서 문자열을 다시
치면 «따라 친 사람이 엉뚱한 자리로 간다»가 두 무대 중 한 쪽에서만 고쳐진다.

★**지연 import**: 설치기는 자리표의 정본이라 표면·훅의 이름을 들여 쓴다. 어댑터가
모듈 수준으로 되받으면 그 방향이 닫혀 순환이 설 수 있다 — 부르는 자리가 전부
런타임(거절 조립·첫 턴 조립)이므로 함수 안에서 끊는다. 서버가 그렇게 하는 것과
같은 규율이다.

★**명령의 인터프리터·소스 뿌리는 «지금 이 프로세스가 도는 자리»에서 나온다**
(``sys.executable`` · 이 패키지의 ``__file__``). hermes 게이트웨이는 그 프로젝트의
셸과 같은 기계·같은 체크아웃에서 돌므로, 여기서 조립된 한 줄은 그 세션의
에이전트가 **제 셸에 그대로 붙여 실행할 수 있는** 완결된 명령이다. 컨테이너
venv·배포 체크아웃 어느 형태로 서 있든 그 형태의 절대경로가 박힌다 — 사람에게
«어느 python이었더라»를 묻지 않는 이유가 그것이다.

★**화행은 지시다 — 정보가 아니다.** 이 문면은 «참고 좌표»가 아니라 «이렇게 하라»
이고, 그래서 TODO 지도 주입(:class:`~lncontextservice.hooks.session_supply_notice.
SessionSupplyNotice` · 정보 화행 · «힌트이지 이번 턴의 지시가 아니다»)의 틀을
**쓰지 않는다**. 한 문면에 두 화행을 섞으면(«세워라»와 «이건 힌트다») 받는 쪽이
어느 쪽으로도 못 읽는다 — v0.2 가 같은 재료 위의 WarmStart 와 CompactionNotice 를
«화행이 다르다»로 가른 그 결이다. 재료가 아니라 화행이 문면을 가른다.

★**주입의 지시에는 조건이 없다 — 이번 답변에서 묻는다**(실측이 조건절을 반증한
자리). 첫 판의 주입은 «이 세션에서 진행 기록이 필요해지면 제안하라»였고, 그 문면은
유저 메시지 말미에 **정상 배달됐는데도**(호스트 conversation_loop 확인) 에이전트가
아무 말도 안 했다. 조건절이 «지금은 아직 그때가 아니다»를 언제나 참으로 만들어
**무기한 유예**를 허용하기 때문이다 — 조건부 지시는 지시가 아니라 사실상 정보다.
그래서 지금 문면은 조건 없는 **1회 즉시 질문 지시**다: 이번 답변 말미에 한 문장으로
묻고, 동의를 받으면 실행한다.

★**노이즈 방어는 문면이 아니라 장부가 진다**: «매번 조르지 않게»를 조건절로 사면
위의 유예가 돌아온다. 억제는 :class:`~lnhermes.cold_start_supply.ColdStartSupply`
의 세션당 1회 장부가 이미 지고 있으므로(첫 턴에만 주입된다), 문면은 억제를 걱정하지
않고 한 번을 분명히 말한다.

★**두 자리의 «언제»가 다르다 — 도착 시점이 다르기 때문이다.** 주입은 세션 개시의
1회 고지라 받는 쪽에 아직 아무 용건이 없다: 그래서 «이번 답변에서 물어라»로 시점을
문면이 지정해야 한다(안 지정하면 위의 무기한 유예). 도구 거절
(:func:`founding_invitation`)은 반대로 **에이전트가 저장소를 쓰려다** 받는 답이라
도착한 순간이 이미 그 용건이고, 시점을 다시 지정할 것이 없다 — 그 자리는 «제안하라»
하나로 닫힌다. 그래서 거절 꼬리에는 조건절(«필요해지면»)도 두지 않는다: 필요는
이미 관측된 사실이고, 관측된 사실을 조건으로 되돌려 적으면 그것이 바로 유예의 문이
된다.

★**«사용자 동의»가 반드시 선다**: 저장소 생성은 의도의 표현이고 그 표현의 주체는
사람이다. 에이전트가 이 한 줄을 받아 혼자 실행하면 그 설계가 에이전트를
경유해 뚫린다 — 그래서 두 문면 모두 명령보다 동의가 먼저 온다. 바뀐 것은 «언제
묻나»뿐이지 «물어야 하나»가 아니다.

★**문면은 추론의 재료가 아니라 설명서의 문패다**(실측이 «부족한 설명»을 드러낸
자리). 설치를 마친 에이전트가 «마지막 한 걸음»이라며 호스트 ``config.yaml`` 의
``mcp_servers`` 에 저장소를 못박는 항목을 **지어내 설정 승인 문턱까지 갔다**. 재료는
둘이었다: (1) 이 문면이 나르는 발견 statement 가 그때는 «env 로 못박으라»는 안내를
싣고 있었고(그 갈래와 그 안내는 이제 없다 · :mod:`~lncontext.store.
store_discovery`), (2) 게이트웨이 프로세스의 cwd(``/opt/data`` 류)가
«여기선 발견이 안 되겠다»로 읽힌다 — 실제로는 도구의 문이 **세션 cwd 로**
발견하므로 배선 없이 즉시 붙는다(실증: 무배선 저장소에서 ``get_subtree`` 정상).

★그 자리의 처방은 «부정 절을 늘리는 것»이 **아니다**(사용자 방향): 조각난 부정을
문면에 쌓으면 받는 쪽은 여전히 남은 칸을 추론으로 메운다. 설명의 자리는 **설치기
도움말의 agents 주제**이고(붙는 길이 왜 플러그인인지 · 도구가 어느 cwd 로 발견하는지
· 저장소를 가리키는 배선이 왜 아예 없는지가 거기 있다), 문면이 지는 것은
**종결 한 절과 그 주제를 여는 명령 하나**다. 짧게 닫고, 더 알고 싶으면 읽을 자리를 준다
— 추론하게 만들지 않는다.

★**명령은 다시 적지 않는다**: :func:`~lninstallbase.installer_names.help_command` 가 그
한 줄을 짓는다. 그리고 그 주제의 세부를 **못 읽으면 크게 말한다** — 조용히 넘어가면 그
사실은 «에이전트가 설명을 못 찾더라»로만 드러난다(:func:`~lncontextservice.installer.
project_wiring._notes` 와 같은 규율).
"""

from __future__ import annotations

import logging
import shlex

from lncontext.interface_text import text

logger = logging.getLogger(__name__)

# Hermes 배선의 설명이 서는 설치기 도움말 주제.
HERMES_WIRING_TOPIC = "agents"

# 문면은 카탈로그의 ``hook.founding.*`` 다 — 여기 사는 것은 키와 별칭뿐이다.
# 부재의 사실 한 문장 — 두 자리가 각자 앞세우는 주어다.
ABSENCE_FACT = text("hook.founding.absence_fact")

# 첫 턴 주입의 지시 한 문장 — 조건 없는 1회 즉시 질문. 물을 문장을 **그대로**
# 실어 주는 이유: «물어라»만 주면 무엇을 어떻게 물을지가 받는 쪽에 남고, 남긴
# 자리는 «다음 기회에»로 닫힌다(그 유예가 실측된 침묵이다).
CONSENT_INSTRUCTION = text("hook.founding.consent_instruction")

# 도구 거절 꼬리의 지시 한 문장 — 시점 지정도 조건절도 없다(모듈 도크의 «두
# 자리의 «언제»가 다르다» 항): 이 답이 도착한 순간이 이미 그 용건이다.
OFFER_INSTRUCTION = text("hook.founding.offer_instruction")

# 종결 절 — «다음 걸음은 없다»를 한 문장으로 닫는다. 두 자리가 같은 절을 쓰는
# 이유: 설명이 매뉴얼로 옮겨간 뒤로 두 자리가 실어야 할 것이 같아졌다(각 자리가
# 다른 것은 «언제 묻나»뿐이고, 그것은 위의 지시 문장이 이미 가른다).
LAST_STEP = text("hook.founding.last_step")


def founding_command(location: str = "") -> str:
    """프로젝트 자리를 세우는 명령 한 줄 — 못 조립하면 **빈 문자열**.

    *location* 이 있으면 그 자리로 들어가는 ``cd`` 를 앞에 붙인다:
    받는 쪽이 «어느 디렉터리에서 치라는가»를 추론하지 않고 이 줄을 그대로 한 번
    실행하면 끝난다. hermes 는 posix 무대라 인용은 :func:`shlex.quote` 다.

    ★**여기서 예외를 올리지 않는다**: 부르는 자리가 세션 시작과 첫 턴 주입이라,
    던지면 «저장소가 없다»는 정상 상태 하나가 플러그인의 세션을 넘어뜨린다.
    대신 조용히 삼키지도 않는다 — 못 조립한 사실은 error 로 뜨고, 문면에서는
    명령 줄이 통째로 빠진다(반쪽 명령을 내밀지 않는다).
    """
    try:
        from lninstallbase.locations import InstallerLocations

        command = InstallerLocations.from_runtime().project_command()
    except Exception:  # noqa: BLE001 — 위 도크의 그 자리다.
        logger.exception(
            "lnhermes: the one-line founding command could not be "
            "assembled — the absence notice goes out without it (read the "
            "installer placeholders)"
        )
        return ""
    if not location:
        return command
    return f"cd {shlex.quote(location)} && {command}"


def manual_pointer() -> str:
    """Hermes 배선의 설명으로 가는 문패 한 절 — 설치기 도움말의 agents 주제를 여는 명령.

    ★**가리키는 설명을 못 읽으면 크게 말한다**(:func:`~lncontextservice.installer.
    project_wiring._notes` 와 같은 규율): 다리는 놓였는데 그 끝이 없으면 그
    사실은 «에이전트가 설명을 못 찾더라»로만 드러난다. 그래도 문패는 그대로
    싣는다 — 명령을 지우면 받는 쪽에는 «상세가 없다»만 남고, 찾을 단서까지 사라진다.
    """
    from lninstallbase.installer_help_topics import help_topic
    from lninstallbase.installer_names import help_command

    command = help_command(HERMES_WIRING_TOPIC)
    try:
        help_topic(HERMES_WIRING_TOPIC).details()
    except Exception:  # noqa: BLE001 — 문패는 그대로 싣고, 못 읽은 사실만 크게 말한다.
        logger.warning(
            "lnhermes: the help topic %r could not be read — the pointer %r is written but what it opens is "
            "missing (the package is incomplete; install it again)",
            HERMES_WIRING_TOPIC, command, exc_info=True,
        )
    return text("hook.founding.manual_pointer", command=command)


def _closing() -> str:
    """두 문면이 공유하는 꼬리 — 종결 한 절 + 설명서 문패."""
    pointer = manual_pointer()
    if not pointer:
        return LAST_STEP
    return text(
        "hook.founding.closing", last_step=LAST_STEP, pointer=pointer
    )


def founding_invitation(location: str = "") -> str:
    """도구 거절의 꼬리 — 제안 지시 + «명령». 못 조립하면 빈 문자열.

    도구 거절의 사유 칸에 이어 붙는 자리라 한 줄로 접힌다(명령은 홑화살괄호로
    감싸 문장에서 잘라내기 쉽게 — 서버의 거절이 쓰는 표기와 같다).

    ★시점을 지정하지 않는 이유는 모듈 도크의 «두 자리의 «언제»가 다르다» 항에
    있다: 이 답은 저장소를 쓰려던 호출에 대한 답이라, 도착한 순간이 이미 그
    용건이다.

    ★**종결 절과 문패가 붙는다**: 이 문장이 이어 붙는 거절 사유 칸에는 발견이
    어디를 걸었는가가 함께 실려 있어, 닫지 않으면 그 서술이 «다음 걸음»의 재료로
    읽힌다(모듈 도크의 그 실측). 닫는 말은 한 절이고, 나머지 설명은 문패가
    가리키는 배선 매뉴얼의 몫이다.
    """
    command = founding_command(location)
    if not command:
        return ""
    offer = (
        text("hook.founding.offer_instruction_at", location=location)
        if location else OFFER_INSTRUCTION
    )
    return text(
        "hook.founding.invitation",
        offer=offer,
        command=command,
        closing=_closing(),
    )


def founding_notice(location: str = "") -> str:
    """첫 턴 주입의 부재 고지 전문 — 사실 · 질문 지시 · 명령 · 종결 절.

    명령이 제 줄에 서는 이유는 이 문면을 받는 쪽이 그것을 **그대로 셸에 붙여**
    쓰기 때문이다. 못 조립했으면 빈 문자열을 내어 부르는 쪽이 침묵하게 한다 —
    실행할 수 없는 «세워라»는 지시가 아니라 소음이다.

    ★**넷째 줄이 «다음 걸음은 없다»를 닫고 설명서를 가리킨다**: 안 닫으면
    에이전트가 존재하지 않는 배선 걸음을 발명하고(모듈 도크의 그 실측 — 설정
    승인 문턱까지 갔다), 부정만 늘리면 남은 칸을 또 추론으로 메운다. 그래서
    «끝이다» 한 절 + 매뉴얼 절대경로 하나다.
    """
    command = founding_command(location)
    if not command:
        return ""
    consent = (
        text("hook.founding.consent_instruction_at", location=location)
        if location else CONSENT_INSTRUCTION
    )
    return text(
        "hook.founding.notice",
        absence=ABSENCE_FACT,
        consent=consent,
        command=command,
        closing=_closing(),
    )


__all__ = [
    "ABSENCE_FACT",
    "CONSENT_INSTRUCTION",
    "LAST_STEP",
    "OFFER_INSTRUCTION",
    "founding_command",
    "founding_invitation",
    "founding_notice",
    "manual_pointer",
]
