"""surface_response — 표면 응답의 **한 봉투**.

모든 표면이 같은 봉투를 쓴다. 받는 쪽이 «성공이냐 거절이냐»를 표면마다 다른
모양으로 읽지 않게 하는 것이 첫째 이유이고, 둘째가 더 중요하다: **만료 고지가
성공·거절 양쪽에 똑같이 실려야** 하기 때문이다(셋째 loud 표면). 봉투가
갈리면 그 고지도 언젠가 한쪽에서만 실린다.

칸은 다섯이고 **빈 칸은 실리지 않는다**:

- ``ok`` — 성립했나. 늘 실린다. 판정이라 비어 있음으로 대신할 수 없다.
- ``notices`` — 이번 호출에서 덜 일어난 것들. 있을 때만. **값 객체의
  배열**이다: 종류 한 칸과 그 종류가 쥔 값들이고, 문장은 도구 설명이
  나른다.
- ``result`` ⊥ ``rejection`` ⊥ ``fault`` — 셋 중 많아야 하나가 차고, 찬 것만
  실린다.

★**문 이름이 봉투에 없다**: 성공에는 원래 없었고, 거절과 사고에는
``rejection``·``fault`` 안의 ``tool`` 칸이 이미 답한다 — 두 자리에 두면 그중
하나가 낡는다.

★**«칸이 없어진 것»이 아니라 «빈 채로 안 실리는 것»이다**: 사고가 나면 그 칸이
차고, 차면 실린다. 사고를 응답 봉투로 답한다는 결정이 정한 것은
**사고가 갈 자리**이지 사고가 없을 때의 표기가 아니다.

★**``rejection`` 과 ``fault`` 는 다른 칸이다**: 거절은 «안 되는
이유를 알고 답하는» 도메인의 답이고 사고는 예상 밖의 예외 — 코드의 병이다. 한 칸에
뭉개면 «요청을 고쳐 다시»와 «이건 고쳐질 요청이 아니다»가 구별되지 않는다
(:mod:`~lncontextservice.surface.surface_fault`).
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

from lncontext.body.notice import Notice


def _notices(notices: Sequence[Notice]) -> List[Dict[str, Any]]:
    """고지들 → 실리는 꼴. 값 객체가 제 꼴을 알므로 여기서 짓지 않는다."""
    return [one.as_dict() for one in notices]


def with_notices(envelope: Dict[str, Any], notices: Sequence[Notice]) -> Dict[str, Any]:
    """이미 지은 봉투에 고지를 덧붙인다 — 같은 종류가 이미 실렸으면 그 고지는 더하지 않는다.

    문을 감싼 자리(:func:`~lncontextservice.surface.tool_catalog.build_conversation_catalog`)가 문 뒤에서 고지를
    더하는 한 자리다. 같은 종류를 두 번 실으면 한 사실이 한 응답에 두 번 선다.
    """
    if not notices:
        return envelope
    standing = envelope.get("notices")
    present = {one.get("kind_tag") for one in standing} if isinstance(standing, list) else set()
    added = [one.as_dict() for one in notices if one.kind not in present]
    if added:
        envelope["notices"] = [*(standing if isinstance(standing, list) else ()), *added]
    return envelope


def answered(
    surface: str, result: Mapping[str, Any], notices: Sequence[Notice]
) -> Dict[str, Any]:
    """성립한 응답 하나 — 문 이름도 빈 칸도 싣지 않는다."""
    del surface
    envelope: Dict[str, Any] = {"ok": True, "result": dict(result)}
    if notices:
        envelope["notices"] = _notices(notices)
    return envelope


def refused(
    surface: str, rejection: Mapping[str, Any], notices: Sequence[Notice]
) -> Dict[str, Any]:
    """거절된 응답 하나 — 고지는 **그대로 실린다**."""
    del surface
    envelope: Dict[str, Any] = {"ok": False, "rejection": dict(rejection)}
    if notices:
        envelope["notices"] = _notices(notices)
    return envelope


def faulted(
    surface: str, fault: Mapping[str, Any], notices: Sequence[Notice]
) -> Dict[str, Any]:
    """**사고**가 난 응답 하나 — 거절 칸은 없다(다른 층이므로).

    고지를 여기서도 싣는 이유는 성공·거절과 같다 — 고지가 응답 종류에 따라
    빠지면 언젠가 «아무도 안 본 만료»가 생긴다.
    """
    del surface
    envelope: Dict[str, Any] = {"ok": False, "fault": dict(fault)}
    if notices:
        envelope["notices"] = _notices(notices)
    return envelope
