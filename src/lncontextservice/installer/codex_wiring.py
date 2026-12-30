"""codex_wiring — Codex 전역 설정(``~/.codex/config.toml``)의 서버 항목 하나.

새 항목은 Codex CLI가 쓴다. 명시적 --rewire는 사용자 옵션을 보존하기 위해
문자열 칸만 고치고 전체 파싱 결과를 검증한다. 기본 설치의 판정은 우리가 읽고
(``tomllib`` 이 푼다) 기입은 ``codex mcp add`` 에 맡긴다 — 설정 파일의 형태(표
이름·따옴표·구획·이웃 표와의 순서)는 Codex의 것이라, 우리가 손으로 지으면 그쪽
판이 바뀌는 날 우리 배선만 조용히 어긋난다.

★**CLI가 없으면 건너뛰되 말한다**: Codex를 안 쓰는 기계에서 이것이 실패면 설치기
전체가 못 돈다. 없음은 실패가 아니라 상태다 — 그러나 침묵도 아니다.

★**tomllib는 표준 라이브러리다**(3.11+) — 외부 의존 0이 이 저장소의 규율이고,
읽기만 하는 이 자리는 그 규율을 그대로 지킨다(쓰기가 CLI로 나간 덕에 toml
직렬화 의존이 아예 필요 없다).
"""

from __future__ import annotations

import os
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

from lninstallbase.host_places import CODEX_CONFIG_NAME, CODEX_HOME_ENVIRONMENT, CODEX_HOME_NAME
from lninstallbase.child_process import run_child
from lninstallbase.config_verdict import (
    STATE_SAME,
    STATE_STALE,
    ConfigVerdict,
    compare_entry,
)
from lninstallbase.config_reading import decode_config_bytes, parse_toml_config, read_config_text
from lninstallbase.install_outcome import InstallOutcome
from lncontextservice.installer.server_rewiring import relocate_toml, relocated_entry
from lncontextservice.installer.wiring_intent import WiringIntent
from lninstallbase.launcher_intent import command_text
from lninstallbase.host_places import SERVER_KEY
from lncontextservice.plugin_skill import MANUAL_TRANSPORT_ENV

CODEX_EXECUTABLE = "codex"
CODEX_SERVERS_KEY = "mcp_servers"

# 보고가 이 자리를 부르는 이름 — 설치기의 표준출력이라 문면 카탈로그가 아니라
# 여기에 산다.
WHERE = "Codex global config"


# 명령 하나를 실제로 치는 자리 — 시험은 이 자리에 가짜를 끼운다.
CommandRunner = Callable[[Sequence[str], Path], Tuple[int, str]]


# `codex mcp add` 한 번의 시한 — 설정 파일 한 표를 쓰는 명령이라 이보다 오래 걸리면 무엇을 기다리는 것이다.
CODEX_CLI_TIMEOUT_SECONDS = 60.0


def default_codex_config(home: Path) -> Path:
    """Codex 전역 설정의 관례 자리."""
    return home / CODEX_HOME_NAME / CODEX_CONFIG_NAME


def place_to_delete(path: Path) -> str:
    """이 배선이 세우는 그 한 표 — 다시 세우려면 지워야 하는 곳.

    toml의 어휘로 부른다: 그 파일을 여는 사람이 눈으로 찾는 것은 키 경로가
    아니라 표 머리 한 줄이다.
    """
    return f"the [{CODEX_SERVERS_KEY}.{SERVER_KEY}] table in {path}"


def run_command(argv: Sequence[str], codex_home: Path) -> Tuple[int, str]:
    """명령 하나 → (종료 코드, 사람이 읽을 출력). 실 껍질.

    ★**어느 홈에 쓸지를 명시해 넘긴다.** 기입이 하위 프로세스로 나가는 순간
    부르는 쪽의 ``home`` 인자는 그 프로세스에 닿지 않는다 — Codex는 제
    ``CODEX_HOME`` 을 보고, 그 기본값은 사람의 실제 ``~/.codex`` 다. 넘기지
    않으면 격리된 홈으로 부른 호출이 실 설정을 고친다.
    """
    environment = dict(os.environ)
    environment[CODEX_HOME_ENVIRONMENT] = str(codex_home)
    # stdin 을 닫고 시한을 둔다 — Codex 가 묻는 갈래가 있어도 사람의 손을 기다리지 않는다.
    completed = run_child(argv, env=environment, timeout_seconds=CODEX_CLI_TIMEOUT_SECONDS)
    spoken = (completed.stderr or completed.stdout or "").strip()
    return completed.returncode, spoken


def judge_codex(config_text: str, intent: WiringIntent) -> ConfigVerdict:
    """설정 **문면** 하나 → 판정 하나. **순수 함수**(파일을 안 읽는다).

    문면이 깨졌으면 ``tomllib`` 이 :class:`ValueError` 로 올린다 — 여기서 그것을
    «부재»로 접으면 기입이 남의 깨진 파일 위로 걸어 들어간다.
    """
    document = tomllib.loads(config_text)
    servers = document.get(CODEX_SERVERS_KEY, None)
    if servers is None:
        return ConfigVerdict.absent()
    if not isinstance(servers, dict):
        return ConfigVerdict.different(
            (
                f"{CODEX_SERVERS_KEY} is not a table — found "
                f"{type(servers).__name__}",
            )
        )
    found = servers.get(SERVER_KEY, None)
    if found is None:
        return ConfigVerdict.absent()
    return compare_entry(intent.codex_entry(), found)


def install_codex(
    path: Path,
    intent: WiringIntent,
    executable: Optional[str],
    runner: CommandRunner = run_command,
    *, rewire: bool = False,
) -> InstallOutcome:
    """Create through the CLI; explicitly relocate recognised entries in place."""
    if executable is None:
        return InstallOutcome.skipped(
            WHERE,
            f"{CODEX_EXECUTABLE} is not on PATH — this machine either "
            "does not use Codex or has not installed it yet",
        )
    # 파일이 아직 없는 것은 부재와 같다 — ``codex mcp add`` 가 그 자리를 짓는다.
    raw = read_config_text(path) if path.exists() else ""
    servers_for_rewire = parse_toml_config(path, raw).get(CODEX_SERVERS_KEY)
    if (
        rewire
        and isinstance(servers_for_rewire, dict)
        and servers_for_rewire.get(SERVER_KEY) is not None
    ):
        return _rewire(path, intent)
    verdict = judge_codex(raw, intent)
    if verdict.state == STATE_SAME:
        return InstallOutcome.unchanged(
            WHERE,
            f"the {SERVER_KEY} entry already matches what was "
            f"expected — {path}",
        )
    servers = tomllib.loads(raw).get(CODEX_SERVERS_KEY, {})
    found = servers.get(SERVER_KEY) if isinstance(servers, dict) else None
    legacy = intent.codex_entry()
    legacy["env"] = dict(legacy["env"])
    legacy["env"].pop(MANUAL_TRANSPORT_ENV)
    # 정확한 옛 꼴(운반 모드 키 없음)이거나 «낡음»(우리 새 키만 없음)이면 백업 뒤
    # ``codex mcp add`` 로 통째 갈아 쓴다 — 낡음의 정의상 사람의 값은 전부 같다.
    migrating = found == legacy or verdict.state == STATE_STALE
    if not verdict.writable() and not migrating:
        return InstallOutcome.differing(WHERE, verdict, place_to_delete(path))
    if migrating:
        backup = path.with_name(f"{path.name}.bak-manual-{time.time_ns()}")
        with backup.open("xb") as sink:
            sink.write(path.read_bytes())
    argv = intent.codex_add_argv(executable)
    # 기입이 설 자리는 이 설정 파일의 부모, 곧 그 호출이 겨눈 CODEX_HOME 이다.
    code, spoken = runner(argv, path.parent)
    if code != 0:
        return InstallOutcome.failure(
            WHERE,
            f"{CODEX_EXECUTABLE} mcp add exited with {code} — inspect the config before retrying",
            (command_text(argv),) + ((spoken,) if spoken else ())
            + ((f"backup {backup}",) if migrating else ()),
            cause=f"{command_text(argv)} exited {code}" + (f": {spoken.splitlines()[0]}" if spoken else ""),
            action=f"read {path} and the codex output above, fix what codex refused, then run the global "
                   "installer again",
        )
    return InstallOutcome.wrote(
        WHERE,
        f"wrote the {SERVER_KEY} entry — {path}",
        (command_text(argv),) + ((f"backup {backup}",) if migrating else ()),
    )


def _rewire(path: Path, intent: WiringIntent) -> InstallOutcome:
    """Relocate only recognised fields; CLI replacement would discard options."""
    before = path.read_bytes()
    # 이 다시 읽기도 첫 읽기와 같은 설정 읽기다 — 첫 읽기 뒤 풀리지 않게 바뀐 파일은 «the config could not be read».
    raw = decode_config_bytes(path, before)
    found = parse_toml_config(path, raw)[CODEX_SERVERS_KEY][SERVER_KEY]
    entry = relocated_entry(found, intent)
    if entry is None:
        return InstallOutcome.failure(
            WHERE, "--rewire requires direct Python -m lncontextservice.surface.mcp_server "
            "wiring with one absolute PYTHONPATH; nothing changed",
            cause=f"the {SERVER_KEY} entry of {path} is not that wiring",
            action="run the global installer without --rewire and read its line for this entry; --rewire "
                   "only relocates an entry it recognises",
        )
    if entry == found:
        return InstallOutcome.unchanged(
            WHERE, f"execution paths already match; user options preserved - {path}",
        )
    try:
        candidate = relocate_toml(raw, entry)
    except ValueError:
        return InstallOutcome.failure(
            WHERE, "unsupported MCP table layout; nothing changed",
            cause=f"the {SERVER_KEY} table of {path} is laid out in a way --rewire does not edit",
            action=f"move the {SERVER_KEY} entry of {path} into its own [mcp_servers.{SERVER_KEY}] table by "
                   "hand, then run the global installer with --rewire again",
        )
    backup = path.with_name(f"{path.name}.bak-rewire-{time.time_ns()}")
    with backup.open("xb") as sink:
        sink.write(before)
    staging = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ln-context-", delete=False) as sink:
            staging = Path(sink.name)
            sink.write(candidate.encode("utf-8"))
        if path.read_bytes() != before:
            return InstallOutcome.failure(
                WHERE, "config changed during rewire; nothing replaced",
                cause=f"{path} changed between the read and the replace — another program wrote it",
                action="close the program that writes the Codex config (a running codex), then run the global "
                       "installer with --rewire again",
            )
        os.replace(staging, path)
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)
    return InstallOutcome.wrote(
        WHERE, f"relocated execution paths; user options preserved - {path}",
        (f"backup {backup}",),
    )
