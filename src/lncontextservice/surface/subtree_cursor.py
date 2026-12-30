"""SubtreeCursor — get_subtree 재개 좌표의 봉인과 개봉.

좌표는 넷에 결속한다: **저장소 binding**(데이터베이스 파일의 실경로) · **트리
세대**(:class:`~lncontext.body.tree_state_watermark.TreeStateWatermark` — 사건 열
넷의 끝과 접기 규칙의 판) · **원질의**(기점·상태 필터·stage 필터·깊이·노드 상한·글자 예산) · **순회 위치**.
부르는 쪽에게는 불투명 문자열 하나(``next_cursor_text``)이고 그대로 되돌려 받는다.

★**서명이 결속을 진다**: 문자열은 ``<본문>.<서명>`` 이고 서명은 HMAC-SHA256이다.
키는 **서버 수명 하나**의 임의값이고(:func:`process_cursor_key`) 서명 재료에 저장소
binding이 들어가므로, 다른 저장소의 좌표 · 손댄 좌표 · **이전 서버 수명의 좌표**는
모두 서명 검증에서 떨어진다. 셋은 구별하지 않는다 — 어느 것이든 «이 좌표로는 못
잇는다»이고 응대는 FIX_ARGUMENT(``cursor_text``)다: 좌표를 빼고 첫 페이지부터
다시 부른다. 트리 세대만 다른 온전한 좌표는 서명이 통과하므로 따로 START_OVER
(``tree_changed``)로 갈린다 — 그 판정은 이 모듈이 아니라 부르는 쪽이 진다(세대는
본체가 안다).

이 모듈은 본체도 wire도 모른다 — 값 넷을 받아 문자열을 내고, 문자열을 받아 값
넷을 낸다(명시 인자·바깥 상태 없음 · 키만 프로세스 수명의 값이다).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import secrets
import threading
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

from lncontext.body.stage_id import StageId
from lncontext.body.tree_state_watermark import TreeStateWatermark

logger = logging.getLogger(__name__)

# 봉인 꼴의 판 — 꼴이 바뀌면 옛 좌표는 개봉에서 떨어진다(조용히 다르게 읽지 않는다).
# 2 = 트리 세대가 인용 역할 사건의 끝과 접기 규칙의 판까지 싣는 꼴.
# 3 = 처분 사건 열의 끝까지 싣는 꼴.
# 4 = 원질의가 stage 필터까지 싣는 꼴.
_FORMAT_VERSION = 4
# 트리 세대의 칸 수 — 워터마크의 좌표 여섯(사건 열 다섯 + 규칙의 판).
_GENERATION_FIELDS = 6
_SEPARATOR = "."

_KEY_LOCK = threading.Lock()
_PROCESS_KEY: Optional[bytes] = None


class CursorUnreadable(ValueError):
    """좌표를 못 연다 — 꼴이 깨졌거나 서명이 안 맞는다(손댐·다른 저장소·이전 수명)."""


def process_cursor_key() -> bytes:
    """서버 수명 하나의 서명 키 — 처음 부를 때 한 번 뽑고 수명 내내 같다.

    저장하지 않는다: 좌표는 한 수명 안의 이어 읽기를 위한 것이고, 재기동 뒤의 옛
    좌표는 서명에서 떨어져 FIX_ARGUMENT로 드러난다(첫 페이지부터 다시).
    """
    global _PROCESS_KEY
    with _KEY_LOCK:
        if _PROCESS_KEY is None:
            _PROCESS_KEY = secrets.token_bytes(32)
            logger.debug("subtree cursor — a new server-lifetime key was drawn")
        return _PROCESS_KEY


@dataclass(frozen=True)
class SubtreeQuery:
    """원질의 — 유효값이다(안 준 예산은 이미 기본값으로 선 뒤의 값)."""

    root_no: Optional[int]
    state_tags: Optional[Tuple[str, ...]]
    depth_max: Optional[int]
    node_max: int
    char_max: int
    # 식별자(StageId)다 — 이름은 문의 입구와 출구가 바꾼다.
    stage_tags: Optional[Tuple[str, ...]] = None

    def packed(self) -> List[Any]:
        return [
            self.root_no,
            None if self.state_tags is None else list(self.state_tags),
            self.depth_max,
            self.node_max,
            self.char_max,
            None if self.stage_tags is None else list(self.stage_tags),
        ]

    @classmethod
    def unpacked(cls, value: Any) -> "SubtreeQuery":
        if not isinstance(value, list) or len(value) != 6:
            raise CursorUnreadable("query part is not a list of six")
        root_no, states, depth_max, node_max, char_max, stages = value
        state_tags = _optional_strings(states, "state_tags")
        stage_tags = _optional_strings(stages, "stage_tags")
        return cls(
            root_no=_optional_int(root_no, "root_no"),
            state_tags=state_tags,
            depth_max=_optional_int(depth_max, "depth_max"),
            node_max=_int(node_max, "node_max"),
            char_max=_int(char_max, "char_max"),
            stage_tags=(
                None
                if stage_tags is None
                else tuple(StageId(tag) for tag in stage_tags)
            ),
        )


@dataclass(frozen=True)
class SubtreeCursor:
    """재개 좌표 하나 — 원질의 · 트리 세대 · 순회 위치."""

    query: SubtreeQuery
    generation: TreeStateWatermark
    position: int


class SubtreeCursorCodec:
    """한 저장소 binding에 매인 봉인기 — 키와 binding은 명시 인자다."""

    def __init__(self, key: bytes, binding: str) -> None:
        if len(key) < 16:
            raise ValueError(
                f"subtree cursor key is too short: {len(key)} bytes — at "
                "least 16 are needed for the signature to mean anything"
            )
        if not binding:
            raise ValueError("subtree cursor binding cannot be empty")
        self._key = key
        self._binding = binding

    def sealed(self, cursor: SubtreeCursor) -> str:
        """좌표 → 불투명 문자열."""
        if cursor.position < 0:
            raise ValueError(
                f"cursor position cannot be negative: {cursor.position}"
            )
        mark = cursor.generation
        document = {
            "v": _FORMAT_VERSION,
            "q": cursor.query.packed(),
            "g": [
                mark.birth,
                mark.migration_seq,
                mark.parallel_seq,
                mark.citation_role_seq,
                mark.fold_rule_version,
                mark.work_disposition_seq,
            ],
            "p": cursor.position,
        }
        body = _b64(
            json.dumps(document, separators=(",", ":"), sort_keys=True)
            .encode("utf-8")
        )
        return f"{body}{_SEPARATOR}{self._signature(body)}"

    def opened(self, text: str) -> SubtreeCursor:
        """불투명 문자열 → 좌표. 못 열면 :class:`CursorUnreadable`."""
        body, separator, signature = text.partition(_SEPARATOR)
        if not separator or not body or not signature:
            raise CursorUnreadable("cursor has no signature part")
        try:
            expected = self._signature(body)
        except UnicodeEncodeError as broken:
            raise CursorUnreadable(f"cursor body is not text: {broken}")
        if not hmac.compare_digest(
            signature.encode("utf-8", "surrogatepass"),
            expected.encode("ascii"),
        ):
            raise CursorUnreadable(
                "cursor signature does not match (altered, from another "
                "store, or from an earlier server lifetime)"
            )
        try:
            document = json.loads(_unb64(body).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, binascii.Error) as broken:
            raise CursorUnreadable(f"cursor body is unreadable: {broken}")
        if not isinstance(document, dict):
            raise CursorUnreadable("cursor body is not an object")
        if document.get("v") != _FORMAT_VERSION:
            raise CursorUnreadable(
                f"cursor format {document.get('v')!r} is not "
                f"{_FORMAT_VERSION}"
            )
        generation = document.get("g")
        if (
            not isinstance(generation, list)
            or len(generation) != _GENERATION_FIELDS
        ):
            raise CursorUnreadable(
                f"generation part is not a list of {_GENERATION_FIELDS}"
            )
        position = _int(document.get("p"), "position")
        if position < 0:
            raise CursorUnreadable(f"cursor position is negative: {position}")
        return SubtreeCursor(
            query=SubtreeQuery.unpacked(document.get("q")),
            generation=TreeStateWatermark(
                birth=_int(generation[0], "birth"),
                migration_seq=_int(generation[1], "migration_seq"),
                parallel_seq=_int(generation[2], "parallel_seq"),
                citation_role_seq=_int(generation[3], "citation_role_seq"),
                fold_rule_version=_int(generation[4], "fold_rule_version"),
                work_disposition_seq=_int(
                    generation[5], "work_disposition_seq"
                ),
            ),
            position=position,
        )

    def _signature(self, body: str) -> str:
        material = self._binding.encode("utf-8") + b"\0" + body.encode("utf-8")
        return _b64(hmac.new(self._key, material, hashlib.sha256).digest())


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CursorUnreadable(f"cursor {name} is not an integer: {value!r}")
    return value


def _optional_strings(value: Any, name: str) -> Optional[Tuple[str, ...]]:
    if value is None:
        return None
    if not isinstance(value, list) or not all(
        isinstance(one, str) for one in value
    ):
        raise CursorUnreadable(f"{name} part is not a list of strings")
    return tuple(value)


def _optional_int(value: Any, name: str) -> Optional[int]:
    return None if value is None else _int(value, name)
