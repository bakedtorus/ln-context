"""FileRecencyTable — 경로별 **마지막 op의 순서**. 창을 한 번 훑어 만든다.

v0.2는 「이 파일 조작이 최신인가」를 intake 원장(vault)에 물었다. 0.3 본체에는
intake가 없으므로 그 답을 **창 자체에서 계산한다**: 창의 모든 파일 도구 호출을
한 번 훑어 «경로 → 가장 나중 op의 순서» 표를 만들고, 그보다 앞의 같은 경로 op를
낡은 것으로 본다.

★**한 번만 만든다.** 분할 직후 계산해 컨텍스트에 눕히고, 필터들은 그것을 읽기만
한다. 필터마다 다시 훑으면 (가) 창 크기 × 필터 수의 재스캔이 붙고 (나) 앞선
필터가 지운 뒤의 창을 훑게 되어 **같은 물음에 자리마다 다른 답**이 나온다 —
지워졌다고 해서 그 조작이 없던 일이 되는 것은 아니다.

★**op 범위는 넓게, 질의는 좁게.** 표는 포맷터가 내는 파일 op **전부**(patch
포함)로 짓는다. 무엇을 최신성의 근거로 칠지는 묻는 쪽의 정책이다 — 툴콜 그룹은
read/write만 묻고 문서 stale은 전부 묻는다. 표가 정책을 미리 좁히면 그 정책을
바꿀 때 표를 고쳐야 하고, 그러면 다른 소비처가 조용히 함께 바뀐다.
"""

from __future__ import annotations

import logging
from typing import Dict, Mapping, Sequence

from lncontext.window.message_formatter import MessageFormatter, Msg
from lncontext.window.message_ordinal import UNKNOWN_ORDINAL, ordinal_of

logger = logging.getLogger(__name__)


class FileRecencyTable:
    """경로 → 그 경로를 마지막으로 만진 메시지의 순서."""

    def __init__(self, latest: Mapping[str, int]) -> None:
        self._latest: Dict[str, int] = dict(latest)

    @classmethod
    def of(
        cls, messages: Sequence[Msg], formatter: MessageFormatter
    ) -> "FileRecencyTable":
        """창 전체를 한 번 훑어 표를 만든다(순서가 이미 찍혀 있어야 한다)."""
        latest: Dict[str, int] = {}
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            ordinal = ordinal_of(msg)
            if ordinal == UNKNOWN_ORDINAL:
                continue
            for path, _op in formatter.file_operations(msg):
                key = path.strip()
                if not key:
                    continue
                if latest.get(key, UNKNOWN_ORDINAL) < ordinal:
                    latest[key] = ordinal
        logger.debug("file recency table — %d paths", len(latest))
        return cls(latest)

    def is_superseded(self, ordinal: int, path: str) -> bool:
        """*ordinal* 의 이 경로 조작이 더 나중 것에 밀렸는가.

        표에 없는 경로는 밀리지 않았다(우리가 아는 한 그것이 유일한 조작이다).
        순서를 모르는 메시지도 밀리지 않았다고 본다 — 판정 불가를 «낡음»으로
        접으면 모르는 것이 먼저 지워진다.
        """
        if ordinal == UNKNOWN_ORDINAL:
            return False
        key = path.strip()
        if not key:
            return False
        return self._latest.get(key, UNKNOWN_ORDINAL) > ordinal

    def paths(self) -> int:
        """표가 아는 경로 수 — 로그와 시험이 읽는 규모."""
        return len(self._latest)

    def latest_of(self, path: str) -> int:
        """그 경로의 마지막 op 순서 — 모르면 :data:`UNKNOWN_ORDINAL`."""
        return self._latest.get(path.strip(), UNKNOWN_ORDINAL)
