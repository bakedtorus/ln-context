"""전역 층 — 클라이언트 둘의 배선 한 항목.

과녁 여섯: 1) 판정 셋(부재→기입 · 동일→무동작 · 상이→**덮지 않고** 보고)이 CC와
Codex에서 같게 선다 2) 쓰기 전에 시각 박힌 백업이 뜨고 남의 칸은 그대로다
3) Codex의 기입은 toml을 손으로 짓지 않고 ``codex mcp add`` 로 나간다 4) CLI가
없으면 건너뛰되 말한다 5) 자리표 열의 값이 설치기 코드 한 자리에서 나온다
6) 프로젝트 명령 한 줄은 조립하는 함수가 하나뿐이고 부재 서버의 안내가 그것을
그대로 싣는다.
"""

from __future__ import annotations

import io
import json
import sys
import tomllib
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple
import pytest

from lninstallbase.installer_names import INSTALLER_MODULE
from lncontextservice.installer.claude_wiring import (
    BACKUP_INFIX,
    SERVERS_KEY,
    install_claude,
    judge_claude,
)
from lninstaller.cli import main, topic_details, usage_text
from lncontextservice.installer.codex_wiring import (
    CODEX_SERVERS_KEY,
    install_codex,
    judge_codex,
)
from lninstallbase.config_verdict import (
    ABSENT_VALUE,
    STATE_ABSENT,
    STATE_DIFFERENT,
    STATE_SAME,
)
from lninstallbase.install_outcome import (
    STATE_FAILED,
    STATE_SKIPPED,
    STATE_WROTE,
)
from lninstallbase.locations import (SOURCE_PATH_NAME, InstallerLocations)
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.wiring_intent import (SERVER_ARGUMENTS, WiringIntent)
from lncontextservice.search_settings import SEARCH_SETTINGS_FILE_NAME
from lninstallbase.host_places import SERVER_KEY
from lncontext.interface_text import REASON_STORE_ABSENT
from lncontextservice.surface.mcp_server import McpServer
from lncontext.store.store_discovery import discover_store

STAMP = "20260828T120000"


def _intent() -> WiringIntent:
    """기대 한 벌 — 실 프로세스의 자리를 안 읽는 가짜 두 절대경로."""
    return WiringIntent(
        InstallerLocations(
            interpreter="/기계/bin/python3", source_root="/작업/저장소/src"
        ), windows_flag=False
    )


def _claude_document(entry: Any = None) -> Dict[str, Any]:
    """CC 설정 하나 — 설치기가 모르는 칸이 대부분이라는 사실을 무대에 세운다."""
    document: Dict[str, Any] = {"numStartups": 342, "projects": {"가": {}}}
    if entry is not None:
        document[SERVERS_KEY] = {"다른서버": {"type": "stdio"}, SERVER_KEY: entry}
    return document


def _written(path: Path, document: Dict[str, Any]) -> None:
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _codex_text(entry: Dict[str, Any]) -> str:
    """toml 문면 하나 — 판정이 실제 파싱을 지나는지 보려고 문자열로 짓는다."""
    lines = [
        "model = \"gpt-5.6-sol\"",
        "",
        f"[{CODEX_SERVERS_KEY}.{SERVER_KEY}]",
        "command = " + json.dumps(entry["command"], ensure_ascii=False),
        "args = ["
        + ", ".join(f'"{argument}"' for argument in entry["args"])
        + "]",
        "",
        f"[{CODEX_SERVERS_KEY}.{SERVER_KEY}.env]",
    ]
    lines.extend(
        name + " = " + json.dumps(value, ensure_ascii=False) for name, value in sorted(entry["env"].items())
    )
    text = "\n".join(lines) + "\n"
    tomllib.loads(text)
    return text


class _Runner:
    """``codex mcp add`` 대신 서는 자리 — 무엇을 쳤는지 붙든다."""

    def __init__(self, code: int = 0, spoken: str = "") -> None:
        self.calls: List[Tuple[str, ...]] = []
        self.homes: List[Path] = []
        self._code = code
        self._spoken = spoken

    def __call__(
        self, argv: Sequence[str], codex_home: Path
    ) -> Tuple[int, str]:
        self.calls.append(tuple(argv))
        self.homes.append(codex_home)
        return self._code, self._spoken


# ------------------------------------------------------------------ 기대값


def test_the_wired_values_live_in_one_place() -> None:
    """자리표의 값은 설치기 코드 한 자리에서 나온다 — 설정 파일이 아니라."""
    environment = _intent().environment()

    assert environment[SOURCE_PATH_NAME] == "/작업/저장소/src"
    # 저장소를 가리키는 칸이 없다 — 그래야 전역 배선 한 벌이 모든 프로젝트를
    # 먹인다(못박을 수단 자체가 없다).
    assert not any(name.endswith("_DB") for name in environment)
    assert list(environment) == [SOURCE_PATH_NAME]


def test_codex_alone_selects_manual_via_hook() -> None:
    intent = _intent()

    claude, codex = intent.claude_entry(), intent.codex_entry()

    assert claude["type"] == "stdio"
    assert "type" not in codex
    assert claude["args"] == list(SERVER_ARGUMENTS) == codex["args"]
    from lncontextservice.plugin_skill import MANUAL_TRANSPORT_ENV, SESSION_START_TRANSPORT
    assert codex["env"] == {**claude["env"], MANUAL_TRANSPORT_ENV: SESSION_START_TRANSPORT}


# ------------------------------------------------------------------ CC 판정


def test_an_absent_claude_entry_is_written_after_a_backup(
    tmp_path: Path,
) -> None:
    """부재 하나만 쓰는 갈래다 — 그리고 쓰기 전에 사본을 뜬다."""
    path = tmp_path / ".claude.json"
    _written(path, _claude_document())
    before = path.read_text(encoding="utf-8")
    intent = _intent()

    outcome = install_claude(path, intent, STAMP)

    assert outcome.state == STATE_WROTE
    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{STAMP}")
    assert backup.read_text(encoding="utf-8") == before
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document[SERVERS_KEY][SERVER_KEY] == intent.claude_entry()
    # 설치기가 모르는 칸은 그대로다 — 우리는 항목 하나만 얹는다.
    assert document["numStartups"] == 342
    assert document["projects"] == {"가": {}}


def test_an_identical_claude_entry_is_left_alone(tmp_path: Path) -> None:
    """동일이면 무동작 — 파일도 백업도 손대지 않는다."""
    intent = _intent()
    path = tmp_path / ".claude.json"
    _written(path, _claude_document(intent.claude_entry()))
    before = path.read_bytes()

    outcome = install_claude(path, intent, STAMP)

    assert outcome.state == STATE_SAME
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_a_differing_claude_entry_is_reported_never_overwritten(
    tmp_path: Path,
) -> None:
    """★사람이 손으로 조정해 둔 배선을 말없이 되돌리지 않는다."""
    intent = _intent()
    mine = dict(intent.claude_entry())
    mine["command"] = "/다른/python3"
    environment = dict(mine["env"])
    environment.pop(SOURCE_PATH_NAME)
    mine["env"] = environment
    path = tmp_path / ".claude.json"
    _written(path, _claude_document(mine))
    before = path.read_bytes()

    outcome = install_claude(path, intent, STAMP)

    assert outcome.state == STATE_DIFFERENT
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]
    joined = "\n".join(outcome.detail)
    assert (
        'command: expected "/기계/bin/python3", found "/다른/python3"'
        in joined
    )
    assert (
        f'env.{SOURCE_PATH_NAME}: expected "/작업/저장소/src", '
        f"found {ABSENT_VALUE}" in joined
    )
    # ★차이만 찍으면 읽는 쪽은 «그대로 둔다»와 «다시 세운다» 사이에 선 채로 그
    # 둘을 한 번도 못 본다 — 갈림과 **지울 자리**가 마지막 한 줄에 함께 선다.
    # 그 다음 걸음은 «상이»의 조치 줄이다 — 지우지 말라는 것이 먼저이고, 설치기의 값을 원할 때 지울 자리가
    # 뒤에 선다.
    guidance = outcome.action
    assert guidance.startswith("do not delete it") and "leaving it as it stands" in guidance
    assert (
        f'delete the "{SERVER_KEY}" entry under "{SERVERS_KEY}" in {path}'
        in guidance
    )
    assert "run the same command again" in guidance


def test_a_missing_claude_config_is_skipped_but_spoken(tmp_path: Path) -> None:
    """파일이 없으면 짓지 않는다 — 그 자리는 CC의 것이다. 그래도 말한다."""
    outcome = install_claude(tmp_path / ".claude.json", _intent(), STAMP)

    assert outcome.state == STATE_SKIPPED
    assert ".claude.json" in outcome.why


def test_a_non_object_server_table_is_difference_not_a_write() -> None:
    """우리가 아는 꼴이 아닌 파일에 항목을 얹으면 그 뜻을 우리가 지어낸다."""
    verdict = judge_claude({SERVERS_KEY: ["가"]}, _intent())

    assert verdict.state == STATE_DIFFERENT
    assert not verdict.writable()


def test_an_empty_claude_document_is_absence() -> None:
    assert judge_claude({}, _intent()).state == STATE_ABSENT


# --------------------------------------------------------------- Codex 판정


def test_an_absent_codex_entry_goes_out_as_a_cli_call(tmp_path: Path) -> None:
    """toml을 손으로 짓지 않는다 — 형태의 주인은 Codex다."""
    intent = _intent()
    path = tmp_path / "config.toml"
    path.write_text('model = "gpt-5.6-sol"\n', encoding="utf-8")
    runner = _Runner()

    outcome = install_codex(path, intent, "/어딘가/codex", runner)

    assert outcome.state == STATE_WROTE
    assert len(runner.calls) == 1
    argv = runner.calls[0]
    assert argv[:4] == ("/어딘가/codex", "mcp", "add", SERVER_KEY)
    assert argv[-3:] == ("/기계/bin/python3", *SERVER_ARGUMENTS)
    for name, value in intent.environment().items():
        assert f"{name}={value}" in argv
    assert argv.count("--env") == len(intent.codex_environment())
    # 설정 파일은 우리가 안 만졌다 — 쓴 것은 CLI다.
    assert path.read_text(encoding="utf-8") == 'model = "gpt-5.6-sol"\n'


def test_exact_old_codex_registration_is_backed_up_before_migration(tmp_path: Path) -> None:
    from lncontextservice.plugin_skill import MANUAL_TRANSPORT_ENV
    intent = _intent()
    legacy = intent.codex_entry()
    legacy["env"].pop(MANUAL_TRANSPORT_ENV)
    path = tmp_path / "config.toml"
    before = _codex_text(legacy)
    path.write_text(before, encoding="utf-8")
    calls = []

    def migrate(argv: Sequence[str], home: Path) -> Tuple[int, str]:
        backups = list(tmp_path.glob("config.toml.bak-manual-*"))
        assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == before
        assert home == tmp_path
        calls.append(tuple(argv))
        path.write_text(_codex_text(intent.codex_entry()), encoding="utf-8")
        return 0, ""

    assert install_codex(path, intent, "codex", migrate).state == STATE_WROTE
    assert install_codex(path, intent, "codex", migrate).state == STATE_SAME
    assert len(calls) == 1


def test_an_identical_codex_entry_is_left_alone(tmp_path: Path) -> None:
    intent = _intent()
    path = tmp_path / "config.toml"
    path.write_text(_codex_text(intent.codex_entry()), encoding="utf-8")
    runner = _Runner()

    outcome = install_codex(path, intent, "/어딘가/codex", runner)

    assert outcome.state == STATE_SAME
    assert runner.calls == []


def test_a_differing_codex_entry_is_reported_never_overwritten(
    tmp_path: Path,
) -> None:
    intent = _intent()
    mine = dict(intent.codex_entry())
    mine["command"] = "/다른/python3"
    path = tmp_path / "config.toml"
    before = _codex_text(mine)
    path.write_text(before, encoding="utf-8")
    runner = _Runner()

    outcome = install_codex(path, intent, "/어딘가/codex", runner)

    assert outcome.state == STATE_DIFFERENT
    assert runner.calls == []
    assert path.read_text(encoding="utf-8") == before
    assert "command: expected" in "\n".join(outcome.detail)
    # 지울 자리는 toml의 어휘로 불린다 — 그 파일을 여는 사람이 찾는 것이 표다.
    # 그 다음 걸음은 «상이»의 조치 줄이다 — 지우지 말라는 것이 먼저이고, 설치기의 값을 원할 때 지울 자리가
    # 뒤에 선다.
    guidance = outcome.action
    assert guidance.startswith("do not delete it") and "leaving it as it stands" in guidance
    assert (
        f"delete the [{CODEX_SERVERS_KEY}.{SERVER_KEY}] table in {path}"
        in guidance
    )
    assert "run the same command again" in guidance


def test_a_missing_codex_executable_is_skipped_but_spoken(
    tmp_path: Path,
) -> None:
    """Codex를 안 쓰는 기계에서 이것이 실패면 설치기 전체가 못 돈다."""
    outcome = install_codex(
        tmp_path / "config.toml", _intent(), None, _Runner()
    )

    assert outcome.state == STATE_SKIPPED
    assert "codex" in outcome.why


def test_a_failing_codex_command_is_loud(tmp_path: Path) -> None:
    outcome = install_codex(
        tmp_path / "config.toml",
        _intent(),
        "/어딘가/codex",
        _Runner(code=2, spoken="알 수 없는 인자"),
    )

    assert outcome.state == STATE_FAILED
    assert outcome.failed is True
    assert "알 수 없는 인자" in "\n".join(outcome.detail)


def test_codex_judgement_reads_the_real_toml_shape() -> None:
    """이웃 표가 아무리 많아도 우리 항목 하나만 본다."""
    intent = _intent()
    text = (
        "[mcp_servers.node_repl]\ncommand = \"/다른/것\"\n\n"
        + _codex_text(intent.codex_entry())
    )

    assert judge_codex(text, intent).state == STATE_SAME
    assert judge_codex("", intent).state == STATE_ABSENT


# --------------------------------------------------- 한 줄의 한 자리와 안내


def test_the_project_line_has_exactly_one_assembler(monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    """한 줄을 짓는 함수는 하나다 — 두 자리면 그중 하나가 반드시 낡는다."""
    locations = InstallerLocations(
        interpreter="/기계/bin/python3", source_root="/작업/저장소/src"
    )

    line = locations.project_command()

    assert line == (
        f"{SOURCE_PATH_NAME}='/작업/저장소/src' '/기계/bin/python3' "
        f"-m {INSTALLER_MODULE} {PROJECT_VERB}"
    )
    assert locations.global_command() + f" {PROJECT_VERB}" == line


def test_the_absent_server_hands_over_the_project_line(tmp_path: Path) -> None:
    """★저장소가 없는 서버의 안내가 «그럼 어떻게 만드나»를 그 자리에서 답한다."""
    empty = tmp_path / "빈자리"
    empty.mkdir()
    server = McpServer((), absence=discover_store(empty).statement())

    answered = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "recall", "arguments": {}},
        }
    )

    assert answered is not None
    payload = json.loads(answered["result"]["content"][0]["text"])
    fault = payload["rejection"]["faults"][0]
    assert fault["reason_tag"] == REASON_STORE_ABSENT
    assert fault["remedy_command"] == (
        InstallerLocations.from_runtime().project_command()
    )


def test_the_runtime_locations_point_at_this_source_tree() -> None:
    """제 위치에서 소스 뿌리를, sys.executable에서 인터프리터를 읽는다."""
    locations = InstallerLocations.from_runtime()

    assert Path(locations.source_root).name == "src"
    assert (
        Path(locations.source_root) / "lninstaller" / "cli.py"
    ).is_file()
    assert Path(locations.interpreter).is_absolute()
    # ★해소하지 않는다 — 링크를 따라가면 사람이 적어 둔 배선과 글자가 갈린다.
    assert locations.interpreter == sys.executable


# ------------------------------------------------------------------ 엔트리


def test_help_explains_both_layers() -> None:
    text = usage_text()

    assert "once per machine" in text
    assert "once per project" in text
    assert PROJECT_VERB in text
    # 검색 주소의 자리는 embedding 주제의 세부가 싣는다(자리는 search_settings.json).
    embedding = topic_details("embedding")
    assert SEARCH_SETTINGS_FILE_NAME in embedding and "LN_CONTEXT_EMBED_HOST" not in embedding


def test_an_unknown_verb_is_usage_error() -> None:
    sink = io.StringIO()

    code = main(["설치해줘"], sink)

    assert code == 2
    assert "unknown usage" in sink.getvalue()
    # 사용법 오류도 두 층을 다 설명한다 — 되묻는 왕복을 안 만든다.
    assert PROJECT_VERB in sink.getvalue()


def test_hook_conflict_prevents_switching_mcp_manual_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lncontextservice.installer import global_steps as service_steps
    config = tmp_path / ".codex" / "config.toml"
    config.parent.mkdir()
    config.write_text("[[hooks.SessionStart]]\nmatcher = 'startup'\n", encoding="utf-8")
    before = config.read_bytes()
    monkeypatch.setattr(service_steps, "find_executable", lambda _explicit: "codex")

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("must not change MCP when hooks conflict")

    monkeypatch.setattr(service_steps, "install_codex", forbidden)
    sink = io.StringIO()
    assert main([], sink=sink, home=tmp_path, scripts=tmp_path / "scripts") == 1
    assert "manual transport unchanged" in sink.getvalue()
    assert config.read_bytes() == before


# ------------------------------------------------ «낡음» — 우리 새 키만 없는 항목


def test_claude_entry_missing_only_our_new_key_is_upgraded_in_place(
    tmp_path: Path,
) -> None:
    """우리가 새로 더한 키가 없을 뿐인 항목은 «지우고 다시 돌려라» 없이 채워진다."""
    from lncontextservice.installer.claude_wiring import install_claude, judge_claude
    from lninstallbase.config_verdict import STATE_STALE
    from lninstallbase.install_outcome import STATE_WROTE
    from lninstallbase.locations import InstallerLocations
    from lncontextservice.installer.wiring_intent import WiringIntent

    intent = WiringIntent(
        InstallerLocations(interpreter="/기계/bin/python3", source_root="/작업/src"),
        windows_flag=True,  # Windows 꼴은 env 에 PYTHONPYCACHEPREFIX 를 더한다
    )
    entry = intent.claude_entry()
    tuned = dict(entry, env={k: v for k, v in entry["env"].items() if k != "PYTHONPYCACHEPREFIX"})
    tuned["env"]["PYTHONPATH"] = "/사람이/고친/src"
    intent_tuned = intent  # 사람이 고친 값은 그대로여야 한다
    path = tmp_path / ".claude.json"
    path.write_text(json.dumps({"mcpServers": {"ln-context": tuned}, "other": 1}), encoding="utf-8")

    verdict = judge_claude(json.loads(path.read_text(encoding="utf-8")), intent_tuned)
    assert verdict.state != STATE_STALE  # 사람이 고친 값이 갈리므로 «상이»

    tuned["env"]["PYTHONPATH"] = entry["env"]["PYTHONPATH"]
    path.write_text(json.dumps({"mcpServers": {"ln-context": tuned}, "other": 1}), encoding="utf-8")
    assert judge_claude(json.loads(path.read_text(encoding="utf-8")), intent).state == STATE_STALE

    outcome = install_claude(path, intent, "20260915T000000")
    assert outcome.state == STATE_WROTE and "upgraded" in outcome.why
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["other"] == 1
    assert written["mcpServers"]["ln-context"] == entry
    assert list(tmp_path.glob(".claude.json.ln-context-backup-*"))
    again = install_claude(path, intent, "20260915T000001")
    assert again.state != STATE_WROTE


def test_claude_entry_with_a_tuned_value_stays_different(tmp_path: Path) -> None:
    from lncontextservice.installer.claude_wiring import install_claude
    from lninstallbase.install_outcome import STATE_DIFFERENT
    from lninstallbase.locations import InstallerLocations
    from lncontextservice.installer.wiring_intent import WiringIntent

    intent = WiringIntent(
        InstallerLocations(interpreter="/기계/bin/python3", source_root="/작업/src"),
        windows_flag=True,
    )
    entry = intent.claude_entry()
    tuned = dict(entry, env=dict(entry["env"]))
    del tuned["env"]["PYTHONPYCACHEPREFIX"]
    tuned["env"]["LN_CONTEXT_CARD_TOTAL"] = "2000"
    path = tmp_path / ".claude.json"
    path.write_text(json.dumps({"mcpServers": {"ln-context": tuned}}), encoding="utf-8")
    before = path.read_bytes()
    outcome = install_claude(path, intent, "20260915T000000")
    assert outcome.state == STATE_DIFFERENT
    assert path.read_bytes() == before
