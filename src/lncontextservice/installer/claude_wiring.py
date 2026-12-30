"""claude_wiring — CC 전역 설정(``~/.claude.json``)의 서버 항목 하나.

판정은 순수 함수(:func:`judge_claude`)이고 파일을 만지는 것은 얇은 껍질
(:func:`install_claude`) 하나다.

★**쓰기 전에 백업한다**: 이 파일에는 설치기가 모르는 것이 대부분 들어 있다(세션
이력·프로젝트 설정·온보딩 상태). 우리는 항목 하나만 얹지만, 그 얹기가 통째
재작성이라 우리 쪽 병이 남의 것을 함께 지울 수 있다. 시각이 박힌 사본을 먼저
떠 두면 되돌리기가 «파일 하나 옮기기»가 된다.

★**옆에 쓰고 갈아 끼운다**: 곧바로 덮어쓰면 그 순간의 실패가 반쪽 파일을 남긴다 —
CC가 다음에 그 파일을 못 읽으면 설정 전량이 사라진 것처럼 보인다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Mapping

from lninstallbase.config_verdict import (
    STATE_SAME,
    STATE_STALE,
    ConfigVerdict,
    compare_entry,
    upgraded,
)
from lninstallbase.config_reading import parse_json_config, read_config_text
from lninstallbase.install_outcome import InstallOutcome
from lncontextservice.installer.server_rewiring import relocated_entry
from lncontextservice.installer.wiring_intent import WiringIntent
from lninstallbase.host_places import SERVER_KEY
from lnportableio.preserved_text import encode_in_line_ending, line_ending_of_file
from lnportableio.replacing_file import DURABILITY_NONE, MODE_FROM_UMASK, replace_bytes

CLAUDE_CONFIG_NAME = ".claude.json"
SERVERS_KEY = "mcpServers"

# 백업 이름의 접두 — 우리가 뜬 사본임이 이름으로 보여야 한다.
BACKUP_INFIX = ".ln-context-backup-"

# 보고가 이 자리를 부르는 이름 — 설치기의 표준출력이라 문면 카탈로그가 아니라
# 여기에 산다.
WHERE = "Claude Code global config"


def default_claude_config(home: Path) -> Path:
    """CC 전역 설정의 관례 자리 — 이름은 협상하지 않는다."""
    return home / CLAUDE_CONFIG_NAME


def place_to_delete(path: Path) -> str:
    """이 배선이 세우는 그 한 자리 — 다시 세우려면 지워야 하는 곳.

    «상이» 보고가 이 문면을 나른다. 자리를 아는 것은 배선이므로 보고 쪽이
    한 문장으로 짐작하지 않고 여기서 말한다.
    """
    return f'the "{SERVER_KEY}" entry under "{SERVERS_KEY}" in {path}'


def judge_claude(
    document: Mapping[str, Any], intent: WiringIntent
) -> ConfigVerdict:
    """설정 내용 하나 → 판정 하나. **순수 함수**(파일을 안 읽는다).

    ``mcpServers`` 가 객체가 아니면 «상이»다 — 우리가 아는 꼴이 아닌 파일에
    항목을 얹으면 그 파일의 뜻을 우리가 지어내는 셈이 된다.
    """
    servers = document.get(SERVERS_KEY, None)
    if servers is None:
        return ConfigVerdict.absent()
    if not isinstance(servers, Mapping):
        return ConfigVerdict.different(
            (
                f"{SERVERS_KEY} is not an object — found "
                f"{type(servers).__name__}",
            )
        )
    found = servers.get(SERVER_KEY, None)
    if found is None:
        return ConfigVerdict.absent()
    return compare_entry(intent.claude_entry(), found)


def install_claude(
    path: Path, intent: WiringIntent, stamp: str, *, rewire: bool = False,
) -> InstallOutcome:
    """설정 파일 하나에 항목을 세운다 — 부재일 때만 쓴다.

    파일 자체가 없으면 **짓지 않는다**: 그 자리는 CC가 제 온보딩으로 짓는
    파일이고, 우리가 먼저 지으면 그쪽이 기대하는 칸이 통째로 빈 파일이 선다.
    건너뛰되 그 사실을 말한다.
    """
    if not path.exists():
        return InstallOutcome.skipped(
            WHERE,
            (
                f"{path} does not exist — Claude Code has not written its "
                "config on this machine yet. Start Claude Code once, then "
                "run this command again."
            ),
        )
    raw = read_config_text(path)
    document = parse_json_config(path, raw)
    if not isinstance(document, Mapping):
        return InstallOutcome.failure(
            WHERE,
            f"the top level of {path} is not an object — nothing was "
            "touched",
            cause=f"a JSON object was expected at the top level of {path}; found {type(document).__name__}",
            action=f"make the top level of {path} an object by hand (keep its content), then run the global "
                   "installer again",
        )
    servers = document.get(SERVERS_KEY)
    found = servers.get(SERVER_KEY) if isinstance(servers, Mapping) else None
    if rewire and found is not None:
        entry = relocated_entry(found, intent, claude=True)
        if entry is None:
            return InstallOutcome.failure(
                WHERE, "--rewire requires recognised direct Python MCP wiring; nothing changed",
                cause=f"the {SERVER_KEY} entry of {path} is not a direct Python MCP wiring this installer "
                      "recognises",
                action="run the global installer without --rewire and read its line for this entry; --rewire "
                       "only relocates an entry it recognises",
            )
        if entry == found:
            return InstallOutcome.unchanged(
                WHERE, f"execution paths already match; user options preserved - {path}",
            )
        backup = _backed_up(path, raw, stamp)
        _written(path, dict(document), entry, raw.endswith("\n"))
        return InstallOutcome.wrote(
            WHERE, f"relocated execution paths; user options preserved - {path}",
            (f"backup {backup}",),
        )
    verdict = judge_claude(document, intent)
    if verdict.state == STATE_SAME:
        return InstallOutcome.unchanged(
            WHERE,
            f"the {SERVER_KEY} entry already matches what was "
            f"expected — {path}",
        )
    if not verdict.writable():
        return InstallOutcome.differing(WHERE, verdict, place_to_delete(path))
    backup = _backed_up(path, raw, stamp)
    if verdict.state == STATE_STALE:
        # 우리 것의 옛 꼴 — 새 키만 채운다. 사람이 적은 값은 그대로다.
        entry = upgraded(intent.claude_entry(), document[SERVERS_KEY][SERVER_KEY])
        _written(path, dict(document), entry, raw.endswith("\n"))
        return InstallOutcome.wrote(
            WHERE,
            f"upgraded the {SERVER_KEY} entry in place — {path}",
            verdict.differences + (f"backup {backup}",),
        )
    _written(path, dict(document), intent.claude_entry(), raw.endswith("\n"))
    return InstallOutcome.wrote(
        WHERE,
        f"wrote the {SERVER_KEY} entry — {path}",
        (f"backup {backup}",),
    )


# ------------------------------------------------------------------ 잔손


def _backed_up(path: Path, raw: str, stamp: str) -> str:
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
    path: Path,
    document: Dict[str, Any],
    entry: Mapping[str, Any],
    trailing_newline: bool,
) -> None:
    """항목 하나를 얹어 통째로 다시 적는다 — 옆에 쓰고 갈아 끼운다.

    ★들여쓰기 둘·비ASCII 그대로: CC가 적어 둔 꼴과 같게 써야 diff가 «실제로
    바뀐 것»만 말한다. 끝의 줄바꿈도 원본을 따른다.
    """
    servers = document.get(SERVERS_KEY)
    updated: Dict[str, Any] = (
        dict(servers) if isinstance(servers, Mapping) else {}
    )
    updated[SERVER_KEY] = dict(entry)
    document[SERVERS_KEY] = updated
    body = json.dumps(document, ensure_ascii=False, indent=2)
    replace_bytes(path, encode_in_line_ending(body + ("\n" if trailing_newline else ""), line_ending_of_file(path)),
                  durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)
