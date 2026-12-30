"""domain_definition — 도메인 정의(층 어휘·전이 표) **파일 하나를 읽어 세운다**.

이 도구는 **도메인을 갈아 끼운다**: 층 어휘와 전이 표는 코드의 상수가 아니라
주입되는 데이터이고, 갈래와 층의 구체 이름은 **도메인 설정이 정본**으로 갖는다.
:class:`~lncontext.body.process_definition.ProcessDefinition` 은 이미 그것을
생성자 인자로 받고 :meth:`ServiceAssembly.open` 도 주입을 받으므로, 빠져 있던
것은 **파일 하나를 그 인자로 옮기는 길** 하나였다. 이 모듈이 그 길이고, 그 밖의
일은 하지 않는다.

★**«어느 파일인가»는 이 모듈의 것이 아니다**: 정의는 발견된 저장소 디렉터리 옆의
``domain.json`` 하나로만 오고, 그 자리를 아는 것은 :mod:`~lncontextservice.surface.
store_discovery` 다(:meth:`~lncontext.store.store_discovery.StoreResolution.
discovered` 가 그 경로를 쥔다). 여기서 경로의 출처를 한 벌 더 두면 «어느 도메인으로
열었나»의 답이 두 자리로 갈린다.

★**로더는 형태만 본다**: 어휘 중복·어휘 밖 태그·전이 표의 누락·자기 전이의
갈래별 판정은 전부 ``ProcessDefinition._validate`` 가 이미 진다. 여기서 같은
판정을 한 번 더 쓰면 규칙의 SSOT가 둘이 되어 — 표가 개정될 때 한쪽만 낡는다.
그래서 이 모듈이 거절하는 것은 **JSON의 형태**(타입·키)뿐이고, 의미의 거절은
표를 세우는 자리에서 그대로 올라온다.

★**처분 어휘(저장 {완료·변경} · 쓰기 {완료})는 설정 대상이 아니다**:
처분은 «이 사슬이 닫혔는가»를 말하는 **도구의 의미론**이지 도메인의 어휘가 아니다.
매듭의 값은 표면·TODO 지도·이력이 함께 읽는 계약이라, 도메인마다 이름이 갈리면 «완료»의 뜻이
저장소마다 달라진다(도메인이 갈아 끼우는 것은 *무슨 층을 밟는가*이지 *닫힘이
무엇인가*가 아니다). 그래서 이 로더는 ``disposition_vocabulary`` 를 **읽지
않고**, 그 키가 오면 조용히 무시하는 대신 알 수 없는 키로 거절한다.

★**loud 규율**: 파일이 없거나·JSON이 깨졌거나·타입이 어긋나거나·모르는 키가
있으면 전부 경로를 실은 ``ValueError`` 로 크게 멈춘다. 여기서 조용히 기본 사슬로
접히면 오타 하나가 «도메인이 안 실린 저장소»를 말없이 낳고, 그 저장소는 나중에
층 이름으로만 그 사실을 드러낸다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.interface_text import STAGE_REFLECTION
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

CHAIN_ORDER_KEY = "chain_order"
TRANSITIONS_KEY = "transitions"
DISPOSITION_TAGS_KEY = "disposition_tags"
# 신뢰 수준을 선언하는 stage 목록 둘 — ``disposition_tags`` 와 같은 꼴.
UNCONFIRMED_TAGS_KEY = "unconfirmed_tags"
OBSERVED_TAGS_KEY = "observed_tags"
# 없어진 선언 — 옛 파일이 쥐고 있을 수 있어 모르는 키로 거절하지 않는다.
REVIEWER_STOREHOUSE_TAGS_KEY = "reviewer_storehouse_tags"

# 허용 키 전량 — 거절 문면이 이걸 통째로 싣는다(R20과 같은 결: 문이 닫혀 있다면
# 열린 문 전량을 함께 말한다). 오타 하나로 절이 통째로 사라지는 것을 막는 유일한
# 자리이기도 하다 — 모르는 키를 무시하면 ``transitons`` 는 «표 없음»이 된다.
ALLOWED_KEYS: Tuple[str, ...] = (
    CHAIN_ORDER_KEY,
    TRANSITIONS_KEY,
    DISPOSITION_TAGS_KEY,
    UNCONFIRMED_TAGS_KEY,
    OBSERVED_TAGS_KEY,
    REVIEWER_STOREHOUSE_TAGS_KEY,
)


def load_domain_definition(path: str) -> ProcessDefinition:
    """도메인 정의 JSON 하나를 읽어 :class:`ProcessDefinition` 을 세운다.

    계약(최상위 객체 하나):

    - ``chain_order`` **필수** — 닫힌 층 어휘. 비어 있지 않은 문자열 배열이고
      첫 자리가 루트 노드의 태그다.
    - ``transitions`` 선택 — ``{부모: [자식…]}``. 주지 않으면 *chain_order* 를
      그대로 사슬로 읽는 기본 동작이고, 주면 그 표가 진실이다(갈래 허용).
    - ``disposition_tags`` 선택 — 처분(매듭)이 설 수 있는 층. 기본은 ``("반성",)``.
    - ``unconfirmed_tags``·``observed_tags`` 선택 — 그 신뢰 수준을 갖는 stage
      목록. 문자열 배열이어야 하고 빈 배열도 받는다. 키가 없으면
      빈 목록이다 — 그 stage들은 수준이 없다. 어휘 밖·겹침의 판정은 표의 것이다.
    - ``reviewer_storehouse_tags`` 선택 — 없어진 선언이다. 옛 파일에 있으면 꼴만 보고 쓰지 않는다.

    이 함수의 판정은 **형태뿐**이다(모듈 도크). 표의 의미가 틀리면 그 거절은
    ``ProcessDefinition`` 에서 올라오고, 이 자리는 거기에 «어느 파일인가»만
    보탠다.
    """
    document = _document(path)
    # ``_`` 접두 키는 주석이다 — JSON에 주석 문법이 없어 이 저장소의 설정
    # 파일들이 쓰는 관례(``.mcp.json`` 의 ``_설명``)를 그대로 받는다. 접두가
    # 명시적이라 오타 방어는 그대로다(``transitons`` 는 여전히 거절).
    unknown = sorted(
        key for key in set(document) - set(ALLOWED_KEYS)
        if not key.startswith("_")
    )
    if unknown:
        raise ValueError(
            f"unknown top-level key in the domain definition: {unknown} "
            f"({path}); allowed keys are {list(ALLOWED_KEYS)}. The verdict "
            "vocabulary (done, changed) is not part of a domain but the "
            "semantics of the tools, so it cannot be configured."
        )
    chain_order = _required_string_list(
        document.get(CHAIN_ORDER_KEY), CHAIN_ORDER_KEY, path
    )
    transitions = _transitions(document.get(TRANSITIONS_KEY), path)
    disposition_tags = document.get(DISPOSITION_TAGS_KEY)
    definition = _built(
        chain_order,
        transitions,
        (
            None
            if disposition_tags is None
            else _required_string_list(
                disposition_tags, DISPOSITION_TAGS_KEY, path
            )
        ),
        _optional_string_list(
            document.get(UNCONFIRMED_TAGS_KEY), UNCONFIRMED_TAGS_KEY, path
        ),
        _optional_string_list(
            document.get(OBSERVED_TAGS_KEY), OBSERVED_TAGS_KEY, path
        ),
        path,
    )
    # 리뷰어 창고 선언은 없어졌다 — 옛 파일의 칸은 꼴만 보고 쓰지 않는다.
    _optional_string_list(document.get(REVIEWER_STOREHOUSE_TAGS_KEY), REVIEWER_STOREHOUSE_TAGS_KEY, path)
    logger.info(
        "domain definition loaded — %s · %d stages (%s)",
        path,
        len(definition.chain_order()),
        " · ".join(definition.chain_order()),
    )
    return definition


# ------------------------------------------------------------------ 형태 잔손


def _document(path: str) -> Dict[str, object]:
    """파일 하나를 최상위 객체로 — 읽기·파싱·꼴의 실패가 전부 여기서 loud."""
    try:
        text = read_text(Path(path))
    except OSError as unreadable:
        raise ValueError(
            f"the domain definition file could not be read: {path} "
            f"({unreadable})"
        ) from unreadable
    try:
        parsed = json.loads(text)
    except ValueError as broken:
        raise ValueError(
            f"the domain definition is not JSON: {path} ({broken})"
        ) from broken
    if not isinstance(parsed, dict):
        raise ValueError(
            "the top level of a domain definition has to be an object: "
            f"{path} (got {type(parsed).__name__}); allowed keys are "
            f"{list(ALLOWED_KEYS)}"
        )
    return {str(key): value for key, value in parsed.items()}


def _required_string_list(
    value: object, key: str, path: str
) -> List[str]:
    """비어 있지 않은 문자열 배열 하나 — 그 밖은 전부 거절."""
    if value is None:
        raise ValueError(
            f"the domain definition has no {key!r}: {path}. This key is "
            f"required (allowed keys are {list(ALLOWED_KEYS)})"
        )
    if not isinstance(value, list):
        raise ValueError(
            f"{key!r} in the domain definition has to be an array: "
            f"{path} (got {type(value).__name__})"
        )
    if not value:
        raise ValueError(
            f"{key!r} in the domain definition is an empty array: {path}"
        )
    for item in value:
        if not isinstance(item, str):
            raise ValueError(
                f"every entry of {key!r} in the domain definition has to "
                f"be a string: {path} (got {item!r})"
            )
    return [str(item) for item in value]


def _optional_string_list(
    value: object, key: str, path: str
) -> List[str]:
    """문자열 배열 하나(빈 배열 허용) — 키가 없으면 빈 목록, 그 밖의 꼴은 거절."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(
            f"{key!r} in the domain definition has to be an array: "
            f"{path} (got {type(value).__name__})"
        )
    for item in value:
        if not isinstance(item, str):
            raise ValueError(
                f"every entry of {key!r} in the domain definition has to "
                f"be a string: {path} (got {item!r})"
            )
    return [str(item) for item in value]


def _transitions(
    value: object, path: str
) -> Optional[Dict[str, Sequence[str]]]:
    """``{부모: [자식…]}`` 하나 — 없으면 ``None``(= 사슬 기본 동작)."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(
            f"{TRANSITIONS_KEY!r} in the domain definition has to be an "
            f"object: {path} (got {type(value).__name__})"
        )
    table: Dict[str, Sequence[str]] = {}
    for parent, children in value.items():
        if not isinstance(children, list):
            raise ValueError(
                f"{TRANSITIONS_KEY!r}[{parent!r}] in the domain definition "
                f"has to be an array: {path} (got "
                f"{type(children).__name__}); write an empty array for a "
                "terminal stage"
            )
        for child in children:
            if not isinstance(child, str):
                raise ValueError(
                    f"every entry of {TRANSITIONS_KEY!r}[{parent!r}] in "
                    "the domain definition has to be a string: "
                    f"{path} (got {child!r})"
                )
        table[str(parent)] = [str(child) for child in children]
    return table


def _built(
    chain_order: Sequence[str],
    transitions: Optional[Dict[str, Sequence[str]]],
    disposition_tags: Optional[Sequence[str]],
    unconfirmed_tags: Sequence[str],
    observed_tags: Sequence[str],
    path: str,
) -> ProcessDefinition:
    """표를 세운다 — 의미의 거절은 여기서 **그대로** 올라온다(파일 이름만 보탠다).

    문면을 다시 쓰지 않는 것이 요점이다: 판정도 어휘도 표의 것이라, 이 자리가
    말을 지어내면 규칙이 두 곳에 살게 된다.
    """
    try:
        return ProcessDefinition(
            chain_order,
            transitions,
            # 칸이 없는 옛 파일의 처분 stage 는 reflection 이었다.
            disposition_tags=(STAGE_REFLECTION,) if disposition_tags is None else disposition_tags,
            unconfirmed_tags=unconfirmed_tags,
            observed_tags=observed_tags,
        )
    except ValueError as rejected:
        raise ValueError(
            f"the domain definition was refused ({path}): {rejected}"
        ) from rejected
