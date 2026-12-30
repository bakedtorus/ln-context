"""도메인 주입 — 층 어휘·전이 표가 파일 하나로 갈아 끼워진다.

과녁 넷: 1) 사슬만 적은 파일이 기본 동작(순차 전이)으로 선다 2) 갈래 표를 주면
그 표가 진실이고 «닫힘이 표현되지 않는 갈래»(창고)가 성립한다 3) 형태의 병은
전부 경로를 실은 loud한 거절이다(조용한 기본값 대체 0) 4) **의미의 판정은 이
로더의 것이 아니다** — 표의 규칙은 ``ProcessDefinition`` 한 자리에만 산다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pytest

from lncontext.body.domain_definition import (
    ALLOWED_KEYS,
    load_domain_definition,
)

# 이야기를 쓰는 프로젝트의 어휘 — 뿌리에서 갈래지는 표의 실물 하나.
_BRANCHING: Dict[str, Any] = {
    "chain_order": [
        "project",
        "시즌",
        "이야기구성",
        "reflection",
        "배경설정",
    ],
    "transitions": {
        "project": ["시즌", "배경설정"],
        "시즌": ["이야기구성"],
        "이야기구성": ["reflection"],
        "reflection": [],
        "배경설정": ["배경설정"],
    },
    "disposition_tags": ["reflection"],
}


def _written(tmp_path: Path, document: Any, name: str = "domain.json") -> str:
    path = tmp_path / name
    path.write_text(
        json.dumps(document, ensure_ascii=False), encoding="utf-8"
    )
    return str(path)


# ------------------------------------------------------------------ 정상


def test_a_chain_only_file_stands_as_a_chain(tmp_path: Path) -> None:
    """``chain_order`` 하나면 표는 순차 사슬이다(주지 않은 것을 안 지어낸다)."""
    definition = load_domain_definition(
        _written(tmp_path, {"chain_order": ["project", "구상", "reflection"]})
    )
    assert definition.chain_order() == ("project", "구상", "reflection")
    assert definition.root_tag() == "project"
    assert definition.allowed_from("project") == ("구상",)
    assert definition.allowed_from("구상") == ("reflection",)
    assert definition.is_terminal("reflection")
    # 처분 어휘는 설정 대상이 아니라 도구의 것이다 — 파일에 없어도 서 있다.
    assert definition.disposition_vocabulary() == ("done", "changed")
    assert definition.disposition_write_vocabulary() == ("done",)
    assert definition.allows_disposition("reflection")


def test_a_branching_table_makes_a_warehouse_branch(tmp_path: Path) -> None:
    """갈래 표를 주면 그 표가 진실 — 창고 갈래는 닫힘이 표현되지 않는다."""
    definition = load_domain_definition(_written(tmp_path, _BRANCHING))
    assert definition.allows("project", "시즌")
    assert definition.allows("project", "배경설정")
    # 창고 갈래: 처분 층에 못 닿으니 자기 중첩이 규칙 위반이 아니다.
    assert not definition.can_reach_disposition("배경설정")
    assert definition.allows("배경설정", "배경설정")
    # 작업 갈래: 사슬의 보증이 살아 있다.
    assert definition.can_reach_disposition("시즌")
    assert definition.is_terminal("reflection")


def test_the_disposition_tags_key_moves_the_terminal(tmp_path: Path) -> None:
    """``disposition_tags`` 는 «매듭이 서는 층»을 도메인의 이름으로 옮긴다."""
    definition = load_domain_definition(
        _written(
            tmp_path,
            {
                "chain_order": ["project", "집필", "릴리즈"],
                "disposition_tags": ["릴리즈"],
            },
        )
    )
    assert definition.allows_disposition("릴리즈")
    assert not definition.allows_disposition("집필")
    assert definition.can_reach_disposition("project")


# ------------------------------------------------------------------ loud


def test_a_missing_file_is_loud_with_its_path(tmp_path: Path) -> None:
    """없는 파일은 조용한 기본 사슬이 아니라 경로를 실은 거절이다."""
    absent = str(tmp_path / "없는-파일.json")
    with pytest.raises(ValueError) as raised:
        load_domain_definition(absent)
    assert absent in str(raised.value)


def test_broken_json_is_loud(tmp_path: Path) -> None:
    path = tmp_path / "domain.json"
    path.write_text('{"chain_order": [', encoding="utf-8")
    with pytest.raises(ValueError) as raised:
        load_domain_definition(str(path))
    assert "is not JSON" in str(raised.value)
    assert str(path) in str(raised.value)


def test_the_top_level_must_be_an_object(tmp_path: Path) -> None:
    with pytest.raises(ValueError) as raised:
        load_domain_definition(_written(tmp_path, ["project", "reflection"]))
    assert "top level" in str(raised.value)


@pytest.mark.parametrize(
    "document,expected",
    [
        ({}, "has no 'chain_order'"),
        ({"chain_order": []}, "is an empty array"),
        ({"chain_order": "project"}, "has to be an array"),
        ({"chain_order": ["project", 7]}, "has to be a string"),
    ],
)
def test_the_chain_order_is_a_non_empty_list_of_strings(
    tmp_path: Path, document: Dict[str, Any], expected: str
) -> None:
    """필수 키의 형태는 넷 다 loud — 어느 것도 조용히 접히지 않는다."""
    with pytest.raises(ValueError) as raised:
        load_domain_definition(_written(tmp_path, document))
    assert expected in str(raised.value)


@pytest.mark.parametrize(
    "table,expected",
    [
        ({"project": "reflection"}, "has to be an array"),
        ({"project": ["reflection", 3]}, "has to be a string"),
    ],
)
def test_a_transition_row_is_a_list_of_strings(
    tmp_path: Path, table: Dict[str, Any], expected: str
) -> None:
    with pytest.raises(ValueError) as raised:
        load_domain_definition(
            _written(
                tmp_path,
                {"chain_order": ["project", "reflection"], "transitions": table},
            )
        )
    assert expected in str(raised.value)


def test_the_transitions_key_must_be_an_object(tmp_path: Path) -> None:
    with pytest.raises(ValueError) as raised:
        load_domain_definition(
            _written(
                tmp_path,
                {"chain_order": ["project", "reflection"], "transitions": []},
            )
        )
    assert "has to be an object" in str(raised.value)


def test_an_unknown_key_carries_the_whole_allowed_list(
    tmp_path: Path,
) -> None:
    """오타는 «없는 절»로 조용히 접히면 안 된다 — 허용 키 전량을 싣고 거절한다."""
    with pytest.raises(ValueError) as raised:
        load_domain_definition(
            _written(
                tmp_path,
                {
                    "chain_order": ["project", "reflection"],
                    "transitons": {"project": ["reflection"]},
                },
            )
        )
    message = str(raised.value)
    assert "transitons" in message
    assert all(key in message for key in ALLOWED_KEYS)


def test_an_underscore_key_is_a_comment_not_a_typo(tmp_path: Path) -> None:
    """``_`` 접두 키는 주석이다 — JSON에 주석 문법이 없어 설정 파일들이 쓰는
    관례(``.mcp.json`` 의 ``_설명``)를 그대로 받는다. 접두가 명시적이라 오타
    방어(위 시험)는 그대로다."""
    definition = load_domain_definition(
        _written(
            tmp_path,
            {
                "_설명": "이 줄은 사람을 위한 주석이다",
                "chain_order": ["project", "reflection"],
            },
        )
    )
    assert definition.chain_order() == ("project", "reflection")


def test_the_disposition_vocabulary_is_not_a_domains_to_set(
    tmp_path: Path,
) -> None:
    """처분 어휘는 도구의 의미론이라 키 자체가 없다 — 주면 거절된다."""
    with pytest.raises(ValueError) as raised:
        load_domain_definition(
            _written(
                tmp_path,
                {
                    "chain_order": ["project", "reflection"],
                    "disposition_vocabulary": ["끝", "고침"],
                },
            )
        )
    message = str(raised.value)
    assert "disposition_vocabulary" in message
    assert all(key in message for key in ALLOWED_KEYS)


# --------------------------------------------------- 의미 판정은 표의 몫이다


def test_a_meaning_error_comes_up_from_the_process_definition(
    tmp_path: Path,
) -> None:
    """어휘 밖 태그의 거절 문면은 ``ProcessDefinition`` 의 것 그대로다.

    로더가 같은 판정을 한 벌 더 쓰지 않는다는 증거 — 여기서 파일 이름만 붙고
    판단의 말은 표에서 온다(규칙이 두 곳에 살면 한쪽이 낡는다).
    """
    path = _written(
        tmp_path,
        {
            "chain_order": ["project", "reflection"],
            "transitions": {"project": ["없는층"], "reflection": []},
        },
    )
    with pytest.raises(ValueError) as raised:
        load_domain_definition(path)
    message = str(raised.value)
    assert "transition table is outside the vocabulary" in message  # 표의 문면 그대로
    assert path in message  # 로더가 보탠 것은 «어느 파일인가» 하나


def test_a_self_transition_on_a_closing_branch_is_still_refused(
    tmp_path: Path,
) -> None:
    """사슬 보증이 있는 갈래의 자기 전이 — 이 판정도 표에서 올라온다."""
    with pytest.raises(ValueError) as raised:
        load_domain_definition(
            _written(
                tmp_path,
                {
                    "chain_order": ["project", "reflection"],
                    "transitions": {
                        "project": ["project", "reflection"],
                        "reflection": [],
                    },
                },
            )
        )
    assert "not a derivation" in str(raised.value)


def test_a_domain_file_without_concept_nesting_still_nests_concepts(
    tmp_path: Path,
) -> None:
    """세대 바로 아래 층의 자기 전이는 파일에 없어도 선다.

    세대 아래 같은 stage 자식이 상한에 닿으면 새 컨셉은 기존 컨셉 아래로만 갈
    수 있으므로, «컨셉 → 구조설계»만 적은 도메인 파일도 컨셉 아래 컨셉을 받는다.
    """
    definition = load_domain_definition(
        _written(
            tmp_path,
            {
                "chain_order": [
                    "프로젝트", "세대", "컨셉", "구조설계", "동작설계",
                    "구현", "통합", "반성", "창고",
                ],
                "transitions": {
                    "프로젝트": ["세대", "창고"],
                    "세대": ["컨셉"],
                    "컨셉": ["구조설계"],
                    "구조설계": ["동작설계"],
                    "동작설계": ["구현"],
                    "구현": ["통합"],
                    "통합": ["반성"],
                    "반성": [],
                    "창고": ["창고"],
                },
                "disposition_tags": ["반성"],
            },
        )
    )
    assert definition.concept_tags() == ("컨셉",)
    assert definition.allowed_from("컨셉") == ("구조설계", "컨셉")
    assert not definition.allows("구조설계", "구조설계")


# ------------------------------------------------ 신뢰 수준

# 기본 사슬을 낱말 그대로 적은 파일 — 신뢰 수준 키가 서기 전의 기본 도메인 파일 꼴.
_OLD_DEFAULT: Dict[str, Any] = {
    "chain_order": [
        "project", "generation", "idea", "probe", "concept", "structure",
        "behaviour", "implementation", "integration", "reflection",
    ],
    "transitions": {
        "project": ["generation", "idea", "probe"],
        "generation": ["concept"],
        "idea": ["idea"],
        "probe": ["probe"],
        "concept": ["structure", "concept"],
        "structure": ["behaviour"],
        "behaviour": ["implementation"],
        "implementation": ["integration"],
        "integration": ["reflection"],
        "reflection": [],
    },
    "disposition_tags": ["reflection"],
}

# 지금의 기본 사슬 — potential_problem 창고가 든 꼴.
_DEFAULT_RESTATED: Dict[str, Any] = {
    "chain_order": [
        "project", "generation", "idea", "probe", "potential_problem",
        "concept", "structure", "behaviour", "implementation", "integration",
        "reflection",
    ],
    "transitions": {
        "project": ["generation", "idea", "probe", "potential_problem"],
        "generation": ["concept"],
        "idea": ["idea"],
        "probe": ["probe"],
        "potential_problem": ["potential_problem"],
        "concept": ["structure", "concept"],
        "structure": ["behaviour"],
        "behaviour": ["implementation"],
        "implementation": ["integration"],
        "integration": ["reflection"],
        "reflection": [],
    },
    "disposition_tags": ["reflection"],
}


def test_the_level_keys_declare_each_stage_level(tmp_path: Path) -> None:
    """두 키는 그 수준을 갖는 stage 목록이고, 선언 없는 stage는 수준이 없다."""
    document = dict(_DEFAULT_RESTATED)
    document["unconfirmed_tags"] = ["idea", "potential_problem"]
    document["observed_tags"] = ["probe"]
    definition = load_domain_definition(_written(tmp_path, document))
    assert definition.reliability_level_of("idea") == "unconfirmed"
    assert definition.reliability_level_of("probe") == "observed"
    assert definition.reliability_level_of("potential_problem") == "unconfirmed"
    assert definition.reliability_level_of("concept") is None


def test_the_old_reviewer_key_is_read_and_changes_nothing(tmp_path: Path) -> None:
    """리뷰어 창고 선언은 없어졌다 — 옛 파일의 칸은 꼴만 보고 정의를 바꾸지 않는다."""
    document = dict(_DEFAULT_RESTATED)
    without = load_domain_definition(_written(tmp_path, document))
    document["reviewer_storehouse_tags"] = ["potential_problem"]
    assert load_domain_definition(_written(tmp_path, document)).equals(without)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("potential_problem", "has to be an array"),
        (["potential_problem", 3], "has to be a string"),
    ],
)
def test_the_reviewer_storehouse_key_is_a_list_of_strings(
    tmp_path: Path, value: Any, expected: str
) -> None:
    document = dict(_DEFAULT_RESTATED)
    document["reviewer_storehouse_tags"] = value
    path = _written(tmp_path, document)
    with pytest.raises(ValueError) as raised:
        load_domain_definition(path)
    assert expected in str(raised.value)
    assert "reviewer_storehouse_tags" in str(raised.value)
    assert path in str(raised.value)


def test_an_old_default_file_without_level_keys_still_starts(
    tmp_path: Path,
) -> None:
    """키가 없는 옛 기본 도메인 파일은 그대로 서고, 그 stage들은 수준이 없다.
    """
    definition = load_domain_definition(_written(tmp_path, _OLD_DEFAULT))
    assert definition.chain_order()[0] == "project"
    assert definition.reliability_level_of("idea") is None
    assert definition.reliability_level_of("probe") is None


def test_an_empty_level_list_is_accepted(tmp_path: Path) -> None:
    document = dict(_BRANCHING)
    document["unconfirmed_tags"] = []
    definition = load_domain_definition(_written(tmp_path, document))
    assert definition.reliability_level_of("배경설정") is None


@pytest.mark.parametrize("key", ["unconfirmed_tags", "observed_tags"])
@pytest.mark.parametrize(
    "value,expected",
    [
        ("idea", "has to be an array"),
        (["idea", 3], "has to be a string"),
        ({"idea": True}, "has to be an array"),
    ],
)
def test_a_level_key_is_a_list_of_strings(
    tmp_path: Path, key: str, value: Any, expected: str
) -> None:
    """로더는 꼴만 본다 — 문자열 목록이 아니면 경로를 실어 거절한다."""
    document = dict(_OLD_DEFAULT)
    document[key] = value
    path = _written(tmp_path, document)
    with pytest.raises(ValueError) as raised:
        load_domain_definition(path)
    assert expected in str(raised.value)
    assert key in str(raised.value)
    assert path in str(raised.value)


def test_a_stage_in_both_level_lists_is_refused(tmp_path: Path) -> None:
    """한 stage가 두 수준을 가지면 서버가 뜨지 않는다 — 그 이름을 싣는다."""
    document = dict(_OLD_DEFAULT)
    document["unconfirmed_tags"] = ["idea", "probe"]
    document["observed_tags"] = ["probe"]
    path = _written(tmp_path, document)
    with pytest.raises(ValueError) as raised:
        load_domain_definition(path)
    message = str(raised.value)
    assert "both unconfirmed and observed" in message
    assert "'probe'" in message
    assert path in message


@pytest.mark.parametrize("key", ["unconfirmed_tags", "observed_tags"])
def test_a_level_stage_outside_the_vocabulary_is_refused(
    tmp_path: Path, key: str
) -> None:
    """어휘 밖 stage의 판정은 표의 것이고 그 이름이 실린다."""
    document = dict(_OLD_DEFAULT)
    document[key] = ["없는층"]
    path = _written(tmp_path, document)
    with pytest.raises(ValueError) as raised:
        load_domain_definition(path)
    message = str(raised.value)
    assert key in message
    assert "없는층" in message
    assert "outside the vocabulary" in message
    assert path in message
