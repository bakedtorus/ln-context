"""문면 카탈로그의 공개 계약 — 토큰과 산문.

과녁 넷:

1. **토큰이 정본이다** — 어휘를 나르는 모듈들이 카탈로그의 그 문자열을 그대로
   재수출한다. 어느 한 자리가 제 문자열을 다시 적으면 여기서 갈린다.
2. **산문이 사는 자리는 셋뿐이다** — 키 접두가 ``tool``·``hook``·
   ``fold`` 밖의 예외는 현재 본문 생략 동작을 설명하는 고지 한 문장이다. 라벨 표는
   걷혔다: 도구 이름과 계수 이름은 저장·표시가 갈릴 축이 없어 토큰 상수와 응답의
   칸 이름이 그 자리를 그대로 진다.
3. **표 사이 동일성** — 표가 둘 이상이면 키 집합과 자리표시자가 같아야 한다.
   지금은 표가 영어 하나라 통과가 자명하지만, 시험이 서 있지 않으면 둘째 표가
   서는 날 아무도 안 본다.
4. **문장은 자리표시자를 정확히 받는다** — 남는 인자도 모자란 인자도 loud다.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Dict, Iterator, List, Mapping, Tuple

import pytest

from lncontext import interface_text
from lncontext.body.cancel_reason import ALREADY_HANDLED
from lncontext.body.companion_citation import CITATION_STATES
from lncontext.body.confrontation import (
    LEXICAL_GROUND,
    VECTOR_BELOW_FLOOR_GROUND,
    VECTOR_GROUND,
)
from lncontext.body.graph_edge_row import EDGE_KINDS
from lncontext.body.hit_response import HIT_RESPONSE_VOCABULARY
from lncontext.body.migration_event import MIGRATION_CAUSES
from lncontext.body.pinpoint_entry import PINPOINT_KINDS
from lncontext.body.process_definition import DEFAULT_DISPOSITION_VOCABULARY
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.schema import PARALLEL_ATTRIBUTES
from lncontext.body.tree_status import STORED_TREE_STATES, TREE_STATES
from lncontext.interface_text import (
    ENGLISH,
    NOTICE_KIND_TOKENS,
    NOTICE_REQUIRED_KEYS,
    NOTICE_VALUE_KEYS,
    REFUSAL_CODE_TOKENS,
    REFUSAL_REQUIRED_KEYS,
    REFUSAL_VALUE_KEYS,
    TEMPLATE_TABLES,
    TOOL_NAMES,
    placeholders,
    template_keys,
    text,
)


# ---------------------------------------------------------------- 1) 토큰


def test_every_vocabulary_reads_the_catalogue_token() -> None:
    """어휘를 나르는 모듈은 카탈로그의 문자열을 **그대로** 재수출한다."""
    assert TREE_STATES == interface_text.STATE_TOKENS
    assert STORED_TREE_STATES == interface_text.STORED_STATE_TOKENS
    assert PINPOINT_KINDS == interface_text.LOOKUP_TOKENS
    assert HIT_RESPONSE_VOCABULARY == interface_text.RELATION_TOKENS
    assert EDGE_KINDS == interface_text.EDGE_TOKENS
    assert tuple(PARALLEL_ATTRIBUTES) == interface_text.PARALLEL_ATTR_TOKENS
    assert MIGRATION_CAUSES == interface_text.MIGRATION_CAUSE_TOKENS
    assert CITATION_STATES == interface_text.CITATION_TOKENS
    assert ALREADY_HANDLED == interface_text.CANCEL_ALREADY_COVERED
    # 제품의 첫 이름 — 닫음의 이름만 앞 stage 의 이름에서 지어진다.
    assert tuple(
        one.name for one in PRODUCT_DEFINITION.stages if one.name in interface_text.DEFAULT_STAGE_TOKENS
    ) == interface_text.DEFAULT_STAGE_TOKENS
    assert DEFAULT_DISPOSITION_VOCABULARY == interface_text.VERDICT_TOKENS
    assert (
        LEXICAL_GROUND,
        VECTOR_GROUND,
        VECTOR_BELOW_FLOOR_GROUND,
    ) == (
        interface_text.ORIGIN_LEXICAL,
        interface_text.ORIGIN_VECTOR,
        interface_text.ORIGIN_VECTOR_BELOW_THRESHOLD,
    )


def test_tokens_are_ascii_snake_case() -> None:
    """저장되는 값은 **하나의 낱말꼴**이다 — 표시용 장식이 섞이지 않는다."""
    every = (
        interface_text.STATE_TOKENS
        + interface_text.LOOKUP_TOKENS
        + interface_text.ORIGIN_TOKENS
        + interface_text.RELATION_TOKENS
        + interface_text.VERDICT_TOKENS
        + interface_text.EDGE_TOKENS
        + interface_text.PARALLEL_ATTR_TOKENS
        + interface_text.MIGRATION_CAUSE_TOKENS
        + interface_text.CITATION_TOKENS
        + interface_text.DEFAULT_STAGE_TOKENS
        + (interface_text.CANCEL_ALREADY_COVERED,)
    )
    for token in every:
        assert token.isascii(), token
        assert token == token.lower(), token
        assert token.replace("_", "").isalnum(), token


def test_each_closed_vocabulary_has_no_duplicate() -> None:
    """한 어휘 안에서 같은 낱말이 두 번 서면 «어느 뜻인가»가 사라진다."""
    for vocabulary in (
        interface_text.STATE_TOKENS,
        interface_text.LOOKUP_TOKENS,
        interface_text.ORIGIN_TOKENS,
        interface_text.RELATION_TOKENS,
        interface_text.VERDICT_TOKENS,
        interface_text.EDGE_TOKENS,
        interface_text.PARALLEL_ATTR_TOKENS,
        interface_text.MIGRATION_CAUSE_TOKENS,
        interface_text.CITATION_TOKENS,
        interface_text.DEFAULT_STAGE_TOKENS,
    ):
        assert len(set(vocabulary)) == len(vocabulary), vocabulary


# ------------------------------------------------- 2) 산문이 사는 세 자리

_PROSE_PREFIXES = ("tool.", "hook.", "fold.")


# 결정으로 응답에 되돌아온 문장 자리 — 생략 상태 설명 한 문장과, 조건을 도구 설명이
# 아니라 어긴 순간의 거절이 가르치는 supersede 문의 설명, 거절이 난 경우의 대처법 문단과
# 도구 설명이 코드마다 싣는 응대 한 줄, 풀리지 않는 결속 실패를 사용자에게 전하라는 문장
#, retrieve가 리랭커·임베더 없이 답했다는 고지 문단, Antigravity 의 훅 이상을 사용자에게 전하라는 문단.
_ANSWER_PROSE_PREFIXES = ("notice.bodies_sent_in_full", "notice.stage_definition_changed", "notice.guidance_consultation_due",
                         "notice.session_unbound", "notice.reranker_unavailable",
                         "notice.lexical_fallback", "notice.agy_hook_degraded.", "refusal.supersede.",
                          "refusal_case.", "refusal_code.")


def test_prose_stays_in_its_three_places_except_the_decided_answer_sentences() -> None:
    """기본 산문 세 자리와 결정으로 더한 응답 문장 자리만 허용한다.

    옛 카탈로그는 ``fault.*``(거절문)와 ``notice.*``(고지·경계의 진술)를 함께
    졌는데, 그 둘은 **실행 시점의 답**이라 값이 됐다. 접두가 늘어나면 그것은
    문장이 응답으로 되돌아온 자리라 여기서 그 자리에서 드러난다.
    """
    for key in template_keys():
        assert key.startswith(_PROSE_PREFIXES + _ANSWER_PROSE_PREFIXES), key


def test_문_마흔하나의_이름이_토큰_상수로_선다() -> None:
    """이름은 라벨이 아니라 토큰이다 — 표시 사본이 따로 없으므로 낡을 자리도 없다."""
    # 명사·컨셉의 전용 문 넷이 더해졌다.
    assert len(TOOL_NAMES) == 41
    assert len(set(TOOL_NAMES)) == len(TOOL_NAMES)
    for name in TOOL_NAMES:
        assert name.isascii() and name == name.lower(), name
        assert name.replace("_", "").isalnum(), name
    # 도구 설명은 그 이름으로 키가 선다 — 이름과 설명이 한 자리에서 매인다.
    described = {
        key[len("tool.") :]
        for key in template_keys()
        if key.startswith("tool.")
    }
    assert set(TOOL_NAMES) <= described


def test_거절_코드마다_값_키_집합이_닫혀_있다() -> None:
    """코드 하나로 파서를 세우려면 그 코드의 칸 집합이 표에 있어야 한다."""
    assert set(REFUSAL_VALUE_KEYS) == set(REFUSAL_CODE_TOKENS)
    assert set(REFUSAL_REQUIRED_KEYS) == set(REFUSAL_CODE_TOKENS)
    for code in REFUSAL_CODE_TOKENS:
        allowed = REFUSAL_VALUE_KEYS[code]
        assert len(set(allowed)) == len(allowed), code
        assert set(REFUSAL_REQUIRED_KEYS[code]) <= set(allowed), code


def test_고지_종류마다_값_키_집합이_닫혀_있다() -> None:
    """고지도 거절과 같은 규율이다 — 종류가 칸 집합을 정한다."""
    assert set(NOTICE_VALUE_KEYS) == set(NOTICE_KIND_TOKENS)
    assert set(NOTICE_REQUIRED_KEYS) == set(NOTICE_KIND_TOKENS)
    for kind in NOTICE_KIND_TOKENS:
        allowed = NOTICE_VALUE_KEYS[kind]
        assert len(set(allowed)) == len(allowed), kind
        assert set(NOTICE_REQUIRED_KEYS[kind]) <= set(allowed), kind


# -------------------------------------------------------------- 3) 문장 틀


def test_the_template_tables_carry_the_same_keys_and_placeholders() -> None:
    """표 사이 동일성 — 키가 같고, 같은 키의 자리표시자도 같다.

    표가 하나뿐인 지금은 통과가 자명하다. 시험이 **먼저** 서 있어야 둘째 표가
    서는 날 그 표의 결손이 그 자리에서 드러난다.
    """
    reference_name = ENGLISH
    reference = template_keys(reference_name)
    for name, table in TEMPLATE_TABLES.items():
        assert template_keys(name) == reference, name
        for key in reference:
            assert placeholders(table[key]) == placeholders(
                TEMPLATE_TABLES[reference_name][key]
            ), (name, key)


def test_placeholders_reads_the_named_slots() -> None:
    assert placeholders("no slots here") == frozenset()
    assert placeholders("{node_no} of {stage_tag}") == frozenset(
        {"node_no", "stage_tag"}
    )


def test_an_unnamed_placeholder_is_refused() -> None:
    """순서에 기대는 문장은 표를 갈아 끼울 때 뜻이 조용히 바뀐다."""
    for template in ("{} alone", "{0} first"):
        with pytest.raises(ValueError, match="unnamed placeholder"):
            placeholders(template)


def test_text_refuses_a_key_outside_the_table() -> None:
    with pytest.raises(KeyError, match="template key outside the table"):
        text("no.such.sentence")
    with pytest.raises(KeyError, match="no template table"):
        template_keys("xx")


def test_text_matches_the_placeholders_exactly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """남는 인자도 모자란 인자도 loud — 조용히 버리거나 채우지 않는다."""
    monkeypatch.setitem(
        interface_text.TEMPLATE_TABLES,
        ENGLISH,
        {"probe.one": "node {node_no} carries {stage_tag}"},
    )
    assert (
        text("probe.one", node_no=7, stage_tag="concept")
        == "node 7 carries concept"
    )
    with pytest.raises(KeyError, match="missing stage_tag"):
        text("probe.one", node_no=7)
    with pytest.raises(KeyError, match="unexpected extra"):
        text("probe.one", node_no=7, stage_tag="concept", extra=1)


# ------------------------------------------------- 4) 카탈로그 밖의 한국어

# 훑는 자리는 **부르는 쪽이 만나는 두 패키지**다.
_SCANNED_PACKAGES: Tuple[str, ...] = ("lncontext", "lncontextservice", "lnhermes")

_HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")

# 카탈로그 밖에 한국어로 남아도 되는 문자열 — **데이터**뿐이다. 자리마다 왜
# 데이터인지가 적혀 있어야 한다: 이유 없이 목록이 자라면 이 시험이 «훑고
# 지나가는» 시험이 된다.
_ALLOWED: Mapping[str, Mapping[str, str]] = {
    "body/schema.py": {
        "프로젝트 루트": (
            "부트스트랩 루트의 요지 — **저장된 값**이라 갈아 끼우려면 저장 "
            "형태의 상향이 필요하다(이 단계의 몫이 아니다)"
        ),
        "(상향 전 이동 — 사유 미기록)": (
            "옛 저장소에 실제로 박혀 있는 값 — 상향이 이 값을 찾아 새 문구로 "
            "갈아 끼운다(찾을 값이 바뀌면 상향이 아무것도 못 찾는다)"
        ),
    },
    "search/lexical_index.py": {
        "[가-힣]": (
            "한글 덩어리를 가르는 문자 범위 — 문면이 아니라 정규식의 부호다"
        ),
    },
    "verbatim/verbatim_query.py": {
        "[0-9A-Za-z_]+|[가-힣]+": (
            "낱말 쪼개기의 문자 범위 — 문면이 아니라 정규식의 부호다"
        ),
    },
    "window/access_segment_table.py": {
        "쓰기": (
            "구간 부류의 **토큰** — 창이 비교하는 값이라 문면이 아니다"
        ),
    },
}

_LEGACY_REASON = (
    "옛 저장소에 실제로 박혀 있는 어휘 — 상향이 **이 값을 찾아** 토큰으로 갈아 "
    "끼운다. 찾을 값이 바뀌면 상향이 아무것도 못 찾고, 그 실패는 조용하다."
)

# 문면이 **함수 하나 통째로** 데이터인 자리 — 그 함수가 짓는 문자열은 우리가
# 내보내는 말이 아니라 **디스크에 이미 적힌 파일의 내용**이고, 이행은 그 내용과
# 글자 단위로 같을 때만 선다. 영어로 갈아 끼우면 그 파일들이 조용히 이행 대상에서
# 빠진다(그 침묵이 바로 이 목록이 존재하는 이유다).
_ALLOWED_FUNCTIONS: Mapping[str, Mapping[str, str]] = {
    "body/stage_definition_migration.py": {"_FORMER_KOREAN": _LEGACY_REASON},
    "body/schema.py": {
        "LEGACY_DISPOSITIONS": _LEGACY_REASON,
        "LEGACY_MIGRATION_CAUSES": _LEGACY_REASON,
        "LEGACY_TREE_STATES": _LEGACY_REASON,
        "LEGACY_HIT_RESPONSES": _LEGACY_REASON,
        "LEGACY_CANCEL_REASONS": _LEGACY_REASON,
    },

}


def _enclosing_names(tree: ast.AST) -> Dict[int, str]:
    """줄 번호 → 그 줄을 감싸는 함수·최상위 배정의 이름."""
    names: Dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            named = node.name
        elif isinstance(node, ast.Assign) and isinstance(
            node.targets[0], ast.Name
        ):
            named = node.targets[0].id
        elif isinstance(node, ast.AnnAssign) and isinstance(
            node.target, ast.Name
        ):
            named = node.target.id
        else:
            continue
        for line in range(node.lineno, (node.end_lineno or node.lineno) + 1):
            names.setdefault(line, named)
    return names


def _literal_lines(path: Path) -> Iterator[Tuple[int, str]]:
    """그 파일의 문자열 리터럴 중 **독스트링이 아닌** 것 전량.

    독스트링의 판정은 «문장 하나가 문자열 그 자체인가»다 — 모듈·클래스·함수의
    머리뿐 아니라 칸 아래 붙는 속성 독스트링(PEP 224 꼴)도 값이 아니라 주석이라
    같은 자리에 선다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Expr):
            continue
        if not isinstance(node.value, ast.Constant):
            continue
        if not isinstance(node.value.value, str):
            continue
        for line in range(node.lineno, (node.end_lineno or node.lineno) + 1):
            docstrings.add(line)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        if not isinstance(node.value, str) or node.lineno in docstrings:
            continue
        yield node.lineno, node.value


def _without_sql_comments(literal: str) -> str:
    """SQL 문자열 안의 ``--`` 줄은 **주석**이다 — 문면으로 세지 않는다."""
    return "\n".join(
        line
        for line in literal.splitlines()
        if not line.lstrip().startswith("--")
    )


def test_카탈로그_밖에_한국어_문면이_없다() -> None:
    """문면은 카탈로그가 지고, 로그·예외는 제자리에서 영어다.

    남아도 되는 것은 **데이터**뿐이고, 그 전량이 :data:`_ALLOWED` 에 이유와
    함께 적혀 있다. 주석·독스트링은 한국어 그대로다 — 우리가 읽는 자리이지
    부르는 쪽이 만나는 자리가 아니다.
    """
    root = Path(interface_text.__file__).resolve().parent.parent
    offences: List[str] = []
    for package in _SCANNED_PACKAGES:
        for path in sorted((root / package).rglob("*.py")):
            relative = path.relative_to(root / package).as_posix()
            allowed = _ALLOWED.get(relative, {})
            functions = _ALLOWED_FUNCTIONS.get(relative, {})
            enclosing = _enclosing_names(
                ast.parse(path.read_text(encoding="utf-8"))
            )
            for line, literal in _literal_lines(path):
                if not _HANGUL.search(_without_sql_comments(literal)):
                    continue
                if literal in allowed:
                    continue
                if enclosing.get(line) in functions:
                    continue
                offences.append(
                    f"{package}/{relative}:{line} {literal[:70]!r}"
                )
    assert offences == [], "\n".join(offences)


def test_부르는_자리의_문장_키가_전부_표_안이다() -> None:
    """``text("...")`` 의 리터럴 키 전량이 카탈로그에 있다.

    :func:`~lncontext.interface_text.text` 는 없는 키에 loud raise 하지만, 그
    자리가 드물게만 도는 가지면 오타가 **그 가지가 처음 도는 날**에야 드러난다.
    여기서는 부르는 자리를 전수로 훑어 그 날을 앞당긴다(키를 계산해 고르는
    자리는 리터럴이 아니라 여기서 안 보이고, 그 자리들은 각자의 시험이 진다).
    """
    root = Path(interface_text.__file__).resolve().parent.parent
    known = template_keys()
    missing: List[str] = []
    for path in sorted(root.rglob("*.py")):
        if path.name == "interface_text.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            if not isinstance(node.func, ast.Name) or node.func.id != "text":
                continue
            if not node.args:
                continue
            first = node.args[0]
            if not isinstance(first, ast.Constant):
                continue
            if not isinstance(first.value, str) or first.value in known:
                continue
            missing.append(
                f"{path.relative_to(root)}:{node.lineno} {first.value}"
            )
    assert missing == [], "\n".join(missing)


def test_허용_목록에_죽은_항목이_없다() -> None:
    """더는 안 쓰이는 예외는 **지워야 할 것**이지 남겨 둘 것이 아니다.

    허용 목록은 자라기만 하는 자리가 되기 쉽다 — 실물이 사라진 뒤에도 남은 줄은
    «여기는 봐준다»만 다음 사람에게 옮긴다.
    """
    root = Path(interface_text.__file__).resolve().parent.parent

    def scanned(relative: str) -> Path:
        """The one scanned package that holds *relative* — the keys are package-relative."""
        found = [root / package / relative for package in _SCANNED_PACKAGES if (root / package / relative).is_file()]
        assert len(found) == 1, (relative, found)
        return found[0]

    for relative, literals in _ALLOWED.items():
        source = scanned(relative).read_text(encoding="utf-8")
        present = {
            node.value
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
        }
        for literal in literals:
            assert literal in present, (relative, literal)
    for relative, names in _ALLOWED_FUNCTIONS.items():
        source = scanned(relative).read_text(encoding="utf-8")
        enclosing = set(_enclosing_names(ast.parse(source)).values())
        for name in names:
            assert name in enclosing, (relative, name)


def test_남아도_되는_한국어는_이유가_적혀_있다() -> None:
    """허용 목록은 «데이터라서»의 이유를 자리마다 진다 — 없는 이유는 없다."""
    for table in (_ALLOWED, _ALLOWED_FUNCTIONS):
        for relative, entries in table.items():
            assert entries, relative
            for entry, reason in entries.items():
                assert reason.strip(), (relative, entry)
