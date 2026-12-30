"""BlockAxes — 블록 필터 하나가 받는 **요구사항 한 벌**.

블록 필터는 컨텍스트를 뒤지지 않는다. 「내 데이터가 여기 있나」를 필터마다 묻기
시작하면 그 물음의 답이 자리마다 조금씩 달라지고, 없을 때의 처신도 갈린다.
대신 문지기가 한 번 모아 넘기고(:class:`~lncontext.window.block_axis_filter.
BlockAxisFilter`), 필터는 받은 것만 가지고 일한다.

다섯 가지다:

- **읽는 축**(:class:`~lncontext.window.message_view.MessageView`) — 블록을
  겉면 열로 본다.
- **쓰는 축**(:class:`~lncontext.window.masked_splicer.MaskedSplicer`) —
  보호구역을 거부하는 편집 권한.
- **파일 최신성 표** — 창 유래(:class:`~lncontext.window.file_recency_table.
  FileRecencyTable`).
- **접근점 구간 표** — 창 유래(:class:`~lncontext.window.access_segment_table.
  AccessSegmentTable`).
- **항목 좌표 포트** — 도구의 **부류 판정**을 위해서다. 부류는 저장소 없이도
  답하는 물음이라(:mod:`~lncontext.window.item_coordinate_port`) 표가 불가로
  서 있어도 툴콜 접기의 접근점 면제와 탐색 마커는 그대로 선다.

가운데 둘은 **창 전체**에서 계산된 사실이라 블록마다 다시 구하지 않는다. 블록만
보고 「이 파일이 최신인가」를 답하면 다른 블록의 조작이 안 보여서 낡은 것이
최신으로 둔갑한다.
"""

from __future__ import annotations

from lncontext.window.access_segment_table import AccessSegmentTable
from lncontext.window.file_recency_table import FileRecencyTable
from lncontext.window.item_coordinate_port import ItemCoordinatePort
from lncontext.window.masked_splicer import MaskedSplicer
from lncontext.window.message_view import MessageView


class BlockAxes:
    """블록 하나에 앉은 읽기·쓰기 축과 창 유래 표 둘, 그리고 포트."""

    def __init__(
        self,
        view: MessageView,
        splicer: MaskedSplicer,
        recency: FileRecencyTable,
        segments: AccessSegmentTable,
        port: ItemCoordinatePort,
    ) -> None:
        self._view = view
        self._splicer = splicer
        self._recency = recency
        self._segments = segments
        self._port = port

    def view(self) -> MessageView:
        return self._view

    def splicer(self) -> MaskedSplicer:
        return self._splicer

    def recency(self) -> FileRecencyTable:
        return self._recency

    def segments(self) -> AccessSegmentTable:
        return self._segments

    def port(self) -> ItemCoordinatePort:
        return self._port
