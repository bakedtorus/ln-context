"""HookJournal — 훅이 삼킨 것을 **저장소 옆에 크게 적는** 자리.

훅의 규율은 «무슨 일이 있어도 exit 0»이다(:mod:`~lncontextservice.hooks`). 그 규율만
있으면 모든 실패가 조용해지므로, 규율의 나머지 반쪽이 여기다 — 삼킨 예외는 사슬의
고리마다 종류와 프레임으로 ``.ln_context/hooks.log.<slot>`` 에 눕는다.

★**실패 줄은 사고 줄(:mod:`~lncontextservice.surface.fault_log`)의 꼴을 따른다**.
:meth:`HookJournal.failure` 는 예외로 :class:`~lncontextservice.surface.surface_fault.SurfaceFault` 를 지어
``traceback`` 칸에 ``trace_values`` (고리마다 종류, 메시지, 프레임)를 싣고, ``error`` 칸에 «종류: 메시지»를
싣는다 — 저장소 옆의 일지이든 stderr 일지이든 같다.

:class:`~lncontextservice.surface.fault_log.FaultLog` 와 같은 자리·같은 이유이되 다른
파일이다: 그쪽은 **서버가 산 채로** 겪은 사고의 열이고 이쪽은 **단발 프로세스**가
겪은 것이다. 한 파일에 섞으면 «서버가 이상한가 훅이 이상한가»가 줄마다 갈려,
가장 자주 묻게 될 질문에 답하려면 매번 필터가 필요해진다.

★**자리가 없으면 stderr로 간다**: 저장소를 못 찾은 실패가 가장 흔한데(훅이 다른
프로젝트에서 헛돌 때) 그 실패는 정의상 «저장소 옆»에 못 적힌다. 그때 침묵하면 이
층 전체가 검증 불가가 되므로 stderr가 받는다 — CC의 훅 로그가 그것을 잡는다.

★**파일은 슬롯 블록으로 유계다**: 단발 프로세스 여럿이 같은
로그에 덧붙이므로 회전은 :class:`~lncontextservice.operational_space.slot_block_log.SlotBlockLog`
가 sidecar 잠금 아래 다음 슬롯을 비우는 것으로 하고, 슬롯 수와 블록 상한은 저장소 옆
``log_retention.json``(:class:`~lncontextservice.operational_space.log_retention.LogRetention`
— 없으면 기본값)이 정한다. 새 블록의 실패는 error 로그로 뜨고 줄은 현재 블록에 계속
눕는다. 설정 파일이 틀리면 줄은 그 사유와 함께 stderr 로 간다(조용히 기본값으로 접지
않는다).

★**여기서 나는 예외는 절대 전파하지 않는다** — 일지 쓰기의 실패가 원래 실패를
덮으면 사고 위의 사고가 된다. 가라앉는 것은 없다: 못 적었다는 사실은 stderr가
말하고, 원래 사고는 그 문면에 함께 실린다.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

from lncontextservice.operational_space.log_retention import (
    HOOK_JOURNAL_SETTING,
    LogRetention,
)
from lncontextservice.operational_space.slot_block_log import SlotBlockLog
from lncontextservice.surface.surface_fault import SurfaceFault

logger = logging.getLogger(__name__)

JOURNAL_FILE_NAME = "hooks.log"


class HookJournal:
    """훅 한 프로세스의 일지 — 저장소 옆(없으면 stderr).

    *path* 는 로그의 이름 자리(슬롯의 접두)다. *retention_directory* 는
    ``log_retention.json`` 을 찾을 저장소 디렉터리이고, 없으면 기본
    한도를 쓴다. *setting_key* 는 그 설정 파일에서 이 일지의 키다.
    """

    def __init__(
        self,
        path: Optional[Path],
        hook: str,
        retention_directory: Optional[Path] = None,
        setting_key: str = HOOK_JOURNAL_SETTING,
    ) -> None:
        self._path = path
        self._hook = hook
        self._retention_directory = retention_directory
        self._setting_key = setting_key
        self._log: Optional[SlotBlockLog] = None

    @classmethod
    def beside(cls, database_path: Optional[str], hook: str) -> "HookJournal":
        """저장소 파일 **옆**에 선다 — 자리가 없으면 stderr 일지다.

        ``:memory:`` 와 «저장소를 못 찾음»이 같은 답으로 접히는 것은 의도다:
        둘 다 «적을 파일이 없다»이고, 그 상태에서 해야 할 일은 하나뿐이다.
        """
        if not database_path or database_path.startswith(":"):
            return cls(None, hook)
        directory = Path(database_path).resolve().parent
        return cls(directory / JOURNAL_FILE_NAME, hook, directory, HOOK_JOURNAL_SETTING)

    def path_text(self) -> Optional[str]:
        """로그의 이름 자리 — 슬롯 파일은 ``<이것>.<slot>`` 이다."""
        return None if self._path is None else str(self._path)

    def log(self) -> Optional[SlotBlockLog]:
        """이 일지의 슬롯 블록 로그 — 자리가 없으면 ``None``. 설정이 틀리면 올린다."""
        if self._path is None:
            return None
        if self._log is None:
            if self._retention_directory is None:
                logger.debug(
                    "hook journal %s has no store beside it; "
                    "the default log retention holds",
                    self._path,
                )
                retention = LogRetention.defaults()
            else:
                retention = LogRetention.in_directory(self._retention_directory)
            self._log = SlotBlockLog(self._path, retention.limits_of(self._setting_key))
        return self._log

    # ------------------------------------------------------------------ 쓰기

    def note(self, message: str) -> None:
        """관측 한 줄 — 실패가 아니어도 남긴다(무엇이 언제 왔나가 실측이다)."""
        self._write({"at": time.time(), "hook": self._hook, "note": message})

    def failure(self, message: str, error: BaseException) -> None:
        """삼킨 예외 한 건 — 사슬의 고리마다 종류, 메시지, 프레임을 싣는다.

        줄을 짓다 난 예외도 밖으로 내보내지 않는다(모듈 도크) — 그때는 종류만 실은 줄과 그 사유가 눕는다.
        """
        at = time.time()
        try:
            self._write(self._failure_entry(at, message, error))
        except Exception as unbuildable:  # noqa: BLE001 — 도크의 그 자리다.
            logger.error(
                "hook journal %s: the failure line could not be built (%s); only the exception "
                "kind is written", self._path, type(unbuildable).__name__,
            )
            self._write(
                {
                    "at": at,
                    "hook": self._hook,
                    "failure": message,
                    "error": type(error).__name__,
                    "journal_fault": "the failure line could not be built — "
                    f"{type(unbuildable).__name__}",
                }
            )

    # ------------------------------------------------------------------ 내부

    def _failure_entry(self, at: float, message: str, error: BaseException) -> Dict[str, Any]:
        """실패 한 줄의 값 — 설계의 꼴: ``error`` 는 «종류: 메시지», ``traceback`` 은 trace_values."""
        fault = SurfaceFault.of(surface=self._hook, error=error, at=at)
        trace = fault.trace_values()
        entry: Dict[str, Any] = {
            "at": at,
            "hook": self._hook,
            "failure": message,
            "error": fault.detail(),
            "traceback": trace,
        }
        logger.debug(
            "hook journal failure line — hook=%s · %d chain links",
            self._hook, len(trace["chain"]),
        )
        return entry

    def _write(self, entry: object) -> None:
        """JSON 한 줄 — **어떤 예외도 밖으로 내보내지 않는다**(모듈 도크)."""
        try:
            line = json.dumps(entry, ensure_ascii=False)
        except Exception as unserializable:  # noqa: BLE001 — 도크의 그 자리다.
            line = json.dumps(
                {
                    "at": time.time(),
                    "hook": self._hook,
                    "failure": "the journal line could not be serialised "
                    f"as JSON — {unserializable}",
                },
                ensure_ascii=False,
            )
        try:
            log = self.log()
            if log is None:
                self._to_stderr(line)
                return
            log.path().parent.mkdir(parents=True, exist_ok=True)
            log.append_line(line)
        except Exception as unwritable:  # noqa: BLE001 — 도크의 그 자리다.
            self._to_stderr(
                f"{line}  (the journal file could not be written — "
                f"{self._path}: {unwritable})"
            )

    @staticmethod
    def _to_stderr(line: str) -> None:
        """stderr는 마지막 채널이라 여기서마저 죽으면 남길 자리가 없다."""
        try:
            sys.stderr.write(line + "\n")
        except Exception:  # noqa: BLE001 — 더 갈 곳이 없다.
            pass
