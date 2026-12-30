"""SurfaceFault — **설계 안 된 실패** 하나 (.

거절이 아니다. :class:`~lncontextservice.surface.surface_rejection.SurfaceRejection`
(형식층)도 :class:`~lncontext.body.write_rejection.WriteRejection`(본체)도
«안 되는 이유»를 미리 알고 문장으로 답하는 **도메인의 답**이다. 이쪽은 아무도
예상하지 않은 예외 — 코드의 병이다. 그래서 거절 코드 공간에 섞지 않는다(섞으면
«요청을 고쳐 다시»와 «이건 고쳐질 요청이 아니다»가 한 어휘에 뭉개진다).

★**왜 이 값이 생겼나**(2026-08-13 실 사고): dogfood 저장소의 첫 재배치가 옛 스키마
때문에 ``OperationalError`` 로 죽었고, 그 예외가 아무 데서도 안 잡혀 **서버 프로세스
까지** 내려갔다. 결과가 역설적이었다 — 규칙 13이 원한 «시끄러운 실패»가 사용자
표면에서는 가장 조용한 실패가 됐다. CC에 남은 것은 «Connection closed» 한 줄뿐이고
(실측: CC의 MCP 로그는 **살아 있는** 서버의 stderr만 잡는다 — 죽는 순간의 traceback
은 파이프가 함께 닫혀 유실된다), 무엇이 왜 안 됐는지는 어디에도 없었다.

그래서 결정: **잡아서 loud하게 응답에 싣고 서버는 산다.** 쓰기는 op이
트랜잭션을 롤백하므로 살아남은 프로세스가 오염된 상태를 이어 쓰지 않는다.

응답에 traceback을 싣지 않는 이유는 소음이 아니라 **자리**다 — 표면의 몫은
«무엇이·왜·다음 문»이고, 프레임은 사고 줄(:mod:`~lncontextservice.surface.fault_log`)과 서버
로그(stderr)가 진다. 응답은 그 줄의 파일을 가리켜 둘을 잇는다.

★**고리마다 종류, 메시지, 프레임을 따로 쥔다**. 프레임은 예외 사슬
(``__cause__``·``__context__``)의 고리마다 그 예외의 종류와 ``traceback.format_tb`` 의 줄로 짓고,
메시지는 고리의 머리와 ``message`` 칸에 따로 싣는다. 사고 줄, 서버 로그, hooks.log는 저장소가 봉인
저장소이든 아니든 고리마다 종류, 메시지, 프레임을 싣는다 — lnctx의 동작은 본문 내용이 아니라 상태 값으로
갈리므로 로그가 싣는 것은 동작을 정한 상태와 좌표이고, 예외 메시지는 대부분 그 상태 정보다.
응답의 ``detail`` 은 종류와 메시지를 싣는다.

★**사슬은 ExceptionGroup의 구성원까지 따라가고 고리 수에 상한이 있다**. 그룹 고리 다음에
``exceptions`` 의 구성원을 차례로 따라가고, 구성원마다 그 자신의 사슬(``__cause__``·``__context__``·안쪽 그룹)을
깊이 우선으로 이은 뒤 그룹 자신의 원인으로 돌아간다. 구성원 고리의 relation은 ``member`` 이고 그룹 안의 순번
(``exceptions`` 안의 자리, 0부터)을 함께 쥔다. 고리는 한 사고에 :data:`CHAIN_LINK_MAX` 개까지 싣고, 넘친 고리의
수는 사고 줄의 ``omitted_link_count`` 와 서버 로그 글의 한 줄로 낸다. «같은 예외를 두 번 만나면 멈춘다»는 규칙은
구성원 고리에도 그대로다.

★**이미 실은 예외를 다시 만나면 되짚기 고리를 남긴다**. 그룹의 두 구성원이 같은 원인을 쥐거나,
except 안에서 잡은 예외를 구성원으로 넣은 그룹이 그 예외를 context로도 쥐거나, 사슬이 순환하면, 그 자리에
고리 하나를 싣는다. 되짚기 고리는 그 자리의 relation(구성원이면 순번)과 종류, 그리고 처음 실은 고리의 사슬 안
자리(``same_as_link``, 0부터)를 쥐고, 프레임과 메시지는 쥐지 않으며, 그 예외에서 더 걷지 않는다. 되짚기 고리도
:data:`CHAIN_LINK_MAX` 상한에 센다. 서버 로그 글의 머리는 ``[cause] Kind (same as link N)`` 꼴이다.
"""

from __future__ import annotations

import logging
import traceback
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    REASON_INTERNAL_FAULT,
    REFUSAL_NOT_RECOVERABLE,
)
from lncontextservice.surface.response_wire import refusal_dict
from lncontextservice.surface.wire_time import time_text

logger = logging.getLogger(__name__)

# 사고의 응대는 «이 요청으로는 못 고친다» 하나다 — 종류를 나누는 것은 «예상한
# 실패»의 일이고, 사고는 정의상 예상 밖이라 미리 갈라 둘 축이 없다. 갈리는 것은
# ``detail`` 이 싣는 예외 클래스와 메시지다.
FAULT_CODE = REFUSAL_NOT_RECOVERABLE


# 사슬의 고리가 앞 고리와 맺은 관계 — 터진 예외 자신, ``__cause__``(raise … from), ``__context__``(처리 중 다시 남).
LINK_RAISED = "raised"
LINK_CAUSE = "cause"
LINK_CONTEXT = "context"
# 그룹(``BaseExceptionGroup``)의 ``exceptions`` 에 든 구성원 하나.
LINK_MEMBER = "member"

# 한 사고가 싣는 고리의 상한 — 넘친 고리는 싣지 않고 그 수만 낸다.
CHAIN_LINK_MAX = 64


@dataclass(frozen=True)
class FaultLink:
    """예외 사슬의 고리 하나 — 종류, 메시지, 메시지 없는 프레임 줄(``traceback.format_tb``).

    *member_index* 는 relation이 ``member`` 인 고리에만 있다 — 그 그룹의 ``exceptions`` 안의 자리(0부터)다.
    *same_as_link* 는 되짚기 고리에만 있다 — 같은 예외를 처음 실은 고리의 사슬 안 자리(0부터)이고, 그 고리는
    프레임과 메시지를 쥐지 않는다.
    """

    relation: str
    kind: str
    message: str
    frames: Tuple[str, ...]
    member_index: Optional[int] = None
    same_as_link: Optional[int] = None


@dataclass(frozen=True)
class FaultChain:
    """한 사고의 고리들 — 상한까지 실은 고리와, 상한을 넘어 싣지 않은 고리의 수."""

    links: Tuple[FaultLink, ...]
    omitted_link_count: int = 0


def _link_of(error: BaseException, relation: str, member_index: Optional[int]) -> FaultLink:
    return FaultLink(
        relation=relation,
        kind=type(error).__name__,
        message=str(error),
        frames=tuple(traceback.format_tb(error.__traceback__)),
        member_index=member_index,
    )


def _back_reference_of(
    error: BaseException, relation: str, member_index: Optional[int], same_as_link: int
) -> FaultLink:
    """이미 실은 예외를 다시 만난 자리의 고리 — 프레임과 메시지 없이 처음 고리의 자리를 가리킨다."""
    return FaultLink(
        relation=relation,
        kind=type(error).__name__,
        message="",
        frames=(),
        member_index=member_index,
        same_as_link=same_as_link,
    )


def chain_links(error: BaseException, link_max: int = CHAIN_LINK_MAX) -> FaultChain:
    """*error* 와 그 사슬의 고리들 — 터진 예외가 먼저이고 원인 쪽으로 간다.

    ``traceback`` 이 사슬을 따르는 규칙 그대로다: ``__cause__`` 가 있으면 그것이고, 없으면
    ``__suppress_context__`` 가 거짓일 때만 ``__context__`` 다. 그룹이면 그 고리 다음에 ``exceptions`` 의
    구성원을 차례로, 구성원마다 그 자신의 사슬을 깊이 우선으로 이은 뒤 그룹 자신의 원인으로 돌아간다.
    같은 예외를 두 번 만나면 그 자리에 처음 고리를 가리키는 되짚기 고리 하나를 싣고 그 예외에서 더 걷지 않는다 —
    그래서 순환 사슬도 끝난다. 고리는 되짚기 고리까지 세어 *link_max* 개까지 싣고, 넘친 고리는 세기만 한다.
    재귀 대신 명시 stack으로 걸어 깊은 사슬에서도 재귀 한도에 닿지 않는다.
    """
    links: List[FaultLink] = []
    omitted = 0
    # 이미 만난 예외 → 처음 실은 고리의 자리(상한을 넘쳐 싣지 않았으면 None). 고리는 앞에서부터만 차므로, 처음
    # 만남이 상한을 넘쳤다면 그 뒤의 되짚기도 반드시 넘친다 — 실린 되짚기는 언제나 실린 고리를 가리킨다.
    seen: Dict[int, Optional[int]] = {}
    # (예외, 앞 고리와의 관계, 구성원 순번) — 꺼낸 순서가 곧 고리의 순서다.
    pending: List[Tuple[BaseException, str, Optional[int]]] = [(error, LINK_RAISED, None)]
    while pending:
        current, relation, member_index = pending.pop()
        if id(current) in seen:
            first_position = seen[id(current)]
            if len(links) < link_max and first_position is not None:
                links.append(_back_reference_of(current, relation, member_index, first_position))
            else:
                omitted += 1
            continue
        if len(links) < link_max:
            seen[id(current)] = len(links)
            links.append(_link_of(current, relation, member_index))
        else:
            seen[id(current)] = None
            omitted += 1
        # stack이므로 나중에 갈 것을 먼저 쌓는다: 그룹 자신의 원인, 그다음 구성원을 거꾸로.
        if current.__cause__ is not None:
            pending.append((current.__cause__, LINK_CAUSE, None))
        elif current.__context__ is not None and not current.__suppress_context__:
            pending.append((current.__context__, LINK_CONTEXT, None))
        if isinstance(current, BaseExceptionGroup):
            members = current.exceptions
            for index in range(len(members) - 1, -1, -1):
                pending.append((members[index], LINK_MEMBER, index))
    if omitted:
        logger.debug(
            "fault chain capped — %d links kept, %d further links omitted (cap %d)",
            len(links), omitted, link_max,
        )
    return FaultChain(links=tuple(links), omitted_link_count=omitted)


def _link_values(link: FaultLink) -> Dict[str, Any]:
    """고리 하나의 사고 줄 값 — 관계, 종류, 메시지, 프레임."""
    values: Dict[str, Any] = {"relation": link.relation, "kind": link.kind}
    if link.member_index is not None:
        values["member_index"] = link.member_index
    if link.same_as_link is not None:
        # 되짚기 고리는 처음 고리의 자리만 싣는다 — 프레임과 메시지는 그 고리에 있다.
        values["same_as_link"] = link.same_as_link
        return values
    values["message"] = link.message
    values["frames"] = list(link.frames)
    return values


def _link_heading(link: FaultLink) -> str:
    """고리 하나의 머리 — 관계(구성원이면 순번)와 종류, 그리고 메시지가 있으면 메시지.

    되짚기 고리는 메시지 대신 처음 고리의 자리를 싣는다: ``[cause] Kind (same as link N)``.
    """
    relation = link.relation if link.member_index is None else f"{link.relation} {link.member_index}"
    if link.same_as_link is not None:
        return f"[{relation}] {link.kind} (same as link {link.same_as_link})"
    if not link.message:
        return f"[{relation}] {link.kind}"
    return f"[{relation}] {link.kind}: {link.message}"


@dataclass(frozen=True)
class SurfaceFault:
    """표면 하나에서 터진 예상 밖의 예외."""

    surface: str
    kind: str
    message: str
    links: Tuple[FaultLink, ...]
    at: float
    log_path: Optional[str] = None
    omitted_link_count: int = 0

    @classmethod
    def of(
        cls,
        surface: str,
        error: BaseException,
        at: float,
        log_path: Optional[str] = None,
    ) -> "SurfaceFault":
        """예외 하나를 값으로 — 사슬의 고리마다 종류·메시지·프레임을 따로 쥔다."""
        chain = chain_links(error)
        return cls(
            surface=surface,
            kind=type(error).__name__,
            message=str(error),
            links=chain.links,
            at=at,
            log_path=log_path,
            omitted_link_count=chain.omitted_link_count,
        )

    def statement(self) -> str:
        """한 줄 — **로그의 것**이다(응답은 값만 싣는다).

        카탈로그가 지지 않는다: 사고의 한 줄은 우리가 stderr에서 읽는 관측이고,
        부르는 쪽이 만나는 자리는 :meth:`refusal` 의 값들이다.
        """
        return f"{self.surface} — {FAULT_CODE} — {self.detail()}"

    def logged_text(self) -> str:
        """서버 로그의 사고 글 — :meth:`statement` 와 사슬의 고리마다 머리와 프레임.

        고리의 순서는 터진 예외가 먼저다. 상한을 넘어 싣지 않은 고리가 있으면 그 수를 끝의 한 줄로
        낸다. 되짚기 고리는 머리 한 줄만 낸다 — 프레임은 처음 고리 아래에 있다.
        """
        lines = [self.statement()]
        for link in self.links:
            lines.append(_link_heading(link))
            if link.same_as_link is None:
                lines.append("".join(link.frames).rstrip("\n"))
        if self.omitted_link_count:
            lines.append(
                f"({self.omitted_link_count} further chain links omitted: "
                f"a fault carries at most {CHAIN_LINK_MAX} chain links)"
            )
        return "\n".join(lines)

    def trace_values(self) -> Dict[str, Any]:
        """사고 줄에 드는 예외의 값 — 종류, 메시지, 고리마다의 값.

        상한을 넘어 싣지 않은 고리가 있을 때만 ``omitted_link_count`` 가 그 수를 싣는다.
        """
        values: Dict[str, Any] = {"kind": self.kind, "message": self.message}
        values["chain"] = [_link_values(link) for link in self.links]
        if self.omitted_link_count:
            values["omitted_link_count"] = self.omitted_link_count
        return values

    def detail(self) -> str:
        """``ExceptionType: message`` — 사고를 식별하는 한 값.

        메시지가 빈 예외(``raise RuntimeError``)는 종류만 남는다 — 없는 말을
        «(no message)» 같은 자리표시자로 지어내면 그것이 메시지로 읽힌다.
        """
        return f"{self.kind}: {self.message}" if self.message else self.kind

    def refusal(self) -> Refusal:
        """사고 하나의 거절 값 — 거절과 **같은 꼴**로 선다.

        프레임을 응답에 싣지 않는 이유는 소음이 아니라 **자리**다 — 프레임은 사고
        줄과 서버 로그가 지고, 응답의 ``traceback_file`` 은 그 프레임이 든 사고 줄의
        파일(:mod:`~lncontextservice.surface.fault_log`)을 가리켜 둘을 잇는다.
        """
        values: Dict[str, Any] = {
            "reason_tag": REASON_INTERNAL_FAULT,
            # 시각은 표면의 한 꼴로 나간다 — 응답이 내는 다른
            # 시각들과 같은 문자열이라 사고의 순간을 그 열에 놓고 볼 수 있다.
            "at_time": time_text(self.at),
            "detail": self.detail(),
        }
        if self.log_path is not None:
            # 자리가 없으면 칸도 없다 — «파일이 없다»를 문장으로 채우면 경로를
            # 기대하는 소비처가 그 문장을 경로로 읽는다.
            values["traceback_file"] = self.log_path
        return Refusal(case="internal_fault", values=values)

    def as_dict(self) -> Dict[str, Any]:
        """응답에 실리는 꼴 — 거절 봉투와 같은 ``{tool, faults}``."""
        return {
            "tool": self.surface,
            # 거절과 같은 출구를 지난다 — 사고의 fault도 제 경우의 대처법 문단을 싣는다.
            "faults": [refusal_dict(self.refusal())],
        }
