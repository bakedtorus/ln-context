"""포맷터 — 호스트 스키마를 아는 **유일한 자리**의 계약.

과녁 다섯: **구조 사실과 등급이 갈려 있다**(포맷터는 등급을 안 낸다) · **어휘가
등급 모듈과 어긋나지 않는다**(리터럴로 적힌 계약이라 시험이 지킨다) · **경로는
도구마다 다른 칸에서 온다** · **호출 인자는 문자열로 와도 dict로 편다** · **내용
해시는 도구를 안 본다**.
"""

from __future__ import annotations

from lncontext.window.compression_tier import (
    KIND_FILE,
    KIND_GENERAL,
    TIER_DOC,
    TIER_FILE,
    TIER_GENERAL,
    TIER_PLAIN,
    classify_tier,
)
from lncontext.window.hermes_message_formatter import HermesMessageFormatter
from window_stage import (
    assistant,
    call,
    deferred_call,
    patch_call,
    pinpoint_call,
    read_call,
    register_call,
    todo_call,
    user,
    write_call,
)


def _tier(msg: object) -> str:
    shaped = HermesMessageFormatter()
    assert isinstance(msg, dict)
    return classify_tier(shaped.tool_kinds(msg), shaped.all_paths_are_docs(msg))


def test_도구_종류_어휘는_등급_모듈과_같다() -> None:
    """리터럴로 적힌 계약 — 어긋나면 등급이 통째로 T1로 무너진다."""
    shaped = HermesMessageFormatter()

    assert shaped.tool_kinds(assistant(calls=[call("bash")])) == [KIND_GENERAL]
    assert shaped.tool_kinds(assistant(calls=[read_call("/a.py")])) == [
        KIND_FILE
    ]
    # 호스트 todo 도구는 **일반**이다 — 추적 단위가 항목이 된 뒤로 «리스트가
    # 끝났나»는 유지 가치의 눈금이 아니다.
    assert shaped.tool_kinds(assistant(calls=[todo_call()])) == [KIND_GENERAL]


def test_등급은_집계_우선순위로_갈린다() -> None:
    assert _tier(user("말")) == TIER_PLAIN
    assert _tier(assistant(calls=[read_call("/a.py")])) == TIER_FILE
    assert _tier(assistant(calls=[read_call("/a.md")])) == TIER_DOC
    assert _tier(assistant(calls=[todo_call()])) == TIER_GENERAL
    # 일반 도구가 하나라도 섞이면 메시지 전체가 T1이다.
    assert (
        _tier(assistant(calls=[read_call("/a.md", "c1"), call("bash", {}, "c2")]))
        == TIER_GENERAL
    )


def test_경로는_도구마다_다른_칸에서_온다() -> None:
    shaped = HermesMessageFormatter()
    msg = assistant(
        calls=[
            read_call("/a.py", "c1"),
            write_call("/b.py", "c2"),
            patch_call("/c.py", "c3"),
        ]
    )

    assert shaped.file_paths(msg) == ["/a.py", "/b.py", "/c.py"]
    assert [op for _path, op in shaped.file_operations(msg)] == [
        "read_file",
        "write_file",
        "patch",
    ]


def test_경로가_없는_파일_도구는_전부_문서_판정을_안_깬다() -> None:
    """경로 없는 호출이 all-문서 신호를 끌어내리면 T3가 조용히 T2가 된다."""
    shaped = HermesMessageFormatter()
    msg = assistant(calls=[read_call("/a.md", "c1"), call("read_file", {}, "c2")])

    assert shaped.all_paths_are_docs(msg) is True


def test_호출_인자는_문자열로_와도_dict로_편다() -> None:
    """인자의 모양을 아는 것도 호스트 스키마 지식이라 이 자리 하나가 안다."""
    shaped = HermesMessageFormatter()
    msg = assistant(calls=[pinpoint_call([421, 500], "p1")])

    assert shaped.call_arguments(msg) == [
        ("mcp__ln-context__pinpoint", {"numbers": [421, 500]})
    ]


def test_못_읽는_인자는_빈_dict이지_오류가_아니다() -> None:
    """번호를 못 줍는 사실일 뿐이다 — 번호는 결과에서도 온다."""
    shaped = HermesMessageFormatter()
    msg = {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"function": {"name": "pinpoint", "arguments": "{깨짐"}}],
    }

    assert shaped.call_arguments(msg) == [("pinpoint", {})]


# ------------------------------------------------------- 지연 도구 껍질


def test_지연_도구_껍질은_안쪽_이름과_인자로_읽힌다() -> None:
    """호스트가 도구를 지연 껍질로 부르면 바깥 이름은 늘 ``tool_call`` 이다."""
    shaped = HermesMessageFormatter()
    msg = assistant(
        "눕힌다", calls=[deferred_call(register_call(call_id="r1"))]
    )

    assert shaped.tool_names(msg) == [
        "mcp__ln-context__register_edited_item"
    ]
    assert shaped.call_arguments(msg) == [
        ("mcp__ln-context__register_edited_item", {"gist": "결정"})
    ]


def test_껍질의_안쪽_인자가_JSON_문자열이어도_편다() -> None:
    """안쪽은 dict가 보통이지만 문자열로 오는 길도 열려 있다."""
    shaped = HermesMessageFormatter()
    msg = {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "p1",
                "function": {
                    "name": "tool_call",
                    "arguments": (
                        '{"name": "pinpoint",'
                        ' "arguments": "{\\"numbers\\": [421, 500]}"}'
                    ),
                },
            }
        ],
    }

    assert shaped.tool_names(msg) == ["pinpoint"]
    assert shaped.call_arguments(msg) == [
        ("pinpoint", {"numbers": [421, 500]})
    ]


def test_껍질로_온_파일_도구도_경로를_낸다() -> None:
    """부류·경로·등급이 전부 이름 하나에 달려 있다."""
    shaped = HermesMessageFormatter()
    msg = assistant(calls=[deferred_call(read_call("/a.md", "c1"))])

    assert shaped.file_operations(msg) == [("/a.md", "read_file")]
    assert shaped.file_paths(msg) == ["/a.md"]
    assert shaped.all_paths_are_docs(msg) is True
    assert _tier(msg) == TIER_DOC


def test_안쪽_이름이_없는_껍질은_바깥_이름_그대로다() -> None:
    """지어내지 않는다 — 안쪽 이름이 없거나 문자열이 아니면 껍질이 곧 이름이다."""
    shaped = HermesMessageFormatter()
    nameless = assistant(calls=[call("tool_call", {"arguments": {"a": 1}})])
    not_a_string = assistant(calls=[call("tool_call", {"name": 7})])

    assert shaped.tool_names(nameless) == ["tool_call"]
    assert shaped.call_arguments(nameless) == [
        ("tool_call", {"arguments": {"a": 1}})
    ]
    assert shaped.tool_names(not_a_string) == ["tool_call"]
    assert shaped.call_arguments(not_a_string) == [("tool_call", {"name": 7})]


def test_인자를_안_나르는_메시지는_빈_목록이다() -> None:
    shaped = HermesMessageFormatter()

    assert shaped.call_arguments(user("말")) == []


def test_내용_해시는_도구를_안_본다() -> None:
    """균일 키라 간헐적인 칸(tool_calls)은 재료가 못 된다."""
    shaped = HermesMessageFormatter()
    plain = assistant("같은 말")
    with_calls = assistant("같은 말", calls=[read_call("/a.py")])

    assert shaped.content_key(plain) == shaped.content_key(with_calls)
    assert shaped.content_key(plain) != shaped.content_key(assistant("다른 말"))
    assert shaped.content_key(plain) != shaped.content_key(user("같은 말"))


def test_본문은_파트_리스트여도_같은_문자열로_편다() -> None:
    shaped = HermesMessageFormatter()
    msg = {
        "role": "user",
        "content": [{"type": "text", "text": "가"}, "나", {"type": "image"}],
    }

    assert shaped.content_text(msg) == "가\n나"


def test_형식보존_사본은_원본을_안_건드린다() -> None:
    shaped = HermesMessageFormatter()
    msg = assistant("말", calls=[read_call("/a.py")], reasoning="생각")

    assert "tool_calls" not in shaped.without_tool_calls(msg)
    assert "reasoning" not in shaped.without_reasoning(msg)
    assert shaped.with_content(msg, "다른 말")["content"] == "다른 말"
    assert msg["tool_calls"] and msg["reasoning"] == "생각"
    assert msg["content"] == "말"


def test_합성_비계와_빈_assistant를_알아본다() -> None:
    shaped = HermesMessageFormatter()
    scaffold = dict(assistant("무엇"), _thinking_prefill=True)

    assert shaped.is_synthetic(scaffold) is True
    assert shaped.is_synthetic(assistant("무엇")) is False
    assert shaped.is_empty_assistant(assistant("")) is True
    assert shaped.is_empty_assistant(assistant("(empty)")) is True
    assert shaped.is_empty_assistant(user("")) is False
    # 호출이 곧 내용이다 — 걷으면 뒤따르는 도구 결과가 고아가 된다.
    with_call = assistant("", calls=[call("bash", {"cmd": "ls"}, "t1")])
    assert shaped.is_empty_assistant(with_call) is False
