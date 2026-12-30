"""FoldMarker — 접힌 자리에 남는 메시지 **한 개**.

접기는 지우기가 아니라 **바꿔 놓기**다: 사라진 대화 자리에 「여기는 접혔고, 그
자리의 항목은 이것들이다」라는 한 줄이 선다. 그 한 줄이 없으면 모델은 자기 앞의
대화가 왜 갑자기 시작되는지 모르고, 접힌 것이 **어디로 갔는지**도 모른다(가서
읽을 번호가 없다).

문면은 셋이고 기계 칸은 같다:

- :meth:`FoldMarker.segment` — 구간 하나가 통째로 접힌 자리.
- :meth:`FoldMarker.search` — 탐색 결과가 접힌 자리(번호가 있을 때만 선다).
- :meth:`FoldMarker.revision` — 그 뒤 판이 바뀐 결과를 대신하는 자리.

★**사람이 읽는 문면과 기계가 읽는 칸을 함께 심는다.** 문면은 모델에게 말하고,
칸은 다음 압축에게 말한다. 다음 판에서 그 자리가 또 접히면 새 마커는 옛 번호들을
**칸에서** 물려받는다 — 문면을 정규식으로 되읽으면 문면을 한 글자 고칠 때마다
이력이 끊긴다.

★**번호가 없으면 없다고 말한다.** 번호를 안 나르는 사건만 있던 구간이 그렇다.
빈 목록을 「[]」로 보여 주거나 숨기는 대신 그 사실을 문면에 적는다 — «번호가
안 보이는 것»과 «번호가 없는 것»은 다른 상태다.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from lncontext.interface_text import text
from lncontext.window.message_formatter import Msg

# 기계가 읽는 칸 둘. 이름에 ``ln_context`` 가 든 것은 호스트의 다른 표식과
# 섞이지 않게 하기 위해서다. ★**문자열은 안 바꾼다** — 지난 판이 심은 칸을 이번
# 판이 못 읽으면 번호 흡수의 사슬이 조용히 끊긴다.
FOLD_MARK_KEY = "_ln_context_documentation_fold"
FOLD_ITEMS_KEY = "_ln_context_folded_items"

# 마커는 지난 작업을 대신하는 문맥 메모다. 대화 중간에 놓이므로 system으로
# 보내면 선두 system만 허용하는 모델 템플릿이 HTTP 400으로 거절한다.
# assistant로 운반하되 출처는 [ln_context]와 기계 칸으로 구분한다.
# user 요청을 만들거나 마커를 선두로 옮겨 원래의 접힘 위치를 잃지 않는다.
MARKER_ROLE = "assistant"

# 세 문면이 공유하는 앞머리 — 칸이 벗겨진 마커를 알아보는 관측이 이것을 본다.
MARKER_PREFIX = "[ln_context] "

# 앞선 판이 마커를 나르던 역할 — 이미 저장된 세션에 그 마커가 남아 있다.
# 이행은 이 역할이고 **문면이 여섯 마커 꼴 중 하나와 정확히
# 맞는** 메시지만 건드린다 — 일반 system 지시를 일괄 바꾸는 것이 아니다.
LEGACY_MARKER_ROLE = "system"

# 문면 여섯은 카탈로그의 ``fold.*`` 다(번호가 있는 꼴 ⊥ 없는 꼴).


class FoldMarker:
    """접힘 표식 메시지의 조립과 되읽기."""

    # ---------------------------------------------------------------- 조립

    @staticmethod
    def segment(numbers: Sequence[int]) -> Msg:
        """구간 접기의 마커 — 그 구간의 좌표 번호를 싣는다."""
        ordered = sorted(set(numbers))
        return FoldMarker._build(FoldMarker.segment_text(ordered), ordered)

    @staticmethod
    def search(numbers: Sequence[int]) -> Msg:
        """탐색 결과 접기의 마커 — 사라진 결과에 실렸던 번호를 싣는다."""
        ordered = sorted(set(numbers))
        return FoldMarker._build(FoldMarker.search_text(ordered), ordered)

    @staticmethod
    def revision(numbers: Sequence[int]) -> Msg:
        """옛 판 결과를 대신하는 마커 — 그 번호의 판이 바뀌었다고 적는다."""
        ordered = sorted(set(numbers))
        return FoldMarker._build(FoldMarker.revision_text(ordered), ordered)

    @staticmethod
    def _build(text: str, numbers: Sequence[int]) -> Msg:
        return {
            "role": MARKER_ROLE,
            "content": text,
            FOLD_MARK_KEY: True,
            FOLD_ITEMS_KEY: list(numbers),
        }

    # ---------------------------------------------------------------- 문면

    @staticmethod
    def segment_text(numbers: Sequence[int]) -> str:
        if not numbers:
            return MARKER_PREFIX + text("fold.segment_no_numbers")
        return MARKER_PREFIX + text(
            "fold.segment", nodes=_listed(numbers)
        )

    @staticmethod
    def search_text(numbers: Sequence[int]) -> str:
        if not numbers:
            return MARKER_PREFIX + text("fold.search_no_numbers")
        return MARKER_PREFIX + text(
            "fold.search", nodes=_listed(numbers)
        )

    @staticmethod
    def revision_text(numbers: Sequence[int]) -> str:
        if not numbers:
            return MARKER_PREFIX + text("fold.revision_no_numbers")
        return MARKER_PREFIX + text(
            "fold.revision", nodes=_listed(numbers)
        )

    # ---------------------------------------------------------------- 되읽기

    @staticmethod
    def is_marker(msg: Dict[str, Any]) -> bool:
        """이 메시지가 앞선 판(또는 이번 판)의 접힘 마커인가."""
        return bool(msg.get(FOLD_MARK_KEY, False))

    @staticmethod
    def numbers_of(value: Any) -> Tuple[int, ...]:
        """마커가 나르는 항목 번호들 — 모양이 틀리면 빈 것으로 본다.

        여기 실린 값은 지난 판의 **우리 자신**이 심은 것이지만, 그 사이 호스트의
        저장·복원을 지나므로 형태를 다시 확인한다(문자열로 돌아오는 경우가 있다).
        """
        if not isinstance(value, list):
            return ()
        found: List[int] = []
        for item in value:
            if isinstance(item, bool):
                continue
            if isinstance(item, int):
                found.append(item)
            elif isinstance(item, str) and item.strip().isdigit():
                found.append(int(item.strip()))
        return tuple(sorted(set(found)))

    @staticmethod
    def numbers_in(msg: Dict[str, Any]) -> Tuple[int, ...]:
        """이 메시지가 마커라면 그 번호들 — 아니면 빈 것."""
        return FoldMarker.numbers_of(msg.get(FOLD_ITEMS_KEY))

    # ---------------------------------------------------------------- 이행

    @staticmethod
    def is_marker_text(content: str) -> bool:
        """이 문면이 우리 마커 여섯 꼴 가운데 하나와 **정확히** 맞는가.

        기계 칸이 벗겨진 마커(호스트 저장·복원)도 문면으로 알아본다 — 앞머리만
        보는 것이 아니라 번호 자리만 자유로운 전체 꼴을 본다.
        """
        return any(pattern.fullmatch(content) for pattern in _MARKER_PATTERNS)

    @staticmethod
    def is_legacy_role_marker(msg: Dict[str, Any]) -> bool:
        """앞선 판의 역할로 남은 마커인가 — 기계 칸이 있거나 문면이 정확히 맞는 것."""
        if msg.get("role") != LEGACY_MARKER_ROLE:
            return False
        if FoldMarker.is_marker(msg):
            return True
        content = msg.get("content")
        return isinstance(content, str) and FoldMarker.is_marker_text(content)

    @staticmethod
    def migrated_roles(messages: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
        """옛 역할의 마커만 현행 역할로 — 새 리스트와 바꾼 수. 그 밖은 그대로다."""
        migrated: List[Dict[str, Any]] = []
        changed = 0
        for msg in messages:
            if FoldMarker.is_legacy_role_marker(msg):
                copy = dict(msg)
                copy["role"] = MARKER_ROLE
                migrated.append(copy)
                changed += 1
            else:
                migrated.append(msg)
        return migrated, changed

    @staticmethod
    def absorbed(*groups: Iterable[int]) -> Tuple[int, ...]:
        """여러 출처의 번호를 한 벌로 — 흡수는 합집합이다."""
        merged: List[int] = []
        for group in groups:
            merged.extend(group)
        return tuple(sorted(set(merged)))


def _listed(numbers: Sequence[int]) -> str:
    return ", ".join(str(number) for number in numbers)


def _numbered_pattern(key: str) -> "re.Pattern[str]":
    """번호를 싣는 문면 템플릿 → 번호 자리만 자유로운 정규식(그 밖은 글자 그대로)."""
    template = MARKER_PREFIX + text(key, nodes="\0")
    head, _sep, tail = template.partition("\0")
    return re.compile(re.escape(head) + r"[0-9]+(?:, [0-9]+)*" + re.escape(tail))


def _plain_pattern(key: str) -> "re.Pattern[str]":
    """번호 없는 문면 템플릿 → 글자 그대로의 정규식."""
    return re.compile(re.escape(MARKER_PREFIX + text(key)))


_MARKER_PATTERNS: Tuple["re.Pattern[str]", ...] = (
    _numbered_pattern("fold.segment"),
    _plain_pattern("fold.segment_no_numbers"),
    _numbered_pattern("fold.search"),
    _plain_pattern("fold.search_no_numbers"),
    _numbered_pattern("fold.revision"),
    _plain_pattern("fold.revision_no_numbers"),
)
