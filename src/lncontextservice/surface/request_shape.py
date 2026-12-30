"""RequestShape — 표면 하나가 **받는 것**의 선언 (계약).

계약(interfaces.md)의 «받는 것» 칸을 데이터로 옮긴 것이다. 한 벌이 두 몫을 진다:

1. **형식층 검증** — 선언 밖 키 loud 거절·필수 결손·꼴·상한·공백·최소 원소·정적
   어휘·정수 범위·시각 형식.
2. **JSON 스키마 생성** — MCP wire가 tool 인자를 광고하는 꼴.

★**둘이 한 선언에서 나오는 것이 요점**이다: 검증과 광고가 따로 적히면 «스키마엔
있는데 안 받는 인자»·«받는데 안 광고된 인자»가 조용히 생긴다. 계약이 두 벌이 되는
그 순간이 표면이 거짓말을 시작하는 자리다.

★**정적 어휘는 여기서 판정한다**: 히트 응답의 관계 낱말·트리 상태
필터·시각 형식처럼 **저장소와 무관하게 닫힌** 어휘는 선언이 광고하고 선언이
거절한다 — 본체가 한 번 더 보면 같은 정책이 두 루트가 되고, 두 루트는 언젠가
갈린다. 도메인이 정하는 어휘(층 태그·처분)는 여전히 본체의 몫이다: 이 층은 그
표를 모른다.

형식층이 판정하는 것은 «본체가 볼 수조차 없는» 것과 «저장소를 안 봐도 참인» 것
뿐이다. 어느 쪽도 값객체를 만들기 전에 걸리는 병이라 본체에 도달할 수 없다.

거절은 전부 ``FIX_ARGUMENT`` 다 — 형식의 병은 언제나 «그 인자를 고쳐 다시»로
응대하고, 갈리는 것은 어느 인자를 무엇으로 고치느냐(값)뿐이다.
"""

from __future__ import annotations

import math

from dataclasses import dataclass
from typing import (
    Any,
    Dict,
    List,
    Mapping,
    NoReturn,
    Optional,
    Sequence,
    Tuple,
)

from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    EXPECTED_ISO8601,
    EXPECTED_NON_BLANK,
    EXPECTED_REQUIRED,
    KIND_BOOLEAN,
    KIND_INTEGER,
    KIND_NUMBER,
    KIND_INTEGER_ARRAY,
    KIND_OBJECT,
    KIND_STRING,
    KIND_STRING_ARRAY,
)
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.wire_time import parsed_time

# 인자의 꼴 — JSON이 나르는 것만 있다(wire의 어휘이지 도메인의 어휘가 아니다).
STRING = "string"
INTEGER = "integer"
# 유한한 수(정수 또는 소수) — 코사인 문턱 같은 값.
NUMBER = "number"
BOOLEAN = "boolean"
INTEGERS = "integers"
STRINGS = "strings"
# 계약 «히트 응답 [{번호 · 관련/무관/보완}]» — JSON 객체 {번호: 낱말}.
RESPONSES = "responses"
# JSON 객체 {이름: 낱말} — 번호가 아닌 글자를 열쇠로 받는다.
WORDS = "words"
# JSON 객체 {번호: 번호} — 번호마다 다른 번호 하나(replaces 답의 근거).
NUMBERED_INTEGERS = "numbered_integers"

_JSON_TYPES: Mapping[str, str] = {
    STRING: "string",
    INTEGER: "integer",
    NUMBER: "number",
    BOOLEAN: "boolean",
    INTEGERS: "array",
    STRINGS: "array",
    RESPONSES: "object",
    WORDS: "object",
    NUMBERED_INTEGERS: "object",
}

# 꼴 → ``expected`` 에 실리는 이름. wire가 실제로 받는 것의 이름이라 JSON 타입
# 이름과 갈린다(배열은 원소 꼴까지 말해야 고칠 수 있다).
_EXPECTED_KINDS: Mapping[str, str] = {
    STRING: KIND_STRING,
    INTEGER: KIND_INTEGER,
    NUMBER: KIND_NUMBER,
    BOOLEAN: KIND_BOOLEAN,
    INTEGERS: KIND_INTEGER_ARRAY,
    STRINGS: KIND_STRING_ARRAY,
    RESPONSES: KIND_OBJECT,
    WORDS: KIND_OBJECT,
    NUMBERED_INTEGERS: KIND_OBJECT,
}

_UNSET = object()
# 쓰려는 node 의 stage 를 나르는 인자 — 본문을 받는 세 문이 같은 이름을 쓴다(입구가 이름을 식별자로 바꾼 뒤다).
_STAGE_ARGUMENT = "stage_name"


def wire_type_of(value: Any) -> str:
    """받은 값의 wire 꼴 이름 — ``actual`` 에 싣는 한 낱말."""
    if isinstance(value, bool):
        return KIND_BOOLEAN
    if isinstance(value, int):
        return KIND_INTEGER
    if isinstance(value, float):
        return KIND_NUMBER
    if isinstance(value, str):
        return KIND_STRING
    if isinstance(value, Mapping):
        return KIND_OBJECT
    if isinstance(value, (list, tuple)):
        return "array"
    if value is None:
        return "null"
    return type(value).__name__


def argument_refusal(
    case: str, argument_name: str, expected: Any, actual: Any = _UNSET
) -> Refusal:
    """인자 하나를 고치라는 거절 — 형식층이 짓는 유일한 꼴. *case* 는 경우 표의 이름이다."""
    values: Dict[str, Any] = {
        "argument_name": argument_name,
        "expected": expected,
    }
    if actual is not _UNSET:
        values["actual"] = actual
    return Refusal(case=case, values=values)


@dataclass(frozen=True)
class Field:
    """선언된 인자 하나 — 이름·꼴·설명과 그 인자에 걸린 형식 조건 전량."""

    name: str
    kind: str
    what: str
    required: bool = False
    # 문자열 상한(자르지 않고 거절).
    max_chars: Optional[int] = None
    # 상한을 넘으면 node 를 나누라고 거절할 인자인가 — node 의 본문이다. 그 거절은 설계자의 stage 로 가는 쓰기에만 선다.
    divided_when_over: bool = False
    # 문자열이 공백뿐이면 거절 — 선언은 «왔는가»만 보므로 이 칸이 «비었는가»를
    # 진다. 없으면 그 판정이 표면의 산문으로 흩어진다.
    non_blank: bool = False
    # 배열의 최소 원소 수 — 빈 배열은 «전량»과 구별되지 않아 0건으로 위장한다.
    min_items: Optional[int] = None
    # **정적** 어휘(저장소와 무관하게 닫힌 것). 배열·객체면 원소·값에 건다.
    vocabulary: Optional[Tuple[str, ...]] = None
    # 정수와 수의 범위 — 한쪽만 선언돼도 판정한다.
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    # 시각 문자열의 형식 — 파싱 실패를 «필터 없음»으로 접지 않는다.
    iso8601: bool = False

    def __post_init__(self) -> None:
        if self.kind not in _JSON_TYPES:
            raise ValueError(
                f"argument kind outside the vocabulary: {self.kind!r} — "
                f"allowed kinds {tuple(_JSON_TYPES)}"
            )

    def expected_kind(self) -> str:
        """이 인자가 받는 꼴의 이름 — 거절의 ``expected`` 가 싣는 값."""
        return _EXPECTED_KINDS[self.kind]

    def json_schema(self) -> Dict[str, Any]:
        """이 인자의 JSON 스키마 조각 — **조건 전량을 함께 광고한다**.

        검증만 하고 광고하지 않으면 부르는 쪽은 그 조건을 거절로만 배운다.
        """
        schema: Dict[str, Any] = {
            "type": _JSON_TYPES[self.kind],
            "description": self.what,
        }
        if self.kind == INTEGERS:
            schema["items"] = {"type": "integer"}
        elif self.kind == STRINGS:
            items: Dict[str, Any] = {"type": "string"}
            if self.vocabulary is not None:
                items["enum"] = list(self.vocabulary)
            schema["items"] = items
        elif self.kind in (RESPONSES, WORDS):
            values: Dict[str, Any] = {"type": "string"}
            if self.vocabulary is not None:
                values["enum"] = list(self.vocabulary)
            schema["additionalProperties"] = values
        elif self.kind == NUMBERED_INTEGERS:
            schema["additionalProperties"] = {"type": "integer"}
        elif self.kind == STRING and self.vocabulary is not None:
            schema["enum"] = list(self.vocabulary)
        if self.max_chars is not None:
            schema["maxLength"] = self.max_chars
        if self.non_blank:
            schema["minLength"] = 1
        if self.min_items is not None:
            schema["minItems"] = self.min_items
        if self.minimum is not None:
            schema["minimum"] = self.minimum
        if self.maximum is not None:
            schema["maximum"] = self.maximum
        if self.iso8601:
            schema["format"] = EXPECTED_ISO8601
        return schema


class AcceptedRequest:
    """검증을 지난 인자 묶음 — **꼴이 보장된** 값만 들어 있다.

    받는 쪽이 ``dict`` 를 다시 캐스팅하지 않게 이름으로 꼴을 되찾아 준다. 선언
    안 한 이름을 물으면 :class:`KeyError` — 그것은 사용자 입력의 병이 아니라
    **이 층의 버그**라 거절이 아니라 예외로 터진다.
    """

    def __init__(self, values: Mapping[str, Any]) -> None:
        self._values: Dict[str, Any] = dict(values)

    def has(self, name: str) -> bool:
        """그 인자가 요청에 실제로 왔는가 — 안 온 것과 기본값은 다르다."""
        return name in self._values

    def text(self, name: str, default: str = "") -> str:
        value = self._values.get(name, default)
        assert isinstance(value, str)
        return value

    def integer(self, name: str) -> int:
        value = self._values[name]
        assert isinstance(value, int)
        return value

    def optional_integer(self, name: str) -> Optional[int]:
        value = self._values.get(name)
        if value is None:
            return None
        assert isinstance(value, int)
        return value

    def optional_number(self, name: str) -> Optional[float]:
        value = self._values.get(name)
        if value is None:
            return None
        assert isinstance(value, float)
        return value

    def flag(self, name: str, default: bool = False) -> bool:
        value = self._values.get(name, default)
        assert isinstance(value, bool)
        return value

    def integers(self, name: str) -> Tuple[int, ...]:
        value = self._values.get(name, ())
        assert isinstance(value, tuple)
        return tuple(int(item) for item in value)

    def words(self, name: str) -> Dict[str, str]:
        value = self._values.get(name, {})
        assert isinstance(value, dict)
        return {str(key): str(word) for key, word in value.items()}

    def strings(self, name: str) -> Optional[Tuple[str, ...]]:
        """선언됐으나 안 온 목록은 ``None`` — «전량»과 «빈 목록»은 다르다."""
        if name not in self._values:
            return None
        value = self._values[name]
        assert isinstance(value, tuple)
        # 원소를 다시 짓지 않는다 — stage 의 식별자는 값 객체로 온다.
        return tuple(value)

    def responses(self, name: str) -> Dict[int, str]:
        value = self._values.get(name, {})
        assert isinstance(value, dict)
        return {int(key): str(word) for key, word in value.items()}

    def numbered_integers(self, name: str) -> Dict[int, int]:
        value = self._values.get(name, {})
        assert isinstance(value, dict)
        return {int(key): int(number) for key, number in value.items()}


class RequestShape:
    """표면 하나가 받는 것의 선언 — 검증과 광고의 **한 자리**."""

    def __init__(self, surface: str, fields: Sequence[Field]) -> None:
        self._surface = surface
        self._fields: Tuple[Field, ...] = tuple(fields)
        self._by_name: Dict[str, Field] = {
            item.name: item for item in self._fields
        }
        if len(self._by_name) != len(self._fields):
            raise ValueError(
                f"{surface}: the same argument name is declared twice — the "
                "declaration is the contract, so it has to be unambiguous"
            )

    def surface(self) -> str:
        return self._surface

    def fields(self) -> Tuple[Field, ...]:
        """선언 전량 — 도구 설명과의 대조가 이 한 자리를 읽는다."""
        return self._fields

    def json_schema(self) -> Dict[str, Any]:
        """MCP tool의 ``inputSchema`` — 선언 밖 키를 스키마에서도 닫는다."""
        return {
            "type": "object",
            "properties": {
                item.name: item.json_schema() for item in self._fields
            },
            "required": [
                item.name for item in self._fields if item.required
            ],
            "additionalProperties": False,
        }

    def required_names(self) -> Tuple[str, ...]:
        """필수 인자 이름 — 검증·스키마와 **같은 선언**에서 읽는다."""
        return tuple(item.name for item in self._fields if item.required)

    def optional_names(self) -> Tuple[str, ...]:
        """선택 인자 이름 — 호출 안내가 별도 목록을 베끼지 않게 한다."""
        return tuple(item.name for item in self._fields if not item.required)

    def accept(
        self, payload: Mapping[str, Any], designer_stages: Sequence[str] = ()
    ) -> AcceptedRequest:
        """요청 하나를 받아 꼴을 보증한다 — 위반은 전부 loud 거절.

        *designer_stages* 는 설계자의 stage 의 식별자다. 넘친 본문의 거절만 이것을 본다: 그 호출의 stage 가 여기 있으면 나누라고
        하고, 없으면(저장소를 모르는 자리의 빈 목록도) 여느 인자의 거절이다.

        검사 순서가 «선언 밖 키 → 필수 결손 → 그 인자의 조건들»인 이유: 오타
        키는 필수 결손으로도 나타나므로(``gists`` 를 보내면 ``gist`` 가 없다)
        먼저 말해야 받는 쪽이 진짜 원인을 본다.
        """
        self._reject_unknown(payload)
        self._reject_missing(payload)
        stage = payload.get(_STAGE_ARGUMENT)
        divides = isinstance(stage, str) and stage in designer_stages
        values: Dict[str, Any] = {}
        for name, raw in payload.items():
            values[name] = self._coerced(self._by_name[name], raw, divides)
        return AcceptedRequest(values)

    # ------------------------------------------------------------------ 내부

    def _refuse(
        self, case: str, name: str, expected: Any, actual: Any = _UNSET
    ) -> NoReturn:
        raise SurfaceRejection(
            self._surface, argument_refusal(case, name, expected, actual)
        )

    def _reject_unknown(self, payload: Mapping[str, Any]) -> None:
        unknown = tuple(
            name for name in payload if name not in self._by_name
        )
        if not unknown:
            return
        self._refuse(
            "arg_unknown",
            sorted(unknown)[0],
            list(self._by_name),
            sorted(unknown),
        )

    def _reject_missing(self, payload: Mapping[str, Any]) -> None:
        missing = tuple(
            item.name
            for item in self._fields
            if item.required and item.name not in payload
        )
        if not missing:
            return
        self._refuse("arg_missing", missing[0], EXPECTED_REQUIRED)

    def _coerced(self, item: Field, raw: Any, divides: bool = False) -> Any:
        """인자 하나의 조건 전량 — 자르지도 채우지도 않고 거절한다."""
        value = self._by_kind(item, raw)
        if isinstance(value, str):
            self._check_text(item, value, divides)
        elif isinstance(value, tuple):
            self._check_sequence(item, value)
        elif isinstance(value, dict):
            self._check_responses(item, value)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            self._check_range(item, value)
        return value

    def _check_text(self, item: Field, value: str, divides: bool) -> None:
        if item.max_chars is not None and len(value) > item.max_chars:
            if item.divided_when_over and divides:
                self._refuse("body_too_long", item.name, {"max_chars": item.max_chars}, len(value))
            self._refuse(
                "arg_too_long", item.name, {"max_chars": item.max_chars}, len(value)
            )
        if item.non_blank and not value.strip():
            self._refuse("arg_blank", item.name, EXPECTED_NON_BLANK, value)
        if item.vocabulary is not None and value not in item.vocabulary:
            self._refuse("arg_not_in_vocabulary", item.name, list(item.vocabulary), value)
        if item.iso8601 and value:
            self._check_iso8601(item, value)

    def _check_iso8601(self, item: Field, value: str) -> None:
        if parsed_time(value) is None:
            self._refuse("arg_not_iso_time", item.name, EXPECTED_ISO8601, value)

    def _check_sequence(self, item: Field, value: Tuple[Any, ...]) -> None:
        if item.min_items is not None and len(value) < item.min_items:
            self._refuse(
                "arg_too_few_items", item.name, {"min_items": item.min_items}, len(value)
            )
        if item.vocabulary is None:
            return
        outside = [
            str(one) for one in value if str(one) not in item.vocabulary
        ]
        if outside:
            self._refuse("arg_items_not_in_vocabulary", item.name, list(item.vocabulary), outside)

    def _check_responses(
        self, item: Field, value: Mapping[int, str]
    ) -> None:
        if item.vocabulary is None:
            return
        outside = sorted(
            {word for word in value.values() if word not in item.vocabulary}
        )
        if outside:
            self._refuse("arg_response_not_in_vocabulary", item.name, list(item.vocabulary), outside)

    def _check_range(self, item: Field, value: float) -> None:
        # 한쪽만 선언된 범위도 판정한다 — 하한만 있는 인자(깊이·반경)의 음수를
        # 본체까지 흘려보내면 ValueError가 사고(NOT_RECOVERABLE)로 나간다.
        if item.minimum is None and item.maximum is None:
            return
        below = item.minimum is not None and value < item.minimum
        above = item.maximum is not None and value > item.maximum
        if not below and not above:
            return
        expected: Dict[str, float] = {}
        if item.minimum is not None:
            expected["min"] = item.minimum
        if item.maximum is not None:
            expected["max"] = item.maximum
        self._refuse("arg_out_of_range", item.name, expected, value)

    def _by_kind(self, item: Field, raw: Any) -> Any:
        if item.kind == STRING:
            return self._as_text(item, raw)
        if item.kind == INTEGER:
            return self._as_integer(item, raw)
        if item.kind == NUMBER:
            return self._as_number(item, raw)
        if item.kind == BOOLEAN:
            return self._as_flag(item, raw)
        if item.kind == INTEGERS:
            return self._as_integers(item, raw)
        if item.kind == STRINGS:
            return self._as_strings(item, raw)
        if item.kind == WORDS:
            return self._as_words(item, raw)
        if item.kind == NUMBERED_INTEGERS:
            return self._as_numbered_integers(item, raw)
        return self._as_responses(item, raw)

    def _as_text(self, item: Field, raw: Any) -> str:
        if not isinstance(raw, str):
            self._wrong_kind(item, raw)
        return raw

    def _as_integer(self, item: Field, raw: Any) -> int:
        # bool은 int의 하위형이라 명시로 막는다 — True가 1로 실리면 «번호 1»이
        # 조용히 생긴다.
        if isinstance(raw, bool) or not isinstance(raw, int):
            self._wrong_kind(item, raw)
        return raw

    def _as_number(self, item: Field, raw: Any) -> float:
        # bool은 int의 하위형이라 막고, NaN·무한은 수가 아니라 거절한다.
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
            self._wrong_kind(item, raw)
        return float(raw)

    def _as_flag(self, item: Field, raw: Any) -> bool:
        if not isinstance(raw, bool):
            self._wrong_kind(item, raw)
        return raw

    def _as_integers(self, item: Field, raw: Any) -> Tuple[int, ...]:
        if not isinstance(raw, (list, tuple)):
            self._wrong_kind(item, raw)
        picked: List[int] = []
        for entry in raw:
            if isinstance(entry, bool) or not isinstance(entry, int):
                self._wrong_kind(item, entry)
            picked.append(entry)
        return tuple(picked)

    def _as_strings(self, item: Field, raw: Any) -> Tuple[str, ...]:
        if not isinstance(raw, (list, tuple)):
            self._wrong_kind(item, raw)
        for entry in raw:
            if not isinstance(entry, str):
                self._wrong_kind(item, entry)
        # 식별자의 값 객체를 글자로 되돌리지 않는다.
        return tuple(entry if isinstance(entry, str) else str(entry) for entry in raw)

    def _as_words(self, item: Field, raw: Any) -> Dict[str, str]:
        if not isinstance(raw, Mapping):
            self._wrong_kind(item, raw)
        return {str(key): self._as_text(item, word) for key, word in raw.items()}

    def _as_responses(self, item: Field, raw: Any) -> Dict[int, str]:
        if not isinstance(raw, Mapping):
            self._wrong_kind(item, raw)
        picked: Dict[int, str] = {}
        for key, word in raw.items():
            picked[self._response_number(item, key)] = self._as_text(
                item, word
            )
        return picked

    def _as_numbered_integers(self, item: Field, raw: Any) -> Dict[int, int]:
        if not isinstance(raw, Mapping):
            self._wrong_kind(item, raw)
        return {self._response_number(item, key): self._as_integer(item, number) for key, number in raw.items()}

    def _response_number(self, item: Field, key: Any) -> int:
        """JSON 객체의 키는 문자열이라 번호로 되읽는다(꼴 실패는 loud)."""
        if isinstance(key, int) and not isinstance(key, bool):
            return key
        try:
            return int(str(key))
        except ValueError:
            self._refuse("arg_response_key_not_integer", item.name, KIND_INTEGER, str(key))

    def _wrong_kind(self, item: Field, raw: Any) -> NoReturn:
        self._refuse("arg_wrong_kind", item.name, item.expected_kind(), wire_type_of(raw))


def shape_of(surface: str, *fields: Field) -> RequestShape:
    """선언을 한 줄로 — tool 목록이 읽기 좋게."""
    return RequestShape(surface, fields)
