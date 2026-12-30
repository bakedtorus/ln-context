"""apply_patch 패치 문자열 → 경로들 — **형식만 읽고 셸은 흉내내지 않는다**.

과녁 여섯: **헤더 셋이 다 잡힌다**(고침·만듦·지움) · **개명은 두 자리를 낸다** ·
**파일 여럿이 든 패치는 여럿을 낸다** · **적힌 차례를 지키고 중복은 접는다** ·
**본문 줄을 헤더로 오인하지 않는다** · **모르는 꼴은 빈 답**(부르는 쪽이 크게
적는다).
"""

from __future__ import annotations

from lncontextservice.hooks.patch_file_headers import (
    ADD_FILE,
    DELETE_FILE,
    MOVE_TO,
    PATCH_TOOL_NAME,
    UPDATE_FILE,
    paths_in_patch,
)

# 라이브 실측 그대로.
MEASURED = (
    "*** Begin Patch\n"
    "*** Update File: greeting.txt\n"
    "@@\n"
    "-line 3: foo\n"
    "+foo CHANGED\n"
    "*** End Patch\n"
)


def test_도구_이름은_언제나_apply_patch다() -> None:
    """matcher를 무엇으로 걸든 훅 입력의 이름은 이 하나로 온다."""
    assert PATCH_TOOL_NAME == "apply_patch"


def test_실측_패치에서_고친_파일_하나를_읽는다() -> None:
    assert paths_in_patch(MEASURED) == ("greeting.txt",)


def test_헤더_셋이_다_잡힌다() -> None:
    patch = (
        "*** Begin Patch\n"
        f"{ADD_FILE}hello.txt\n"
        "+Hello world\n"
        f"{UPDATE_FILE}src/app.py\n"
        "@@ def greet():\n"
        '-print("Hi")\n'
        '+print("Hello, world!")\n'
        f"{DELETE_FILE}obsolete.txt\n"
        "*** End Patch\n"
    )

    assert paths_in_patch(patch) == (
        "hello.txt",
        "src/app.py",
        "obsolete.txt",
    )


def test_개명은_옛_이름과_새_이름_둘을_낸다() -> None:
    """``Move to`` 가 있으면 두 자리가 다 바뀐다 — 둘 다 적는 것이 정직하다."""
    patch = (
        "*** Begin Patch\n"
        f"{UPDATE_FILE}src/app.py\n"
        f"{MOVE_TO}src/main.py\n"
        "@@\n"
        "-a\n"
        "+b\n"
        "*** End Patch\n"
    )

    assert paths_in_patch(patch) == ("src/app.py", "src/main.py")


def test_같은_파일이_두_번_나와도_한_번만_센다() -> None:
    patch = (
        "*** Begin Patch\n"
        f"{UPDATE_FILE}a.py\n"
        "@@\n"
        "-x\n"
        "+y\n"
        f"{UPDATE_FILE}a.py\n"
        "@@\n"
        "-p\n"
        "+q\n"
        "*** End Patch\n"
    )

    assert paths_in_patch(patch) == ("a.py",)


def test_본문에_실린_헤더_모양은_헤더가_아니다() -> None:
    """추가되는 줄은 ``+`` 로, 문맥 줄은 공백으로 시작한다 — ``***`` 는 헤더뿐."""
    patch = (
        "*** Begin Patch\n"
        f"{ADD_FILE}doc.md\n"
        f"+{ADD_FILE}남의 문서.md\n"
        f" {UPDATE_FILE}문맥 줄.md\n"
        "*** End Patch\n"
    )

    assert paths_in_patch(patch) == ("doc.md",)


def test_헤더가_없으면_빈_답이다() -> None:
    """«만진 파일이 없다»가 아니라 «못 읽는다» — 그 판단은 부르는 쪽의 몫이다."""
    assert paths_in_patch("*** Begin Patch\n*** End Patch\n") == ()
    assert paths_in_patch("") == ()
    assert paths_in_patch("nl -ba greeting.txt") == ()


def test_빈_경로는_관측이_아니다() -> None:
    assert paths_in_patch(f"*** Begin Patch\n{UPDATE_FILE}   \n") == ()


def test_줄바꿈이_CRLF여도_같은_답이다() -> None:
    assert paths_in_patch(MEASURED.replace("\n", "\r\n")) == ("greeting.txt",)
