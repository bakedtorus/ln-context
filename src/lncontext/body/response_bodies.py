"""ResponseBodies — **이 응답에 이미 실은 본문**의 장부.

:class:`~lncontextservice.surface.delivered_bodies.DeliveredBodies` 와 **같은 축이고
범위만 다르다** — 저쪽이 «이번 수명에 건넸는가»를 묻는다면 이쪽은 «이번 응답에
실었는가»를 묻는다. 키도 같은 (번호, 판 서수)를 쓴다.

★**응답 안에서도 같은 본문이 여러 번 선다**(2026-08-14 실측): 한 항목은 이
응답에 두 자격으로 등장할 수 있다 — 제 순위로 선 히트와, 다른 히트가 데려온
인용이다. 인용은 여러 히트가 같은 대상을 가리킬 수 있어 자격의 수만큼 겹친다.
recall 한 응답에서 같은 판의 본문 729자가 **세 번**(독립 히트 하나·인용 둘)
실린 것이 관측된 자리다. 수명 장부는 이것을 못 잡는다 — 첫 실림 안에서 나는
겹침이기 때문이다.

★**판이 다르면 다른 본문이다.** 인용은 «그때-판»을 가리키므로 현행 판과 서수가
다르면 글이 실제로 다르고, 그때는 둘 다 실린다. 키에 판 서수가 있는 이유가
이것이라 :class:`DeliveredBodies` 의 판단과 어긋나지 않는다.

★**차례가 규율이다**(수명 장부에서 그대로 물려받는다): **①장부 판정이 예산보다
먼저** — 뒤에 서면 «안 실었는데 잔액은 줄어든» 자리가 되어 아낀 몫이 뒤 히트에
안 돌아간다. **②실은 것은 적는다** — 전문이든 예산이 자른 앞부분이든 실린 판은 준 것이다.
번호로 여는 get_nodes 는 수명 장부를 보지 않는다.

★**생략은 조용하지 않다**: 비운 자리에는 **어디를 보면 되는지**가
값으로 선다(:meth:`carriage`). 회수는 같은 응답 안이라 비용이 0이다 — 이미 눈앞에
있다.
"""

from __future__ import annotations

from typing import Dict, Optional, Protocol, Tuple

from lncontext.render.section_quotation import SectionQuotation


class LifetimeLedger(Protocol):
    """더 긴 수명의 장부 — 이 장부가 적을 때 함께 적힌다.

    :class:`~lncontextservice.surface.delivered_bodies.DeliveredBodies` 가 이것을
    만족한다. 이름으로만 받는 이유는 층 때문이다 — 본체가 표면을 알면 방향이
    뒤집힌다.
    """

    def remembers(self, item_no: int, ordinal: int) -> bool: ...

    def remembers_whole(self, item_no: int, ordinal: int) -> bool: ...

    def record(self, item_no: int, ordinal: int, *, whole: bool = True) -> None: ...

    def record_read(self, item_no: int, ordinal: int) -> None: ...

    def record_read_part(self, item_no: int, ordinal: int, start: int, end: int, *, last: bool) -> None: ...


class ResponseBodies:
    """(번호 → 이 응답에 실은 판 서수) 하나. 응답 하나와 함께 나고 죽는다."""

    def __init__(self, lifetime: Optional[LifetimeLedger] = None) -> None:
        """*lifetime* 을 주면 **적는 일이 함께 간다**.

        ★근거는 «컨텍스트에 들어간 본문은 어느 경로로 갔든 수명 장부에 적힌다»
        이다. 이 자리가 전파를 지는 이유는 **내보내는 자리가 여기
        하나**이기 때문이다 — 히트로 나가든 인용으로 나가든 조립은 이 장부를
        지나므로, 부르는 쪽마다 따로 적게 하면 오늘처럼 한 경로가 빠진다(인용이
        실어 준 본문이 수명 장부에 안 적혀 다음 대면에 다시 실렸다).
        """
        self._lifetime = lifetime
        self._laid: Dict[int, int] = {}
        self._where: Dict[Tuple[int, int], Tuple[int, int]] = {}

    def remembers(self, item_no: int, ordinal: int) -> bool:
        """이 판의 본문이 **이미 행위자에게 가 있는가** — 두 장부를 함께 본다.

        ★**보는 범위는 적는 범위와 같다**: 적기만 두 장부에 하고
        보기를 이 응답으로만 좁히면 적은 것이 쓰이지 않는 자리가 생긴다 —
        실제로 이미 준 항목이 다른 히트의 **인용**으로 전문이 다시 실려 나갔다.
        접기가 겨누는 것은 자격(히트냐 인용이냐)이 아니라 내용이므로, 어느
        자격으로 등장하든 판정이 같아야 그 틈으로 새지 않는다.
        """
        if self._laid.get(item_no) == ordinal:
            return True
        if self._lifetime is None:
            return False
        return self._lifetime.remembers(item_no, ordinal)

    def record(
        self, item_no: int, ordinal: int, carrier: int, whole_chars: int,
        *, whole_shown: bool = True,
    ) -> None:
        """실었다고 적는다 — *carrier* 는 그 본문을 실어 준 자리의 번호다.

        자기 순위로 선 히트는 *carrier* 가 제 번호이고, 인용으로 실린 것은
        데려온 히트의 번호다. *whole_chars* 를 함께 적는 이유는 **생략 문면이
        저장소를 다시 안 읽게** 하기 위해서다 — 안 싣기로 한 자리에서 조회가
        일어나면 아끼려던 것의 절반이 되돌아온다.
        """
        if whole_shown:
            # «이 응답의 그 자리에 있다»는 전문일 때만 참이다. 잘린 앞부분은 수명 장부에만 적는다 — 그래야
            # 번호로 연 문(get_nodes)이 같은 응답에서 그 node 를 접지 않는다.
            self._laid[item_no] = ordinal
            self._where[(item_no, ordinal)] = (carrier, whole_chars)
        if self._lifetime is None:
            return
        if whole_shown:
            self._lifetime.record(item_no, ordinal)
        else:
            self._lifetime.record(item_no, ordinal, whole=False)

    def holds_whole(self, item_no: int, ordinal: int) -> bool:
        """이 판의 **전문**이 이 응답이나 이 문맥에 나갔는가 — 잘린 앞부분은 아니다."""
        if self._laid.get(item_no) == ordinal:
            return True
        return self._lifetime is not None and self._lifetime.remembers_whole(item_no, ordinal)

    def whole_bodies(self) -> Tuple[Tuple[int, int], ...]:
        """이 응답이 전문으로 실은 (번호, 판 서수) 전부."""
        return tuple(self._where)

    def carriage(
        self,
        item_no: int,
        ordinal: int,
        known_chars: Optional[int] = None,
    ) -> SectionQuotation:
        """생략한 자리에 서는 **값들** — 왜 비었고 어디를 보면 되는가.

        ★**접은 장부가 상태를 고른다**: 이 응답이 접었으면 글은 같은
        응답 안에 있으므로 어느 자리인지를 말하고(``shown_in_this_response`` +
        실어 준 번호), 수명이 접었으면 이 응답에 없으므로 그 사실만 말한다
        (``shown_this_lifetime``). 수명 장부는 크기를 안 쥐므로 뒤쪽의 크기는
        부르는 쪽이 **이미 읽어 둔** 길이(*known_chars*)뿐이고, 없으면 미상으로
        남는다 — 그 길이를 채우려고 안 싣기로 한 자리에서 저장소를 읽으면 아끼려던
        것의 절반이 되돌아온다.
        """
        found = self._where.get((item_no, ordinal))
        if found is None:
            return SectionQuotation.shown_this_lifetime(
                ordinal, whole_chars=known_chars
            )
        carrier, whole_chars = found
        return SectionQuotation.shown_in_this_response(
            whole_chars=whole_chars,
            ordinal=ordinal,
            # 제 순위로 선 자리는 번호가 같아 싣지 않는다(같은 값의 사본이다).
            carrier_no=None if carrier == item_no else carrier,
        )
