"""CompressionContext — 압축 한 번이 나르는 것 전부. 필터가 공유하는 자리.

담는 것은 다섯이다: **설정 한 벌**(끝까지 그대로 흐르는 그 객체)·**내부 눈금의
잔존 목표**·**공유 장부**(예산·편집 대장)·**계산된 창 유래 사실**(배치·
파일 최신성·접근점 구간 표)·**저장소를 아는 포트**. 그리고 블록 순회 중에는 지금
앉은 블록의 축들.

★**필터는 이 자리를 직접 뒤지지 않는다.** 블록 필터는 :class:`~lncontext.window.
block_axes.BlockAxes` 로 받은 것만 쓰고, 창 전체를 다루는 밸브만 이 자리에서
필요한 것을 꺼낸다. «아무나 무엇이든 꺼내는 가방»이 되는 순간 «누가 무엇에
의존하는가»를 아무도 못 답한다.

★**설정은 재조립되지 않는다**: 여기 앉은 :class:`~lncontext.window.window_config.
WindowConfig` 는 엔진이 받은 그 객체 그대로다.
"""

from __future__ import annotations

from typing import List, Optional

from lncontext.window.access_segment_table import AccessSegmentTable
from lncontext.window.block_axes import BlockAxes
from lncontext.window.compression_window import CompressionWindow
from lncontext.window.earned_budget import EarnedBudget
from lncontext.window.file_recency_table import FileRecencyTable
from lncontext.window.item_coordinate_port import (
    ItemCoordinatePort,
    UnavailableItemCoordinatePort,
)
from lncontext.window.masked_splicer import MaskedSplicer
from lncontext.window.message_formatter import MessageFormatter, Msg
from lncontext.window.message_splicer import MessageSplicer
from lncontext.window.message_view import MessageView
from lncontext.window.splice_manifest import SpliceManifest
from lncontext.window.window_config import WindowConfig


class CompressionContext:
    """압축 한 번의 공유 자리 — 상태는 사적, 접근은 행동으로."""

    def __init__(
        self,
        messages: List[Msg],
        config: WindowConfig,
        formatter: MessageFormatter,
        budget: EarnedBudget,
        target_tokens: int,
        port: Optional[ItemCoordinatePort] = None,
    ) -> None:
        self._messages = messages
        self._config = config
        self._formatter = formatter
        self._budget = budget
        self._target_tokens = target_tokens
        # 포트가 안 주어진 자리는 «저장소를 못 연 자리»와 **같은 모양**으로 선다
        # 엔진의 기본값과 같은 규율이다(좌표 층은 무동작하고 그 사유가 적힌다).
        self._port: ItemCoordinatePort = (
            port if port is not None
            else UnavailableItemCoordinatePort("port not injected")
        )
        self._manifest = SpliceManifest()
        self._window: Optional[CompressionWindow] = None
        self._recency: Optional[FileRecencyTable] = None
        self._segments: Optional[AccessSegmentTable] = None
        self._axes: Optional[BlockAxes] = None

    # ------------------------------------------------------------ 들고 온 것

    def messages(self) -> List[Msg]:
        """분할 전의 전체 메시지 열 — 분할기만 읽는다."""
        return self._messages

    def config(self) -> WindowConfig:
        return self._config

    def formatter(self) -> MessageFormatter:
        return self._formatter

    def budget(self) -> EarnedBudget:
        return self._budget

    def target_tokens(self) -> int:
        """내부 계수기 눈금으로 환산된 잔존 목표 — 0이면 모른다는 뜻."""
        return self._target_tokens

    def manifest(self) -> SpliceManifest:
        return self._manifest

    def port(self) -> ItemCoordinatePort:
        """저장소를 아는 유일한 문 — 분할기가 구간 표를 세울 때 묻는다."""
        return self._port

    # -------------------------------------------------------- 분할기가 눕힌 것

    def install(
        self,
        window: CompressionWindow,
        recency: FileRecencyTable,
        segments: AccessSegmentTable,
    ) -> None:
        """분할 결과와 창 유래 표 둘을 한 번에 눕힌다.

        셋을 따로 눕히는 문을 두지 않는 이유: 표는 분할과 **같은 순간의** 창을
        본 것이어야 한다. 따로 두면 어느 하나만 갱신된 상태가 생길 수 있고, 그
        어긋남은 「가끔 엉뚱한 것이 stale로 잡힌다」로만 드러난다.
        """
        self._window = window
        self._recency = recency
        self._segments = segments

    def window(self) -> CompressionWindow:
        """분할된 창 — 분할기가 반드시 먼저 돈다(없으면 구조 위배)."""
        if self._window is None:
            raise RuntimeError(
                "the window is not seated yet — the splitter "
                "(is_splitter) did not run at the head of the chain"
            )
        return self._window

    def recency(self) -> FileRecencyTable:
        if self._recency is None:
            raise RuntimeError(
                "the file recency table is not seated yet — the splitter"
                " runs first"
            )
        return self._recency

    def segments(self) -> AccessSegmentTable:
        if self._segments is None:
            raise RuntimeError(
                "the access segment table is not seated yet — the splitter"
                " runs first"
            )
        return self._segments

    # ------------------------------------------------------------ 블록 순회

    def seat_block(self, block: List[Msg]) -> BlockAxes:
        """블록 하나에 읽기·쓰기 축을 앉히고 그 한 벌을 낸다.

        블록마다 **한 번만** 세운다 — 필터마다 각자 세우면 같은 리스트 위에
        서로 다른 편집 권한이 여럿 생겨 예산 장부가 갈린다.
        """
        base = MessageSplicer(
            block, self._budget, self._manifest, self._formatter
        )
        axes = BlockAxes(
            MessageView(block, self._formatter),
            MaskedSplicer(base),
            self.recency(),
            self.segments(),
            self._port,
        )
        self._axes = axes
        return axes

    def block_axes(self) -> Optional[BlockAxes]:
        """지금 앉은 블록의 축 — 블록 순회 밖에서는 ``None``."""
        return self._axes

    def clear_block(self) -> None:
        """블록 순회를 닫는다 — 이후의 밸브는 창 전체를 본다."""
        self._axes = None

    # ------------------------------------------------------------ 전창 권한

    def full_window_splicer(self) -> MessageSplicer:
        """창 전체(보호구역 포함)를 편집하는 권한 — 밸브만 부른다.

        마스크가 없다: 밸브가 겨누는 것은 정확히 «지금 자리를 차지한 보호된
        내용»이라, 마스크를 씌우면 밸브가 할 일이 사라진다. 대신 **무엇을**
        건드릴지는 밸브가 스스로 좁힌다(도구 결과만·큰 것부터).
        """
        return MessageSplicer(
            self.window().grant_full_context(),
            self._budget,
            self._manifest,
            self._formatter,
        )
