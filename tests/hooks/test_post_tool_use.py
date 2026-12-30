"""PostToolUse 훅 — 파일 도구의 경로를 저장소 옆에 적고, 그 밖엔 아무것도 안 한다.

과녁 아홉: **파일 도구만 관측된다**(Bash·검색은 줄을 안 남긴다 — 명령줄을 파싱하지
않는 것이 결정이다) · **경로는 cwd 기준으로 절대화된다**(상대경로는 다음 세션에서
다른 파일을 가리킨다) · **CC 도구는 응답과 무관하게 결과로 접힌다**(읽음/씀 —
구조화된 칸을 주고 도구가 성공하면 그 일이 일어났다) · **Codex의 apply_patch는
패치가 고치는 파일 전부를 낳되 행위 값은 응답이 정한다**(성공이 확인되면 «씀») ·
**성공이 확인되지 않은 응답은 전부 «시도»로 남는다**(실패·무변경·모르는 꼴·응답
없음 — 모르면 시도라야 거짓이 안 생긴다) · **헤더를 못 읽은 패치는 일지에 남는다**
(조용한 폴백 금지) · **저장소가 없으면 조용히 exit 0** · **무슨 일이 있어도
exit 0** · **등재된 항목은 안 건드린다**.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pytest
from hook_stage import HookStage
from write_stage import CONCEPT

from lncontextservice.hooks import post_tool_use
from lncontextservice.hooks.observed_path import (
    OP_READ,
    OP_TRIED_TO_PATCH,
    OP_WRITE,
)


# 실 응답 꼴 — 성공 표식은 실행 봉투 뒤에 실려 온다.
PATCH_SUCCESS = (
    "Exit code: 0\n"
    "Wall time: 0.2 seconds\n"
    "Output:\n"
    "Success. Updated the following files:\n"
    "M greeting.txt\n"
)
PATCH_FAILURE = (
    "apply_patch verification failed: Failed to find expected lines in "
    "/p/greeting.txt:\n> 없는 줄\n"
)
ONE_FILE_PATCH = (
    "*** Begin Patch\n"
    "*** Update File: greeting.txt\n"
    "@@\n"
    "-line 3: foo\n"
    "+foo CHANGED\n"
    "*** End Patch\n"
)


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def test_읽기_도구는_읽음으로_관측된다(stage: HookStage) -> None:
    code = post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(
            hook_event_name="PostToolUse",
            tool_name="Read",
            tool_input={"file_path": "src/lncontextservice/hooks/warm_supply.py"},
        ),
    )

    assert code == 0
    lines = stage.observed_lines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["op"] == OP_READ
    assert entry["path"] == str(
        stage.root / "src/lncontextservice/hooks/warm_supply.py"
    )
    assert isinstance(entry["at"], float)


def test_편집_도구는_씀으로_관측된다(stage: HookStage) -> None:
    for tool, field in (
        ("Edit", "file_path"),
        ("Write", "file_path"),
        ("MultiEdit", "file_path"),
        ("NotebookEdit", "notebook_path"),
    ):
        post_tool_use.run_hook(
            post_tool_use.HOOK_NAME,
            post_tool_use.handle,
            stage.payload(tool_name=tool, tool_input={field: f"src/{tool}.py"}),
        )

    ops = [json.loads(line)["op"] for line in stage.observed_lines()]
    # 구조화된 칸을 주는 도구라 «시도»가 아니라 **결과**를 적는다 — 갈리는 자리는
    # Codex의 ``apply_patch`` 하나뿐이다.
    assert ops == [OP_WRITE] * 4
    assert OP_WRITE != OP_TRIED_TO_PATCH


def test_CC_도구는_응답과_무관하게_그대로다(stage: HookStage) -> None:
    """응답을 보는 갈래는 ``apply_patch`` 하나다 — 표의 도구는 안 갈린다."""
    for tool, op, response in (
        ("Read", OP_READ, ""),
        ("Read", OP_READ, PATCH_FAILURE),
        ("Edit", OP_WRITE, PATCH_FAILURE),
        ("Write", OP_WRITE, {"filePath": "src/x.py", "success": False}),
    ):
        post_tool_use.run_hook(
            post_tool_use.HOOK_NAME,
            post_tool_use.handle,
            stage.payload(
                tool_name=tool,
                tool_input={"file_path": "src/x.py"},
                tool_response=response,
            ),
        )

    ops = [json.loads(line)["op"] for line in stage.observed_lines()]
    assert ops == [OP_READ, OP_READ, OP_WRITE, OP_WRITE]


def test_파일_도구가_아니면_줄을_안_남긴다(stage: HookStage) -> None:
    """명령줄을 파싱하지 않는다 — 알려진 경계이지 실패가 아니다."""
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(tool_name="Bash", tool_input={"command": "rm -rf x.py"}),
    )

    assert stage.observed_lines() == []


def test_절대경로는_그대로_상대경로는_cwd_기준(stage: HookStage) -> None:
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(tool_name="Read", tool_input={"file_path": str(stage.root / "hosts")}),
    )
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(tool_name="Read", tool_input={"file_path": "./a/../b.py"}),
    )

    paths = [json.loads(line)["path"] for line in stage.observed_lines()]
    assert paths == [str(stage.root / "hosts"), str(stage.root / "b.py")]


def test_성공이_확인된_패치는_고치는_파일_전부가_씀이다(
    stage: HookStage,
) -> None:
    """전부-아니면-전무 — 표식 하나가 그 패치의 파일 전부를 승격시킨다."""
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(
            hook_event_name="PostToolUse",
            tool_name="apply_patch",
            tool_input={
                "command": (
                    "*** Begin Patch\n"
                    "*** Add File: hello.txt\n"
                    "+Hello world\n"
                    "*** Update File: src/app.py\n"
                    "@@\n"
                    "-a\n"
                    "+b\n"
                    "*** Delete File: obsolete.txt\n"
                    "*** End Patch\n"
                )
            },
            tool_response=PATCH_SUCCESS,
        ),
    )

    entries = [json.loads(line) for line in stage.observed_lines()]
    assert [entry["path"] for entry in entries] == [
        str(stage.root / "hello.txt"),
        str(stage.root / "src/app.py"),
        str(stage.root / "obsolete.txt"),
    ]
    # 만듦·고침·지움을 헤더별로 가르지 않는다 — 소비처가 묻는 것은 그것이 아니다.
    assert {entry["op"] for entry in entries} == {OP_WRITE}
    assert stage.journal_text() == ""


def test_실측된_한_파일_패치도_그대로_눕는다(stage: HookStage) -> None:
    """Codex 의 실 payload 꼴."""
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(
            tool_name="apply_patch",
            tool_input={"command": ONE_FILE_PATCH},
            tool_response=PATCH_SUCCESS,
        ),
    )

    entry = json.loads(stage.observed_lines()[0])
    assert entry == {
        "path": str(stage.root / "greeting.txt"),
        "op": OP_WRITE,
        "at": entry["at"],
    }


@pytest.mark.parametrize(
    "response",
    (
        # 확인된 실패 문면들(codex 실행 파일 · rollout 기록).
        PATCH_FAILURE,
        "apply_patch verification failed: invalid hunk at line 2, "
        "Update file hunk for path 'greeting.txt' is empty",
        "Failed to parse apply_patch input, unexpected end of patch",
        "The first line of the patch must be '*** Begin Patch'",
        "The last line of the patch must be '*** End Patch'",
        "'*** Rename File: a' is not a valid hunk header. Valid hunk "
        "headers: '*** Add File: {path}', '*** Delete File: {path}', "
        "'*** Update File: {path}'",
        # 무변경 — «성공»의 이웃이지만 성공이 아니다.
        "No files were modified.",
        # 모르는 꼴 · 빈 응답.
        "Patch applied cleanly.",
        "",
    ),
)
def test_성공이_확인되지_않은_응답은_시도로_남는다(
    stage: HookStage, response: str
) -> None:
    """열거하지 않은 것은 성공이 아니다 — 모르면 시도라야 거짓이 안 생긴다."""
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(
            tool_name="apply_patch",
            tool_input={"command": ONE_FILE_PATCH},
            tool_response=response,
        ),
    )

    entry = json.loads(stage.observed_lines()[0])
    assert entry["path"] == str(stage.root / "greeting.txt")
    assert entry["op"] == OP_TRIED_TO_PATCH
    # 아는 데까지 적은 것이지 «못 읽은 것»이 아니라, 일지는 조용하다.
    assert stage.journal_text() == ""


@pytest.mark.parametrize(
    "response",
    (
        {"stdout": PATCH_SUCCESS, "success": True},
        [{"type": "input_text", "text": PATCH_SUCCESS}],
        123,
        None,
        True,
    ),
)
def test_텍스트를_못_꺼내는_응답도_시도다(
    stage: HookStage, response: object
) -> None:
    """모르는 그릇의 속을 뒤지지 않는다 — 짐작이 코드에 박히면 그것이 부채다."""
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(
            tool_name="apply_patch",
            tool_input={"command": ONE_FILE_PATCH},
            tool_response=response,
        ),
    )

    assert json.loads(stage.observed_lines()[0])["op"] == OP_TRIED_TO_PATCH


def test_응답_칸_자체가_없으면_시도다(stage: HookStage) -> None:
    """칸이 안 오는 무대(옛 Codex·손으로 부른 훅)에서도 거짓이 안 생긴다."""
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(
            tool_name="apply_patch", tool_input={"command": ONE_FILE_PATCH}
        ),
    )

    assert json.loads(stage.observed_lines()[0])["op"] == OP_TRIED_TO_PATCH


def test_성공과_실패가_섞이면_값도_갈린다(stage: HookStage) -> None:
    """한 세션에 둘이 섞이면 목록의 절도 둘이 된다 — 이 변경의 눈에 보이는 결과."""
    for patch_path, response in (
        ("landed.txt", PATCH_SUCCESS),
        ("bounced.txt", PATCH_FAILURE),
    ):
        post_tool_use.run_hook(
            post_tool_use.HOOK_NAME,
            post_tool_use.handle,
            stage.payload(
                tool_name="apply_patch",
                tool_input={
                    "command": (
                        "*** Begin Patch\n"
                        f"*** Update File: {patch_path}\n"
                        "@@\n-a\n+b\n"
                        "*** End Patch\n"
                    )
                },
                tool_response=response,
            ),
        )

    entries = [json.loads(line) for line in stage.observed_lines()]
    assert [(entry["path"], entry["op"]) for entry in entries] == [
        (str(stage.root / "landed.txt"), OP_WRITE),
        (str(stage.root / "bounced.txt"), OP_TRIED_TO_PATCH),
    ]


def test_패치가_열로_와도_같은_답이다(stage: HookStage) -> None:
    """``["apply_patch", "<패치>"]`` 꼴 — 셸 문법이 아니라 칸 하나를 읽는 것이다."""
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(
            tool_name="apply_patch",
            tool_input={
                "command": [
                    "apply_patch",
                    "*** Begin Patch\n"
                    "*** Update File: greeting.txt\n"
                    "@@\n-a\n+b\n"
                    "*** End Patch\n",
                ]
            },
        ),
    )

    paths = [json.loads(line)["path"] for line in stage.observed_lines()]
    assert paths == [str(stage.root / "greeting.txt")]


def test_헤더를_못_읽은_패치는_일지에_남는다(stage: HookStage) -> None:
    """조용히 넘기면 형식이 바뀌는 날 «왜 목록이 비지»에 아무도 답 못 한다."""
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(
            tool_name="apply_patch",
            tool_input={"command": "*** Begin Patch\n*** End Patch\n"},
        ),
    )

    assert stage.observed_lines() == []
    noted = stage.journal_text()
    assert "apply_patch" in noted
    assert "*** Update File:" in noted


def test_패치_칸_자체가_없어도_사실이_남는다(stage: HookStage) -> None:
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(tool_name="apply_patch", tool_input={}),
    )

    assert stage.observed_lines() == []
    assert "'command'" in stage.journal_text()


def test_저장소가_없으면_아무것도_안_하고_나간다(tmp_path: Path) -> None:
    """훅은 «.ln_context/가 없는 프로젝트»에서도 돈다 — 그것이 정상이다."""
    bare = tmp_path / "bare"
    bare.mkdir()

    code = post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        json.dumps(
            {
                "cwd": str(bare),
                "tool_name": "Read",
                "tool_input": {"file_path": "x.py"},
            }
        ),
    )

    assert code == 0
    assert list(bare.iterdir()) == []


def test_빈_저장소를_만들지_않는다(tmp_path: Path) -> None:
    """``.ln_context/`` 만 있고 sqlite가 없으면 **부재**다 — 만들지 않는다.

    만들었다가는 나중에 서버가 그 빈 자리를 진짜 저장소로 연다.
    """
    empty = tmp_path / "empty"
    (empty / ".ln_context").mkdir(parents=True)

    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        json.dumps(
            {
                "cwd": str(empty),
                "tool_name": "Read",
                "tool_input": {"file_path": "x.py"},
            }
        ),
    )

    assert list((empty / ".ln_context").iterdir()) == []


def test_payload가_깨져도_exit_0이고_사실이_남는다(
    stage: HookStage,
) -> None:
    code = post_tool_use.run_hook(
        post_tool_use.HOOK_NAME, post_tool_use.handle, "{이건 JSON이 아니다"
    )

    assert code == 0
    # 저장소를 못 정한 단계라 일지는 stderr로 갔다 — 여기서 보는 것은 «안 죽었다».
    assert stage.observed_lines() == []


def test_등재된_항목은_건드리지_않는다(stage: HookStage) -> None:
    """훅이 DB에 하는 일은 읽기뿐이다 — 관측은 DB 밖 파일로 간다."""
    planted = stage.plant("컨셉 하나", CONCEPT)

    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(tool_name="Write", tool_input={"file_path": "a.py"}),
    )

    assert stage.write.ctx.items().current(planted) is not None
    assert (stage.store_dir / "observed_paths.jsonl").exists()
