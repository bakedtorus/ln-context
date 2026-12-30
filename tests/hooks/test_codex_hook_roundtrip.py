"""설치된 명령의 stdin→관측 파일→JSON 공급→노출 장부 초기화 왕복."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterator

import pytest
from hook_stage import HookStage
from write_stage import CONCEPT

from lncontextservice.installer.launcher_wiring import install_launcher
from lncontextservice.hooks import codex_session_start, post_tool_use
from lncontextservice.hooks.observed_path import OP_READ_CANDIDATE, OP_WRITE
from lncontextservice.hooks.observed_paths_file import ObservedPathsFile
from lncontextservice.installer.codex_hook_wiring import install_codex_hooks
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer.wiring_intent import WiringIntent
from lncontextservice.hooks.session_supply_notice import SessionSupplyNotice
from lncontextservice.hooks.supply_material import SupplyMaterial
from lncontextservice.hooks.observed_path import ObservedPath
from lncontextservice.surface.surface_settings import RECENT_ACCESS_MAX_CHARS
from lncontextservice.plugin_skill import warm_up_manual


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _post(stage: HookStage, **fields: Any) -> None:
    assert (
        post_tool_use.run_hook(
            post_tool_use.HOOK_NAME,
            post_tool_use.handle,
            stage.payload(
                hook_event_name="PostToolUse",
                session_id="old-session",
                turn_id="turn-1",
                tool_use_id="call-1",
                **fields,
            ),
        )
        == 0
    )


@pytest.mark.parametrize("source", ["startup", "clear", "compact", "resume"])
def test_installed_entry_points_roundtrip(
    stage: HookStage, tmp_path: Path, source: str
) -> None:
    stage.plant("warm-up witness", CONCEPT)
    config = tmp_path / "codex" / "hooks.json"
    intent = WiringIntent(
        InstallerLocations(
            interpreter=sys.executable,
            source_root=str(Path(__file__).resolve().parents[2] / "src"),
        )
    )
    install_codex_hooks(
        config, config.with_name("config.toml"), intent, "test", "codex"
    )
    hooks = json.loads(config.read_text(encoding="utf-8"))["hooks"]
    # The hook commands name the launcher; this test stands its own on PATH instead of the machine's.
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    install_launcher(scripts, intent, "test", path_registrar=lambda directory: None)
    environment = {**os.environ, "PATH": f"{scripts}{os.pathsep}{os.environ.get('PATH', '')}"}

    def invoke(event: str, value: str, **fields: Any) -> str:
        output = []
        for group in hooks[event]:
            if re.search(group["matcher"], value):
                for handler in group["hooks"]:
                    result = subprocess.run(
                        handler["commandWindows"] if os.name == "nt" else handler["command"],
                        shell=os.name != "nt",
                        input=stage.payload(hook_event_name=event, **fields),
                        cwd=stage.root,
                        env=environment,
                        text=True,
                        capture_output=True,
                        timeout=10,
                        encoding="utf-8",
                    )
                    assert result.returncode == 0, result.stderr
                    assert not result.stderr
                    output.append(result.stdout)
        return "".join(output)

    output = invoke(
        "PostToolUse",
        "Bash",
        tool_name="Bash",
        tool_input={"command": "cat 'a b.py'", "shell": "bash"},
        tool_response={"exit_code": 0},
        session_id="old-session",
        tool_use_id="read-1",
    )
    assert output == ""
    observation = json.loads(stage.observed_lines()[0])
    assert observation["op"] == OP_READ_CANDIDATE
    assert observation["path"] == str(stage.root / "a b.py")
    ledger = stage.bound_ledger("codex", "new-session")
    ledger.record(41, 1)
    output = invoke("SessionStart", source, source=source, session_id="new-session")
    if source == "resume":
        assert output == ""
        assert ledger.refreshed() == ()
        assert ledger.size() == 1
    else:
        body = json.loads(output)["hookSpecificOutput"]["additionalContext"]
        assert body.count(warm_up_manual()) == 1
        handler = hooks["SessionStart"][0]["hooks"][0]
        assert len(body.encode("utf-8")) < handler["additionalContextLimit"] * 4
        assert "warm-up witness" in body and "a b.py" in body
        assert "reading unconfirmed" in body and "old-session" in body
        assert len(ledger.refreshed()) == 1
        assert ledger.size() == 0


def test_delayed_completion_is_collected_once_and_failure_stays_candidate(
    stage: HookStage,
) -> None:
    args = {"tool_name": "Bash", "tool_input": {"command": "cat a.py"}}
    _post(stage, **args, tool_response={"exit_code": None, "session_id": 8})
    assert stage.observed_lines() == []
    for _ in range(2):
        _post(stage, **args, tool_response={"exit_code": 1})
    entries = [json.loads(line) for line in stage.observed_lines()]
    assert len(entries) == 1
    assert entries[0]["outcome"] == "failure"
    assert entries[0]["op"] == OP_READ_CANDIDATE
    assert entries[0]["tool_use_id"] == "call-1"
    assert "awaiting completion" in stage.journal_text()


def test_workdir_and_unsupported_command_diagnostics(stage: HookStage) -> None:
    _post(
        stage,
        tool_name="Bash",
        tool_input={"command": "cat a.py", "workdir": "/elsewhere"},
    )
    assert json.loads(stage.observed_lines()[0])["path"] == "/elsewhere/a.py"
    _post(stage, tool_name="Bash", tool_input={"command": "rg --files"})
    assert len(stage.observed_lines()) == 1
    assert "listing mode" in stage.journal_text()
    assert "call-1" in stage.journal_text()


def test_candidate_does_not_erase_last_successful_write(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    _post(stage, tool_name="Write", tool_input={"file_path": "a.py"})
    _post(
        stage,
        tool_name="Bash",
        tool_input={"command": "cat a.py"},
        tool_response={"exit_code": 0},
    )
    sink = ObservedPathsFile.beside(stage.database_path)
    assert sink.compact_if_large(threshold=1) is not None
    recent = sink.recent_accesses(1)
    assert {one.op for one in recent} == {OP_WRITE, OP_READ_CANDIDATE}
    # 옛 단독 진입점의 관측은 귀속이 없어 legacy 다 — 세션의 공급은 그것을 미확인 구획으로 싣는다.
    codex_session_start.run_hook(
        codex_session_start.HOOK_NAME,
        codex_session_start.handle,
        stage.payload(source="clear", session_id="old-session"),
        namespace="codex",
    )
    body = json.loads(capsys.readouterr().out)["hookSpecificOutput"][
        "additionalContext"
    ]
    assert "legacy observations" in body
    assert "write:" in body and OP_READ_CANDIDATE in body


def test_recent_preview_budget_reports_whole_omitted_entries() -> None:
    material = SupplyMaterial.with_recent(
        recent=(
            ObservedPath("/" + "x" * RECENT_ACCESS_MAX_CHARS, OP_READ_CANDIDATE, 2.0),
            ObservedPath("/short.py", OP_WRITE, 1.0),
        )
    )
    block = SessionSupplyNotice(material)._recent_block()
    assert len(block) <= RECENT_ACCESS_MAX_CHARS
    assert "Omitted 1" in block
    assert "/short.py" in block
    assert "xxx" not in block


def test_missing_store_never_creates_observation_files(tmp_path: Path) -> None:
    before = list(tmp_path.iterdir())
    assert (
        post_tool_use.run_hook(
            post_tool_use.HOOK_NAME,
            post_tool_use.handle,
            json.dumps(
                {
                    "cwd": str(tmp_path),
                    "tool_name": "Bash",
                    "tool_input": {"command": "cat a.py"},
                }
            ),
        )
        == 0
    )
    assert list(tmp_path.iterdir()) == before


def test_session_cwd_supplies_the_relative_candidate_base(
    stage: HookStage,
) -> None:
    for command in ("cat a.py", "cat /confirmed/a.py"):
        post_tool_use.run_hook(
            post_tool_use.HOOK_NAME,
            post_tool_use.handle,
            stage.payload(
                tool_name="Bash",
                tool_input={"command": command},
                tool_response={"exit_code": 0},
            ),
        )
    entries = [json.loads(line) for line in stage.observed_lines()]
    assert [one["path"] for one in entries] == [str(stage.root / "a.py"), "/confirmed/a.py"]
    assert {one["op"] for one in entries} == {OP_READ_CANDIDATE}
    assert "path_base=payload.cwd" in stage.journal_text()
    assert "execution directory is unknown" not in stage.journal_text()


def test_host_omitted_metadata_uses_session_base_and_preserves_unknown_outcome(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    # Codex의 command-only 입력·출력 본문만 있는 봉투. _post의 보충을 거치지 않는다.
    for index, command in enumerate(("tail -n 22 relative.log", "tail -n 22 /logs/a.log")):
        post_tool_use.run_hook(
            post_tool_use.HOOK_NAME,
            post_tool_use.handle,
            stage.payload(
                tool_name="Bash",
                tool_input={"command": command},
                tool_response="private output body",
                tool_use_id=f"tail-{index}",
            ),
        )
    entries = [json.loads(line) for line in stage.observed_lines()]
    assert [one["path"] for one in entries] == [str(stage.root / "relative.log"), "/logs/a.log"]
    assert {one["op"] for one in entries} == {OP_READ_CANDIDATE}
    assert {one["outcome"] for one in entries} == {"unknown"}
    journal = stage.journal_text()
    assert "path_base=payload.cwd" in journal
    assert "input_workdir=missing, input_cwd=missing, response_shape=text" in journal
    assert "private output body" not in journal
    assert "relative.log" not in journal
    codex_session_start.run_hook(
        codex_session_start.HOOK_NAME,
        codex_session_start.handle,
        stage.payload(source="clear", session_id="new-session"),
        namespace="codex",
    )
    body = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "/logs/a.log" in body
    assert str(stage.root / "relative.log") in body
    assert "reading unconfirmed" in body


@pytest.mark.parametrize("tool_input", [{"workdir": None}, {"workdir": "relative"}])
def test_invalid_execution_override_never_falls_back_to_session_cwd(
    stage: HookStage, tool_input: dict[str, object]
) -> None:
    _post(stage, tool_name="Bash", tool_input={"command": "head a.py", **tool_input})
    assert stage.observed_lines() == []
    assert "input_workdir=invalid" in stage.journal_text()


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(
        ("git", "-c", "user.email=t@example.invalid", "-c", "user.name=t",
         *arguments),
        cwd=str(root), check=True, capture_output=True,
    )


@pytest.mark.parametrize("worktree", [False, True])
def test_discovered_database_location_never_replaces_file_base(
    stage: HookStage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, worktree: bool
) -> None:
    # 발견은 git 클라이언트에게 본 체크아웃을 묻는다 — 그래서
    # 무대도 손으로 지은 표식이 아니라 실제 git 이 만든 자리여야 한다.
    _git(stage.root, "init", "-q", "-b", "main")
    (stage.root / "README").write_text("stage\n", encoding="utf-8")
    _git(stage.root, "add", "README")
    _git(stage.root, "commit", "-qm", "init")
    if worktree:
        checkout = tmp_path / "worktree"
        _git(stage.root, "worktree", "add", "-q", str(checkout), "-b", "example")
    else:
        checkout = stage.root
    start = checkout / "subdir"
    start.mkdir()
    monkeypatch.chdir(tmp_path)  # 프로세스 위치도 DB 위치도 파일의 기준이 아니다.
    post_tool_use.run_hook(
        post_tool_use.HOOK_NAME,
        post_tool_use.handle,
        stage.payload(
            cwd=str(start),
            tool_name="Bash",
            tool_input={"command": "cat a.py"},
            tool_response="body without exit status",
        ),
    )
    entries = [json.loads(line) for line in stage.observed_lines()]
    assert len(entries) == 1
    assert entries[0]["path"] == str(start / "a.py")
    assert entries[0]["outcome"] == "unknown"
    assert "path_base=payload.cwd" in stage.journal_text()
