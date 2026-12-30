"""classify_tier — 형식 사실을 **압축 유효성의 등급**으로 옮긴다.

역할 분리: 호스트 스키마를 읽어 «도구 종류 목록 + 전부 문서인가»를 내는 것은
포맷터의 몫이고, 그 형식 사실을 압축 정책의 눈금(T0–T3)으로 구분하는 것이
여기다. 그래서 이 모듈은 도구 이름도 경로도 파싱하지 않는다 — **호스트 무관**.

등급의 뜻:

| 등급 | 무엇 | 정책 |
|---|---|---|
| T0 | 평문(도구 없음) | 대화 자체 — 접지 않는다 |
| T1 | 일반 도구 | 유지 가치 낮음 — 툴콜 접기의 첫 순서 |
| T2 | 비-문서 파일 조작 | 예산 압박에서 접는다(stale 먼저) |
| T3 | 문서(.md) 조작 | 경로별 최신본만 남긴다 |

집계 우선순위가 곧 판단이다: 일반 도구가 **하나라도** 있으면 메시지 전체를 T1로
본다(일반 도구를 동반한 턴은 파일 조작만 있는 턴과 유지 가치가 다르다), 그 외
파일 조작은 문서 여부로 T3/T2가 갈린다.

★**T4(todo)는 은퇴했다.** 추적 단위가 항목이 된 뒤로 호스트 todo 리스트의 종료
여부는 유지 가치의 눈금이 아니다 — 그 리스트는 **일반 도구 결과**가 되어 툴콜
접기와 뼈대 프룬이 다룬다. 소비처가 없는 등급을 「나중에 쓸지 몰라」로 남기면
그것이 곧 유령 눈금이다.
"""

from __future__ import annotations

from typing import Sequence

TIER_PLAIN = "T0"
TIER_GENERAL = "T1"
TIER_FILE = "T2"
TIER_DOC = "T3"

# 포맷터가 내는 구조적 종류의 어휘 — ``tool_kinds`` 의 값과 **같아야** 한다.
KIND_GENERAL = "general"
KIND_FILE = "file"


def classify_tier(
    tool_kinds: Sequence[str], all_paths_are_docs: bool
) -> str:
    """구조 사실 → 압축 등급. 순수 함수 — 스키마를 안 읽는다."""
    if not tool_kinds:
        return TIER_PLAIN
    if KIND_GENERAL in tool_kinds:
        return TIER_GENERAL
    return TIER_DOC if all_paths_are_docs else TIER_FILE
