"""히트 응답 어휘 {관련·무관·보완·probe·이유·갈음}과 그 간선·절차 대응 (마지막 문단).

**응답은 임의다** — 무응답은 거절 사유가 아니고, «무관»(봤고 관계없음)과
무응답(판단 없음)은 ``presented`` ∖ ``answered`` 차집합으로 구별된다.
임의성은 «답 안 해도 된다»이지 «본 적 없는 것에 답해도 된다»가 아니다(R10).

**대응은 하나뿐이다**(마지막): 관련 → related 연결 · 보완 → 병립(보완)
간선 · 무관 → 무간선(사건에만 남는 감사 재료) · probe·이유 → 역할(probe·reason)을 단 인용 간선 · 갈음 → 같은
확정의 supersede(근거가 있어야 선다). 히트 응답이 그대로 간선으로 눕기 때문에 링크 짓는 노동이 따로 없다(계약).

«이미 다룸»은 이 어휘에 **없다** — 등록을 진행하며 «이미 다뤄졌다»는 자기모순이라
그 판단의 표현 자리는 **취소**다(4).
«충돌»도 없다(2026-08-11 삭제 — 모순 판정은 시스템의 일이 아니다).
"""

from __future__ import annotations

from typing import Tuple

from lncontext.interface_text import (
    RELATION_COMPLEMENTS,
    RELATION_PROBE,
    RELATION_REASON,
    RELATION_RELATED,
    RELATION_REPLACES,
    RELATION_TOKENS,
    RELATION_UNRELATED,
)

# ★토큰의 정본은 카탈로그다(:mod:`lncontext.interface_text`) — 이
# 모듈이 쥐는 것은 «세 답이 각각 어느 간선으로 눕는가»의 대응이다.

# 관련 — 인용 간선이 눕는다(원인·배경).
RELATED = RELATION_RELATED
# 무관 — 봤고 관계없음. 간선 0·사건에만 남는다.
UNRELATED = RELATION_UNRELATED
# 보완 — 병립(보완) 간선이 눕는다(같은 태그·같은 현재 부모 R21).
COMPLEMENT = RELATION_COMPLEMENTS

# probe — 그것이 이 node가 기대는 probe 결과다. cited_nos와 같은 인용 간선에 역할 probe가 붙는다.
PROBE = RELATION_PROBE
# 이유 — 그것이 이 node를 쓰게 한 이유나 원인이다. 인용 간선에 역할 reason이 붙는다.
REASON = RELATION_REASON
# 갈음 — 이 node가 그것이 정한 것을 바꾼다. 같은 확정이 근거와 함께 그것을 물린다.
REPLACES = RELATION_REPLACES

HIT_RESPONSE_VOCABULARY: Tuple[str, ...] = RELATION_TOKENS
