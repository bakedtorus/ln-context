"""claude_settings_env — CC 전역 설정(``~/.claude/settings.json``)의 ``env`` 한 칸.

Claude Code 는 MCP 서버의 ``instructions`` 와 도구 설명을 ``CLAUDE_CODE_MAX_MCP_
DESCRIPTION_LENGTH`` 의 값에서 자르고, 그 값이 없으면 2048자에서 자른다. 우리
설명서와 도구 설명은 그보다 길어서, 전역 층이 이 한 칸을 세워야 세션이 그 문면을
통째로 받는다. 요구값과 정수 해석은 :mod:`~lncontextservice.mcp_description_cap` 한
자리에서 읽는다.

판정은 순수 함수(:func:`judge_claude_settings_env`)이고 파일을 만지는 것은 얇은
껍질(:func:`install_claude_settings_env`) 하나다 — :mod:`~lncontextservice.installer.
claude_wiring` 과 같은 결이다.

★**``~/.claude`` 가 없으면 짓지 않는다**: 그 디렉터리는 Claude Code 가 처음 돌 때
짓는 자리라, 없으면 이 기계에서 Claude Code 가 아직 안 돈 것이다. 건너뛰되 말한다.
디렉터리는 있고 ``settings.json`` 만 없으면 우리 칸 하나만 든 파일을 짓는다 — 그
파일은 Claude Code 가 처음부터 짓는 파일이 아니라 사람이 손으로 여는 파일이다.

★**쓰기 전에 백업한다 · 옆에 쓰고 갈아 끼운다**: 이 파일에는 권한·훅·모델 같은
사람의 설정이 들어 있다. 우리는 칸 하나만 얹지만 그 얹기가 통째 재작성이라, 시각이
박힌 사본을 먼저 떠 두고 반쪽 파일이 남지 않게 옆에 쓴 뒤 갈아 끼운다. 백업 이름의
접두와 임시 자리의 접미는 :mod:`~lncontextservice.installer.claude_wiring` 의 것을 그대로
쓴다 — 우리가 뜬 사본임이 이름으로 한 가지 꼴로 보여야 한다.

★**사람의 값은 덮지 않는다**: 이미 있는 값이 요구값보다 작거나 정수 문자열이
아니면 «상이»로 보고하고 그대로 둔다. 그 값을 왜 그렇게 두었는지는 설치기가 모른다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from lncontextservice.installer.claude_wiring import BACKUP_INFIX
from lninstallbase.config_reading import read_config_text
from lninstallbase.config_verdict import ConfigVerdict
from lninstallbase.install_outcome import InstallOutcome
from lncontextservice.mcp_description_cap import (
    CAP_REQUIRED,
    CAP_VARIABLE,
    effective_description_cap,
)
from lnportableio.preserved_text import encode_in_line_ending, line_ending_of_file
from lnportableio.replacing_file import DURABILITY_NONE, MODE_FROM_UMASK, replace_bytes

ENV_KEY = "env"

# 설정 파일에 적는 값 — Claude Code 의 ``env`` 표는 문자열 값을 받는다.
REQUIRED_VALUE_TEXT = str(CAP_REQUIRED)

# 보고가 이 자리를 부르는 이름 — 설치기의 표준출력이라 찍는 자리에 산다.
WHERE = "Claude Code global settings"

# 판정의 갈래 여섯 — 보고 문면과 시험이 이 토큰으로 갈래를 고른다.
STATE_CLAUDE_CODE_NOT_YET_RUN = "claude_code_not_yet_run"
STATE_SETTINGS_FILE_ABSENT = "settings_file_absent"
STATE_SETTINGS_FILE_UNREADABLE = "settings_file_unreadable"
STATE_VARIABLE_ABSENT = "variable_absent"
STATE_VARIABLE_SUFFICIENT = "variable_sufficient"
STATE_VARIABLE_DIFFERS = "variable_differs"


@dataclass(frozen=True)
class ClaudeSettingsEnvVerdict:
    """설정 파일 하나의 판정 — 갈래 · (읽혔으면) 문서 · 사유 줄.

    ``document`` 는 파일이 객체로 읽혔을 때만 선다 — 껍질이 그 문서에 칸 하나를
    얹어 다시 적는다. ``reasons`` 는 «못 읽음»과 «상이»의 무엇이·왜다.
    """

    state: str
    document: Optional[Mapping[str, Any]] = None
    reasons: Tuple[str, ...] = ()

    def writes_variable(self) -> bool:
        """껍질이 쓰는 갈래인가 — 파일이 없거나 칸이 없을 때뿐이다."""
        return self.state in (
            STATE_SETTINGS_FILE_ABSENT,
            STATE_VARIABLE_ABSENT,
        )


def place_to_delete(path: Path) -> str:
    """«상이» 보고가 나르는 자리 — 다시 세우려면 지워야 하는 그 한 칸."""
    return f'the "{CAP_VARIABLE}" entry under "{ENV_KEY}" in {path}'


def judge_claude_settings_env(
    settings_text: Optional[str], claude_directory_exists: bool
) -> ClaudeSettingsEnvVerdict:
    """설정 파일의 내용 하나 → 판정 하나. **순수 함수**(파일을 안 읽는다).

    ``settings_text`` 는 파일 원문이고 파일이 없으면 ``None`` 이다.
    ``claude_directory_exists`` 는 ``~/.claude`` 가 서 있는가다 — 껍질이 재어 넘긴다.
    """
    if not claude_directory_exists:
        return ClaudeSettingsEnvVerdict(state=STATE_CLAUDE_CODE_NOT_YET_RUN)
    if settings_text is None:
        return ClaudeSettingsEnvVerdict(state=STATE_SETTINGS_FILE_ABSENT)
    try:
        document = json.loads(settings_text)
    except ValueError as unparsable:
        return ClaudeSettingsEnvVerdict(
            state=STATE_SETTINGS_FILE_UNREADABLE,
            reasons=(f"the file is not valid JSON — {unparsable}",),
        )
    if not isinstance(document, Mapping):
        return ClaudeSettingsEnvVerdict(
            state=STATE_SETTINGS_FILE_UNREADABLE,
            reasons=(
                "the top level is not an object — found "
                f"{type(document).__name__}",
            ),
        )
    environment = document.get(ENV_KEY)
    if environment is None:
        return ClaudeSettingsEnvVerdict(
            state=STATE_VARIABLE_ABSENT, document=document
        )
    if not isinstance(environment, Mapping):
        return ClaudeSettingsEnvVerdict(
            state=STATE_SETTINGS_FILE_UNREADABLE,
            document=document,
            reasons=(
                f'"{ENV_KEY}" is not an object — found '
                f"{type(environment).__name__}",
            ),
        )
    if CAP_VARIABLE not in environment:
        return ClaudeSettingsEnvVerdict(
            state=STATE_VARIABLE_ABSENT, document=document
        )
    found = environment[CAP_VARIABLE]
    if isinstance(found, str):
        if effective_description_cap({CAP_VARIABLE: found}).is_sufficient():
            return ClaudeSettingsEnvVerdict(
                state=STATE_VARIABLE_SUFFICIENT, document=document
            )
    return ClaudeSettingsEnvVerdict(
        state=STATE_VARIABLE_DIFFERS,
        document=document,
        reasons=(
            f"{ENV_KEY}.{CAP_VARIABLE}: expected a decimal integer string "
            f'of at least "{REQUIRED_VALUE_TEXT}", found '
            f"{json.dumps(found, ensure_ascii=False)}",
            "with this value Claude Code cuts the ln-context manual and tool "
            f"descriptions short of the {CAP_REQUIRED} characters they need",
        ),
    )


def install_claude_settings_env(path: Path, stamp: str) -> InstallOutcome:
    """설정 파일 하나에 ``env`` 칸을 세운다 — 파일이나 칸이 없을 때만 쓴다."""
    claude_directory = path.parent
    # 파일 원문은 config_reading 이 읽는다 — UTF-8 이 아니면 ConfigUnreadable 이고, 전역 층은 그것을
    # «the config could not be read»로 말한다.
    raw: Optional[str] = read_config_text(path) if path.exists() else None
    verdict = judge_claude_settings_env(raw, claude_directory.is_dir())
    if verdict.state == STATE_CLAUDE_CODE_NOT_YET_RUN:
        return InstallOutcome.skipped(
            WHERE,
            (
                f"{claude_directory} does not exist — Claude Code has not "
                "run on this machine yet. Start Claude Code once, then run "
                "this command again."
            ),
        )
    if verdict.state == STATE_SETTINGS_FILE_UNREADABLE:
        return InstallOutcome.failure(
            WHERE,
            f"{path} could not be read as a settings object — nothing was "
            "touched",
            verdict.reasons,
            cause="; ".join(verdict.reasons) or f"{path} does not hold a JSON object",
            action=f"repair {path} by hand into a JSON object (keep its content), then run the global installer "
                   "again",
        )
    if verdict.state == STATE_VARIABLE_SUFFICIENT:
        return InstallOutcome.unchanged(
            WHERE,
            f"{ENV_KEY}.{CAP_VARIABLE} is already at least "
            f"{REQUIRED_VALUE_TEXT} — {path}",
        )
    if verdict.state == STATE_VARIABLE_DIFFERS:
        return InstallOutcome.differing(
            WHERE,
            ConfigVerdict.different(verdict.reasons),
            place_to_delete(path),
        )
    if verdict.state == STATE_SETTINGS_FILE_ABSENT:
        _written(path, {}, trailing_newline=True)
        return InstallOutcome.wrote(
            WHERE,
            f"created the file with {ENV_KEY}.{CAP_VARIABLE} = "
            f'"{REQUIRED_VALUE_TEXT}" — {path}',
        )
    if (
        verdict.state != STATE_VARIABLE_ABSENT
        or raw is None
        or verdict.document is None
    ):
        # 판정 갈래가 늘었는데 여기가 안 따라온 자리 — 짐작해 쓰지 않고 멈춘다.
        raise RuntimeError(
            f"no install step for the verdict state {verdict.state!r} — "
            f"nothing was written to {path}"
        )
    backup = _backed_up(path, stamp)
    _written(path, verdict.document, trailing_newline=raw.endswith("\n"))
    return InstallOutcome.wrote(
        WHERE,
        f'wrote {ENV_KEY}.{CAP_VARIABLE} = "{REQUIRED_VALUE_TEXT}" — {path}',
        (f"backup {backup}",),
    )


# ------------------------------------------------------------------ 잔손


def _backed_up(path: Path, stamp: str) -> str:
    """시각이 박힌 사본 하나 — 같은 시각이면 덮지 않고 크게 멈춘다."""
    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{stamp}")
    if backup.exists():
        raise FileExistsError(
            f"the backup slot is already taken — {backup}. Overwriting a "
            "copy would remove the only place to roll back to, so this "
            "stops here."
        )
    with backup.open("xb") as sink:
        sink.write(path.read_bytes())
    return str(backup)


def _written(
    path: Path, document: Mapping[str, Any], trailing_newline: bool
) -> None:
    """칸 하나를 얹어 통째로 다시 적는다 — 옆에 쓰고 갈아 끼운다.

    ★다른 칸과 그 차례는 그대로다. 들여쓰기 둘·비ASCII 그대로·끝 줄바꿈은 원본을
    따른다 — diff 가 «실제로 바뀐 것»만 말하게.
    """
    updated: Dict[str, Any] = dict(document)
    existing = updated.get(ENV_KEY)
    environment: Dict[str, Any] = (
        dict(existing) if isinstance(existing, Mapping) else {}
    )
    environment[CAP_VARIABLE] = REQUIRED_VALUE_TEXT
    updated[ENV_KEY] = environment
    body = json.dumps(updated, ensure_ascii=False, indent=2)
    replace_bytes(path, encode_in_line_ending(body + ("\n" if trailing_newline else ""), line_ending_of_file(path)),
                  durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)
