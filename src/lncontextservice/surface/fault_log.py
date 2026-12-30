"""FaultLog — 저장소 **옆에** 쌓이는 사고 열  결정).

사고 하나가 JSON 한 줄로 append 된다(``.ln_context/fault.log.<slot>``). 응답이 즉시
보이게 하는 몫을 진다면(:mod:`~lncontextservice.surface.surface_fault`) 이쪽은 **세션을
넘어 남는** 몫을 진다 — 실측으로 CC의 MCP 로그는 살아 있는 서버의 stderr만 잡고,
그마저 캐시라 오래 남지 않는다.

★**왜 DB의 표가 아니라 파일인가**(결정의 근거): **DB 형태가 병인 사고는 DB에
못 쌓인다.** 2026-08-13 사고가 정확히 그 부류였다 — 옛 저장소에 ``cause`` 칸이
없어 죽었는데, 같은 논리로 «사고 표»도 그 저장소엔 없었을 것이므로 사고 기록 자체가
또 죽었을 것이다. 파일은 그 의존을 지지 않는다. 덧붙여 사고 기록은 쓰기라서 DB에
두면 단일 라이터 규율·롤백 순서·«사고 로그 쓰기의 실패»를 삼키는 폴백까지 함께
들여야 한다 — 사고 하나를 남기려고 조용한 자리를 하나 만드는 셈이다.

★**파일은 슬롯 블록으로 유계다**: 한 저장소에 stdio MCP
서버 여럿과 공용 서버가 함께 덧붙이므로 회전은 :class:`~lncontextservice.operational_space.
slot_block_log.SlotBlockLog` 가 sidecar 잠금 아래 다음 슬롯을 비우는 것으로 하고, 슬롯
수와 블록 상한은 저장소 옆 ``log_retention.json``(없으면 기본값)이 정한다. 응답의
``traceback_file`` 은 사고의 줄이 놓일 슬롯 파일이다
(:meth:`~lncontextservice.operational_space.slot_block_log.SlotBlockLog.next_line_path`).

★**줄은 글 인자의 값을 싣지 않는다**: 사고 줄 하나는 시각, 도구
이름, 거절 코드(code·reason_tag), node 번호인 인자의 값, 나머지 인자의 이름과 길이, 그리고 예외의
종류와 메시지와 예외 사슬의 고리마다의 종류, 메시지, traceback 프레임을 싣는다. gist, body, query
같은 글 인자의 값은 싣지 않는다 — lnctx 로그는 동작을 정한 상태 값과 좌표를 싣고 내용을 싣지
않으며, 재현에 내용이 필요하면 권한 있는 사람이 좌표로 저장소에서 꺼낸다. 예외 메시지는
저장소가 봉인 저장소이든 아니든 싣는다. 고리의 값은 :class:`~lncontextservice.surface.surface_fault.SurfaceFault`
가 짓고 이 모듈은 그 값을 줄에 옮길 뿐이다 — 사슬이 그룹의 구성원까지 따라가고 고리 수에 상한을 두어
넘친 수를 ``omitted_link_count`` 로 내는 일도 그 모듈의 것이다. 그래서 응답의
``traceback_file`` 은 프레임이 든 줄의 파일을 가리킨다.

★**이 모듈의 실패는 절대 전파하지 않는다** — 여기서 예외가 새면 사고 위의 사고가
되어 원래 사고를 덮는다. 못 쓰면 그 사실을 stderr로 loud하게 말하고 만다. 폴백
금지의 예외가 아니다: **가라앉는 것이 없기 때문이다** — 원래 사고는 이미
응답과 stderr 두 곳에 서 있고, 여기서 못 적었다는 사실 자체도 로그로 뜬다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from lncontextservice.operational_space.log_retention import FAULT_LOG_SETTING, LogRetention
from lncontextservice.operational_space.slot_block_log import SlotBlockLog
from lncontextservice.surface.surface_fault import SurfaceFault

logger = logging.getLogger(__name__)

FAULT_LOG_NAME = "fault.log"
# node 번호인 인자의 이름 꼴 — 하나는 ``…_no``(정수), 여럿은 ``…_nos``(정수 목록)다. 번호는
# 글이 아니므로 값 그대로 싣는다.
NODE_NUMBER_SUFFIX = "_no"
NODE_NUMBERS_SUFFIX = "_nos"


def has_local_store_file(database_path: Optional[str]) -> bool:
    """저장소 파일 자리가 있는 경로인가 — ``None``·빈 문자열·``:`` 로 시작하는 꼴(``:memory:``)은 파일이 없다.

    사고 열이 저장소 옆에 설 자리가 있는지를 :meth:`FaultLog.beside` 가 이것으로 가른다.
    """
    return bool(database_path and not database_path.startswith(":"))


class FaultLog:
    """사고 한 건을 append 하는 자리 — 없는 자리(메모리 저장소)면 조용히 없다.

    *path* 는 로그의 이름 자리(슬롯의 접두)다. ``log_retention.json`` 은 그 이름 자리의
    디렉터리(저장소 옆)에서 찾는다 — 없으면 기본 한도다.
    """

    def __init__(self, path: Optional[Path]) -> None:
        self._path = path
        self._log: Optional[SlotBlockLog] = None

    @classmethod
    def beside(cls, database_path: str) -> "FaultLog":
        """저장소 파일 **옆**에 선다 — ``:memory:`` 면 자리가 없다(파일이 없으므로).

        자리가 없는 것과 «쓰기에 실패했다»는 다른 사실이다. 전자는 시험·in-process
        의 정상 형태라 조용하고(호출자가 파이썬이라 예외를 그대로 본다), 후자는
        loud하게 뜬다.
        """
        if not has_local_store_file(database_path):
            return cls(None)
        return cls(Path(database_path).resolve().parent / FAULT_LOG_NAME)

    def path_text(self) -> Optional[str]:
        """사고의 줄이 놓일 슬롯 파일 — 응답의 ``traceback_file`` 이다.

        슬롯을 읽지 못하거나 설정 파일이 틀리면 그 사실을 error 로 올리고 로그의 이름
        자리를 답한다 — 이것은 가리킴일 뿐이고, 같은 실패는 :meth:`record` 에서 다시
        loud하게 뜬다(사고 응답을 사고 위의 사고로 덮지 않는다).
        """
        if self._path is None:
            return None
        try:
            return str(self.log().next_line_path())
        except Exception as unlocatable:  # noqa: BLE001 — 도크의 그 자리다.
            logger.error(
                "the slot of the next fault line could not be told — %s (%s); "
                "the response names the log itself", self._path, unlocatable,
            )
            return str(self._path)

    def log(self) -> SlotBlockLog:
        """이 사고 열의 슬롯 블록 로그 — 설정 파일이 틀리면 올린다."""
        if self._path is None:
            raise ValueError("this fault log has no place (an in-memory store)")
        if self._log is None:
            retention = LogRetention.in_directory(self._path.parent)
            self._log = SlotBlockLog(self._path, retention.limits_of(FAULT_LOG_SETTING))
        return self._log

    def record(
        self,
        fault: SurfaceFault,
        arguments: Optional[Mapping[str, Any]] = None,
    ) -> None:
        """사고 한 줄 — **어떤 예외도 밖으로 내보내지 않는다**(모듈 도크)."""
        if self._path is None:
            return
        try:
            line = json.dumps(
                self._entry(fault, arguments), ensure_ascii=False
            )
            self.log().append_line(line)
        except Exception as unwritable:  # noqa: BLE001 — 도크의 그 자리다.
            logger.error(
                "could not append the fault to its file — %s (%s) · the "
                "fault itself stands in the response and in this log: %s",
                self._path,
                unwritable,
                fault.statement(),
            )

    @staticmethod
    def _entry(
        fault: SurfaceFault, arguments: Optional[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """사고 한 줄의 값 — 글 인자의 값은 없고, 예외의 종류·메시지·프레임은 고리마다 있다."""
        refusal = fault.refusal()
        numbers, lengths = _argument_facts(arguments)
        entry: Dict[str, Any] = {
            "at": fault.at,
            "tool": fault.surface,
            "code": refusal.code,
            "reason_tag": refusal.values["reason_tag"],
            "node_nos": numbers,
            "argument_lengths": lengths,
        }
        entry.update(fault.trace_values())
        logger.debug(
            "fault line — tool=%s · %d node-number arguments · %d other arguments by length · "
            "%d chain links · %d links omitted",
            fault.surface, len(numbers), len(lengths), len(entry["chain"]),
            entry.get("omitted_link_count", 0),
        )
        return entry


def _node_number(name: str, value: Any) -> bool:
    """*value* 가 node 번호(하나 또는 목록)인 인자인가 — 이름 꼴과 값의 꼴이 둘 다 맞아야 한다."""
    if name.endswith(NODE_NUMBER_SUFFIX):
        return isinstance(value, int) and not isinstance(value, bool)
    if name.endswith(NODE_NUMBERS_SUFFIX):
        return isinstance(value, (list, tuple)) and all(
            isinstance(one, int) and not isinstance(one, bool) for one in value
        )
    return False


def _length_of(value: Any) -> int:
    """인자 하나의 길이 — 글은 글자 수, 목록·사전은 원소 수, 그 밖은 JSON 철자의 길이다."""
    if isinstance(value, str):
        return len(value)
    if isinstance(value, (list, tuple, dict)):
        return len(value)
    return len(json.dumps(value, ensure_ascii=False, default=repr))


def _argument_facts(
    arguments: Optional[Mapping[str, Any]]
) -> Tuple[Dict[str, Any], Dict[str, int]]:
    """인자를 (node 번호 → 값, 나머지 → 길이) 둘로 — 글의 값은 어느 쪽에도 남지 않는다."""
    numbers: Dict[str, Any] = {}
    lengths: Dict[str, int] = {}
    for name, value in (arguments or {}).items():
        key = str(name)
        if _node_number(key, value):
            numbers[key] = list(value) if isinstance(value, (list, tuple)) else value
        else:
            lengths[key] = _length_of(value)
    return numbers, lengths
