"""store_redirect — ``.ln_context`` 자리에 놓인 **file 하나**가 가리키는 저장소를 읽고 쓴다.

★git 의 ``.git`` file 을 본뜬다: 연결된 worktree 의 ``.git`` 이 디렉터리 대신 ``gitdir: <path>`` 한 줄을
적은 file 이듯, ``.ln_context`` 자리의 file 은 ``store: <path>`` 한 줄로 다른 저장소의 자리를 적는다. 서로
다른 자리가 한 저장소를 함께 쓰는 권장 표현이 이것이다. 경로는 절대도 상대도 받고, 상대 경로는
그 file 이 놓인 디렉터리를 기준으로 푼다 — git 과 같다.

★형식이 JSON 이 아닌 까닭: 사람이 손으로 적는 file 이라는 가정이다. Windows 절대 경로의
역슬래시를 JSON 에 적으면 escape 를 틀리기 쉽다.

★이 모듈은 잎이다 — 읽기(:func:`read_redirect`)와 쓰기의 본문(:func:`redirect_document_text`)이 한 자리에
서서 형식이 두 벌이 되지 않는다. 대상이 **저장소인가**는 묻지 않는다: 그것은 자격 판정
(:mod:`~lncontext.store.store_qualification`)의 일이고, 그 판정이 이 잎을 부르는 유일한 seam 이다.
표준 라이브러리와 :mod:`lnportableio` 만 import 하므로 훅 경로의 numpy 없는 경계 안에 선다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Optional

from lnportableio.text_file import read_text

# 저장소 디렉터리의 관례 이름 — 발견(:mod:`~lncontext.store.store_discovery`)이 이 값을 다시 내보낸다.
# redirect 의 대상도 이 이름이어야 «저장소 디렉터리의 부모가 그 프로젝트»라는 가정이 깨지지 않는다.
STORE_DIRECTORY_NAME = ".ln_context"

# redirect file 의 한 줄 — ``store: <path>``.
REDIRECT_PREFIX = "store: "


@dataclass(frozen=True)
class RedirectReading:
    """redirect file 하나를 읽은 값 — 대상 자리이거나, 읽지 못한 사유다."""

    file: Path
    target: Optional[Path] = None
    fault: str = ""

    def resolved(self) -> bool:
        """대상 자리를 얻었는가 — 거짓이면 :attr:`fault` 가 사유다."""
        return self.target is not None


def read_redirect(file: Path) -> RedirectReading:
    """*file* 의 한 줄을 읽어 대상 자리를 푼다 — 대상이 있는지·저장소인지는 묻지 않는다.

    끝의 줄바꿈 하나는 받는다(CRLF·LF 모두). 줄이 둘 이상이거나, ``store: `` 로 시작하지 않거나, 경로가
    비었거나, 대상의 마지막 이름이 :data:`STORE_DIRECTORY_NAME` 이 아니면 사유를 단 값으로 답한다.
    """
    try:
        text = read_text(file)
    except (OSError, UnicodeDecodeError) as unread:
        return RedirectReading(file, fault=f"the redirect file could not be read — {unread}")
    body = text[:-1] if text.endswith("\n") else text
    if "\n" in body:
        return RedirectReading(file, fault=f"the redirect file holds more than one line; it takes one '{REDIRECT_PREFIX}<path>'")
    if not body.startswith(REDIRECT_PREFIX):
        return RedirectReading(file, fault=f"not a redirect file — it takes one line '{REDIRECT_PREFIX}<path>'")
    written = body[len(REDIRECT_PREFIX):].strip()
    if not written:
        return RedirectReading(file, fault="the redirect file names no path")
    target = Path(written)
    if not target.is_absolute():
        # 상대 경로는 그 file 이 놓인 디렉터리 기준이다.
        target = file.parent / target
    if target.name != STORE_DIRECTORY_NAME:
        return RedirectReading(
            file, fault=f"the redirect target {target} is not a {STORE_DIRECTORY_NAME} directory"
        )
    return RedirectReading(file, target=target)


def redirect_path_text(file_directory: Path, target: Path) -> str:
    """*file_directory* 에 놓일 redirect 가 *target* 을 적는 글 — 상대 경로를 먼저 쓴다.

    상대 경로는 POSIX 구분자로 적는다: Mac 과 Windows 가 한 체크아웃을 함께 쓰고, Windows 도 ``/`` 를
    읽는다. Windows 에서 드라이브가 달라 상대 경로가 서지 않으면 절대 경로로 적는다.
    """
    try:
        relative = os.path.relpath(target, file_directory)
    except ValueError:
        return str(target)
    return PurePath(relative).as_posix()


def redirect_document_text(path_text: str) -> str:
    """redirect file 의 정확한 본문 — 쓰는 쪽과 :func:`read_redirect` 가 받는 것이 같은 꼴이다."""
    return f"{REDIRECT_PREFIX}{path_text}\n"


__all__ = [
    "REDIRECT_PREFIX",
    "RedirectReading",
    "STORE_DIRECTORY_NAME",
    "read_redirect",
    "redirect_document_text",
    "redirect_path_text",
]
