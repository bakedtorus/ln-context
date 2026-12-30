"""DocumentChunking — 문서를 조각들로 가르는 규칙.

★**왜 가르나**: 파일 하나에 벡터 하나면 임베더가 **머리 ~900자만** 본다
(실측 — 전문 벡터와 머리 900자 벡터의 코사인 **1.0000**). 이 저장소
문서의 **90%**가 그 머리를 넘고, 사용자가 든 **440KB 소설**이면 벡터가 덮는
것이 **0.6%**다. *"조금 나아지나"*가 아니라 **표현 단위가 성립하지 않는다**.

## 두 종류의 경계 — 하나는 공짜, 하나는 계약을 산다

| 경계 | 성질 | 처리 |
|---|---|---|
| **heading** | *진짜* 의미 경계 — 문장이 그 위를 안 넘는다 | 그냥 가른다 |
| **창(우리가 임의로 자르는 자리)** | 문장·문단을 **가른다** | ★**겹친다** |

★**겹침은 취향이 아니라 계약이다**: 창 `W`·겹침 비율 `O`면 인접 두
창의 교집합이 `W·O`이므로 — **길이 `L ≤ W·O`인 단위는 반드시 어느 한 조각에
온전히 들어간다.** 그래서 `O`는 *"얼마나 겹칠까"*가 아니라 **"온전히 지키고
싶은 최대 단위 ÷ 창"**이다. 기본값(`W=900`·`O=0.2`)은 **180자 문장 보장**이고,
겹침 0에선 경계를 가로지르는 12건이 **12건 모두** 어느 조각에도 온전히 안
들어갔다(실측).

★**산문 서사 해석자를 안 만들어도 되는 이유**(사용자 처방): 형식이 없는 글에서
*의미 경계를 맞히려* 애쓰는 대신 **경계를 여럿 두어 맞힐 필요를 없앤다**.
값싸고 실패 모드가 좁다(=잴 수 있다).

★**창을 좁힐 수 있다**(:meth:`narrowed`): 인코더가 거절하면 상수를 박는 대신
**거절이 말해 줄 때** 좁힌다 — 512토큰이 한국어로는 ~900자, 영어로는 훨씬 긴
글이라 자 단위 상수는 언어마다 손해가 다르다.

여기 없는 것: **code=AST**(다른 축·다음 칸) · 요약(mip-map
상위 층은 *찾아가는 층*이고 여기는 **인용하는 층**이다).
"""

from __future__ import annotations

import re
from typing import Dict, List

from lnsealedrecord.document_chunk import DocumentChunk

# 인코더가 실제로 보는 크기(한국어 실측: ~900자에서 512토큰).
# ★**공개인 이유**: 이 눈금을 **계승하는** 자리가 색인 밖에 있다 — 요지 사다리의
# 묶음 자(:class:`~lncontext.body.gist_ladder.GistLadder`). 그쪽은 임베드를
# 하지 않으므로 이 수를 임베딩 조건으로 쓰지 않지만, «한 번에 읽는 크기»의 눈금이
# 두 벌이 되면 한쪽이 조용히 낡으므로 베끼지 않고 여기서 읽는다.
INDEX_WINDOW = 900

# 지키려는 최대 단위 ÷ 창 = 180자 문장 보장(실측 표본의 질의가 62~178자).
_OVERLAP = 0.2

_HEADING = re.compile(r"^(#{1,6}) (.*)$", re.M)


class DocumentChunking:
    """문서 텍스트 → 조각들 (heading으로 가르고, 넘치면 겹쳐 자른다)."""

    def __init__(
        self, window: int = INDEX_WINDOW, overlap: float = _OVERLAP
    ) -> None:
        self._window = window
        self._overlap = overlap

    def pieces(self, text: str) -> List[DocumentChunk]:
        """*text*를 색인 단위 조각들로 가른다(빈 대목은 안 낸다).

        heading이 없는 글(산문·코드)은 통째로 한 절이 되고, 창을 넘으면 그
        안에서 겹치며 갈린다 — 형식이 없어도 계약은 그대로 산다.
        """
        return _distinct([
            piece
            for section in _sections(text)
            for piece in self._divided(section)
        ])

    def sections(self, text: str) -> List[DocumentChunk]:
        """*text*의 **절들**(창으로 자르기 전 · heading 경계 그대로).

        ★인용 층이 쓴다: 색인은 창까지 내려가지만 **인용의 단위는
        절**이다(계약 §1.4의 *«절 N자 중 M자»*가 그 눈금이다). 절을 짓는
        규칙·라벨 규약은 여기 하나뿐이라, 인용이 자기 몫으로 다시 가르면
        라벨이 갈려 앵커가 어긋난다(같은 규약을 두 곳이 쓰면 곧 둘이 된다).
        """
        return _distinct(_sections(text))

    def narrowed(self) -> "DocumentChunking":
        """창을 **절반으로** 좁힌 같은 규칙(임베더가 거절했을 때).

        겹침은 *비율*이라 그대로 두면 보장 길이도 절반이 된다 — 정직히
        줄어드는 것이고, 그 자리에선 인코더가 더 못 삼키는 것이 사실이다.
        """
        return DocumentChunking(max(1, self._window // 2), self._overlap)

    def _divided(self, section: DocumentChunk) -> List[DocumentChunk]:
        body = section.text()
        if not body.strip():
            return []
        if len(body) <= self._window:
            return [section]
        parts = self._windows(body)
        return [
            section.part(order, len(parts), part)
            for order, part in enumerate(parts, start=1)
        ]

    def _windows(self, body: str) -> List[str]:
        """겹치며 나아가는 창들 — 마지막이 끝에 닿으면 거기서 멈춘다.

        앞 창이 이미 본문 끝을 덮었으면 뒤 창은 **순전히 중복**이라 벡터만
        늘린다(겹침의 비용은 여기서 새지 않게 한다).
        """
        step = max(1, int(self._window * (1.0 - self._overlap)))
        reach = len(body) - self._window + step
        return [
            body[start:start + self._window]
            for start in range(0, len(body), step)
            if start == 0 or start < reach
        ]


def _distinct(pieces: List[DocumentChunk]) -> List[DocumentChunk]:
    """라벨이 되풀이되면 번호를 붙인다 — 색인 키가 (path, region)이라서다.

    같은 라벨 둘을 그대로 두면 뒤엣것이 앞엣것을 **조용히 덮는다**. 유실을
    로그도 없이 내는 자리라 여기서 미리 가른다.
    """
    counts: Dict[str, int] = {}
    numbered: List[DocumentChunk] = []
    for piece in pieces:
        seen = counts.get(piece.region(), 0) + 1
        counts[piece.region()] = seen
        numbered.append(piece if seen == 1 else piece.repeated(seen))
    return numbered


def _sections(text: str) -> List[DocumentChunk]:
    """heading 경계로 가른 절들 — 라벨은 **제목 계보**(`절 > 소절`).

    계보를 쓰는 이유: `## 결과`만으로는 *무엇의* 결과인지 모른다. 자리
    좌표는 소환의 답이 **판정이 아니라 입구**이기 위한 조건이다
    (트리거의 조건 = 도달성).
    """
    marks = list(_HEADING.finditer(text))
    if not marks:
        return [DocumentChunk("", text)]
    bounds = [mark.start() for mark in marks] + [len(text)]
    lead = [DocumentChunk("", text[:bounds[0]])] if bounds[0] else []
    trail: List[str] = []
    sections: List[DocumentChunk] = []
    for mark, stop in zip(marks, bounds[1:]):
        trail = trail[:len(mark.group(1)) - 1] + [mark.group(2).strip()]
        sections.append(
            DocumentChunk(" > ".join(trail), text[mark.start():stop])
        )
    return lead + sections
