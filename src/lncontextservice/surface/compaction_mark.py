"""CompactionMark — 옛 판의 훅이 저장소 옆에 남기던 **전역** context epoch 표식.

★**새 판은 이 표식을 찍지 않는다**. epoch 는 세션의 것이라
:class:`~lncontextservice.surface.session_state.SessionStateFile` 에 세션별 번호로 간다.
이 모듈이 남은 이유는 둘이다 — 세션을 모르는 시험·in-process 무대의 어댑터
(:class:`~lncontextservice.surface.delivered_bodies.CompactionMarkEpochs`)와, 새 서버가
옛 훅의 표식만 보이는 혼합 배선을 **감지**해 세션 추적 미지원으로 드러내는 일
(:class:`~lncontextservice.surface.session_epochs.SessionEpochSource`). 옛 표식을 어느
세션의 신호로도 바꾸지 않는다.

실제 의미는 물리 세션 시작과 compact·clear 뒤의 가상 세션 시작을 함께 가리키는
«모델 문맥의 노출 세대»다. resume처럼 전사가 그대로 돌아온 자리는
새 epoch가 아니므로 찍지 않는다.

훅과 서버는 별 프로세스다. Claude Code의 `PreCompact`와 Codex의
`SessionStart(source=compact)` 훅은 stdin으로 payload를 받는 단발 프로세스라 MCP
클라이언트가 아니고, 서버에게 직접 말할 창구가 없다. 그래서 신호는 **파일**로
간다 — :class:`~lncontextservice.surface.fault_log.FaultLog` 가 «저장소 옆»에 사는 것과
같은 자리, 같은 이유(이 신호는 사건이 아니라 운용 파일이라 판 열·백업에 닿을
자리가 아니고, 잃어도 다음 압축이 다시 남긴다).

★**지우지 않고 읽기만 한다.** 표식을 소비(삭제)하면 같은 저장소를 문 CC 세션이
둘일 때 먼저 읽은 쪽이 신호를 가져가 버린다. 대신 각 서버가 «내가 마지막에 본
시각»을 자기 안에 들고 **더 새로우면 참**으로 답한다 — 그러면 세션 여럿이 같은
표식을 각자 한 번씩 본다. 남의 세션의 압축이 내 장부까지 비우는 일이 생기지만
그것은 **무해한 과잉**이다(전문을 한 번 더 싣는 비용뿐).

★**못 읽으면 «새 epoch가 있었다»고 답한다**: 표식을 읽을 수 없을 때
«없었다»로 접으면 장부가 낡은 채로 계속 살아 본문이 조용히 빠진다. 반대로 «있었다»
쪽으로 틀리면 전문을 한 번 더 싣는 것으로 끝난다 — 틀릴 방향이 정해져 있는 자리다.
그 사실은 loud 로그로 뜬다.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Optional

from lnportableio.text_file import read_text, write_text

logger = logging.getLogger(__name__)

COMPACTION_MARK_NAME = "compaction.mark"


class CompactionMark:
    """context epoch 표식 파일 하나 — 훅·어댑터가 찍고 서버가 읽는다."""

    def __init__(self, path: Optional[Path]) -> None:
        self._path = path

    @classmethod
    def beside(cls, database_path: str) -> "CompactionMark":
        """저장소 파일 **옆**에 선다 — 메모리 저장소면 자리가 없다.

        자리가 없는 것은 시험·in-process의 정상 형태라 조용하다(그 무대에는
        호스트 압축 자체가 없다).
        """
        if not database_path or database_path.startswith(":"):
            return cls(None)
        return cls(Path(database_path).resolve().parent / COMPACTION_MARK_NAME)

    def path_text(self) -> Optional[str]:
        return None if self._path is None else str(self._path)

    # ------------------------------------------------------------------ 쓰기

    def stamp(self, now: float, trigger: str = "") -> bool:
        """새 context epoch가 열렸음을 찍는다 — 성공했으면 참.

        **덮어쓴다**(append 아님): 필요한 것은 «마지막 압축이 언제였나» 하나이고,
        열로 쌓으면 아무도 안 읽는 파일이 자란다. 실패는 loud 로그 + 거짓이며
        **예외를 밖으로 내보내지 않는다** — 호스트 문맥 전이는 우리 없이도
        진행돼야 한다.
        """
        if self._path is None:
            return False
        try:
            line = json.dumps(
                {"at": now, "trigger": trigger}, ensure_ascii=False
            )
            write_text(self._path, line + "\n")
            return True
        except Exception as unwritable:  # noqa: BLE001 — 도크의 그 자리다.
            logger.error(
                "context epoch mark could not be written — %s (%s); the "
                "server does not know a new context opened and may not "
                "re-send bodies it has already sent",
                self._path,
                unwritable,
            )
            return False

    # ------------------------------------------------------------------ 읽기

    def stamped_at(self) -> Optional[float]:
        """표식의 시각 — 없으면 ``None``, **못 읽으면 지금**(있었던 것으로 친다).

        «없다»와 «못 읽겠다»는 다른 사실이다. 앞은 훅이 아직 안 물렸거나 압축이
        아직 없었다는 정상 상태이고, 뒤는 관측 실패라 안전한 쪽(압축 있었음)으로
        답하며 loud하게 뜬다.
        """
        if self._path is None:
            return None
        try:
            if not self._path.exists():
                return None
            payload = json.loads(read_text(self._path))
            at = payload.get("at")
            if not isinstance(at, (int, float)):
                raise ValueError(
                    f"the 'at' field is not a number: {at!r}"
                )
            return float(at)
        except Exception as unreadable:  # noqa: BLE001 — 도크의 그 자리다.
            logger.error(
                "context epoch mark could not be read — %s (%s); answering "
                "as if a new context opened (being wrong only costs sending "
                "the full text once more)",
                self._path,
                unreadable,
            )
            return time.time()
