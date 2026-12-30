"""``apply_patch`` 응답 판정 — **성공 표식을 찾을 때만 참**.

과녁 셋: **확인된 성공 문면은 참이고 봉투에 싸여 와도 참이다**(실 응답은 실행
봉투 뒤에 표식을 싣는다) · **확인된 실패·무변경 문면은 전부 거짓** · **모르는
문자열·빈 문자열도 거짓**(열거하지 않은 것은 성공이 아니다 — 이 방향이라야
미지수가 «시도»로 안전하게 접힌다).

문면은 이 기계의 ``codex`` 실행 파일과 그 rollout 기록에서 확인한 것들이다.
"""

from __future__ import annotations

import pytest

from lncontextservice.hooks.patch_apply_outcome import (
    SUCCESS_MARKER,
    confirms_success,
)

# 실 응답 꼴 — 표식이 실행 봉투 뒤에 실려 온다.
REAL_SUCCESS = (
    "Exit code: 0\n"
    "Wall time: 0.2 seconds\n"
    "Output:\n"
    "Success. Updated the following files:\n"
    "M documents/wip/note.md\n"
)

# 확인된 실패·무변경 문면. 열거는 시험의 재료일 뿐 판정의 재료가 아니다 —
# 판정은 성공 표식 하나만 알고, 나머지는 «모르는 것»과 같은 대접을 받는다.
CONFIRMED_NOT_SUCCESS = (
    "No files were modified.",
    "apply_patch verification failed: invalid hunk at line 2, "
    "Update file hunk for path 'docs/note.md' is empty",
    "apply_patch verification failed: Failed to find expected lines in "
    "/p/docs/note.md:\n> 없는 줄\n",
    "Failed to parse apply_patch input, unexpected end of patch",
    "The first line of the patch must be '*** Begin Patch'",
    "The last line of the patch must be '*** End Patch'",
    "'*** Rename File: a' is not a valid hunk header. Valid hunk headers: "
    "'*** Add File: {path}', '*** Delete File: {path}', "
    "'*** Update File: {path}'",
    "Failed to write file /p/docs/note.md",
    "Failed to delete file /p/docs/note.md",
)


def test_성공_표식이_있으면_참이다() -> None:
    assert confirms_success(SUCCESS_MARKER) is True
    assert confirms_success(REAL_SUCCESS) is True


def test_표식은_머리가_아니라_안에서_찾는다() -> None:
    """실 응답은 봉투에 싸여 온다 — 앞자리를 맞추면 봉투가 바뀌는 날 다 튕긴다."""
    assert not REAL_SUCCESS.startswith(SUCCESS_MARKER)
    assert confirms_success(REAL_SUCCESS) is True


@pytest.mark.parametrize("response", CONFIRMED_NOT_SUCCESS)
def test_확인된_실패와_무변경은_거짓이다(response: str) -> None:
    assert confirms_success(response) is False


@pytest.mark.parametrize(
    "response",
    (
        "",
        "   ",
        "Patch applied cleanly.",
        "Success.",
        "Updated the following files:",
        "{\"success\": true}",
        "무슨 말인지 모르는 응답",
    ),
)
def test_모르는_꼴은_거짓이다(response: str) -> None:
    """열거하지 않은 것은 성공이 아니다 — «모르면 성공»으로 지으면 거짓이 는다."""
    assert confirms_success(response) is False
