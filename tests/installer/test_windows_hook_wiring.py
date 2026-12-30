"""Windows 훅 배선 — 셸 없는 argv, 두 호스트의 꼴, 판정의 멱등, 부트스트랩의 실 왕복.

과녁: 1) Codex 의 POSIX 문면은 한 글자도 안 바뀐다 2) Claude Code 항목은 두 OS 에서
**같은** OS 중립 launcher 한 줄이고(프로젝트 폴더는 공유될 수 있다), Codex 는
command 옆에 commandWindows 3) 설치물이면 ``-m``, 체크아웃이면 부트스트랩 4)
Windows 에서 세운 Claude Code 파일은 POSIX 기대값으로 판정해도 «동일» 5) 부트스트랩
argv 는 이 기계에서도 실제로 돌아 stdin 의 한글 경로를 관측 장부에 눕힌다.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from lncontextservice.hooks import post_tool_use
from lncontextservice.installer import claude_hook_wiring, codex_hook_wiring
from lncontextservice.installer.claude_hook_wiring import (
    default_project_settings,
    install_claude_hooks,
    judge_claude_hooks,
)
from lninstallbase.config_verdict import STATE_SAME
from lninstallbase.install_outcome import STATE_WROTE
from lninstallbase.locations import (
    INSTALLED_RESOURCES_RELATIVE,
    PROJECT_DECLARATION_NAME,
    PROJECT_NAME,
    InstallerLocations,
)
from lncontextservice.installer.wiring_intent import (LAUNCHER_NAME, WiringIntent)
from lninstallbase.launcher_intent import UTF8_MODE_ARGUMENTS

REPO_SRC = Path(__file__).resolve().parents[2] / "src"


def _checkout_intent(tmp_path: Path, windows: bool) -> WiringIntent:
    """체크아웃 꼴의 자리 — ``src`` 옆에 이 패키지를 이름하는 pyproject 가 선다."""
    root = tmp_path / "작업 저장소" / "ln_context"
    (root / "src" / "lncontext").mkdir(parents=True, exist_ok=True)
    (root / PROJECT_DECLARATION_NAME).write_text(
        f'[project]\nname = "{PROJECT_NAME}"\n', encoding="utf-8"
    )
    return WiringIntent(
        InstallerLocations(
            interpreter=r"C:\Program Files\Python 3.13\python.exe",
            source_root=str(root / "src"),
        ),
        windows_flag=windows,
    )


def _installed_intent(tmp_path: Path) -> WiringIntent:
    site = tmp_path / "venv" / "Lib" / "site-packages"
    (site / INSTALLED_RESOURCES_RELATIVE).mkdir(parents=True)
    return WiringIntent(
        InstallerLocations(
            interpreter=r"C:\venv\Scripts\python.exe", source_root=str(site)
        ),
        windows_flag=True,
    )


# ------------------------------------------------------------ 꼴의 갈림


def test_posix_wiring_is_byte_for_byte_unchanged(tmp_path: Path) -> None:
    intent = _checkout_intent(tmp_path, windows=False)
    entry = claude_hook_wiring.PLACEMENTS[0].handlers[0].entry(intent)
    assert set(entry) == {"type", "command", "timeout", "statusMessage"}
    assert entry["command"].startswith(f"{LAUNCHER_NAME} lncontextservice.")
    codex = codex_hook_wiring.SESSION_START.group(intent)["hooks"][0]
    # Codex 도 같은 launcher 를 지난다.
    assert codex["command"] == f"{LAUNCHER_NAME} --global {codex_hook_wiring.SESSION_START.module}"
    assert "commandWindows" not in codex


def test_windows_claude_code_handler_is_the_same_neutral_line(tmp_path: Path) -> None:
    """공유 폴더의 settings.json 은 두 OS 가 같은 파일로 읽는다 — 기계 값은 0 이다."""
    windows = _checkout_intent(tmp_path, windows=True)
    posix = _checkout_intent(tmp_path, windows=False)
    handler = claude_hook_wiring.PLACEMENTS[0].handlers[0]
    entry = handler.entry(windows)
    assert entry == handler.entry(posix)
    assert entry["command"] == f"{LAUNCHER_NAME} {handler.module}"
    assert "args" not in entry
    for machine_value in ("python.exe", "PYTHONPATH", "작업 저장소", "$", "%"):
        assert machine_value not in json.dumps(entry, ensure_ascii=False)


def test_windows_codex_handler_keeps_command_and_adds_command_windows(
    tmp_path: Path,
) -> None:
    intent = _checkout_intent(tmp_path, windows=True)
    handler = codex_hook_wiring.SESSION_START.group(intent)["hooks"][0]
    assert handler["command"].startswith(f"{LAUNCHER_NAME} --global ")  # POSIX 문면은 launcher 꼴
    windows = handler["commandWindows"]
    from lncontextservice.installer.post_tool_merge import ms_crt_argv
    assert ms_crt_argv(windows) == list(intent.hook_argv(codex_hook_wiring.SESSION_START.module))
    assert codex_hook_wiring.SESSION_START.module in windows


def test_an_installed_distribution_uses_dash_m(tmp_path: Path) -> None:
    intent = _installed_intent(tmp_path)
    module = claude_hook_wiring.PLACEMENTS[0].handlers[0].module
    assert intent.hook_argv(module) == (
        intent.locations.interpreter, *UTF8_MODE_ARGUMENTS,
        *intent.bytecode_arguments(), "-m", module,
    )
    from lncontextservice.installer.post_tool_merge import ms_crt_argv
    assert ms_crt_argv(intent.hook_command_windows(module)) == list(intent.hook_argv(module))



# ------------------------------------------------------------ 판정의 멱등


def test_windows_wiring_judges_itself_same_and_so_does_posix(
    tmp_path: Path,
) -> None:
    """Windows 에서 세운 파일을 맥이 열어도 «동일» — 그래야 공유 폴더에서 한 번만 선다."""
    project = tmp_path / "project"
    project.mkdir()
    windows = _checkout_intent(tmp_path, windows=True)
    outcome = install_claude_hooks(project, windows, "20260915T000000")
    assert outcome.state == STATE_WROTE
    document = json.loads(
        default_project_settings(project).read_text(encoding="utf-8")
    )
    assert judge_claude_hooks(document, windows).state == STATE_SAME
    posix = _checkout_intent(tmp_path, windows=False)
    assert judge_claude_hooks(document, posix).state == STATE_SAME
    other_machine = WiringIntent(
        InstallerLocations(interpreter="/elsewhere/python3", source_root="/elsewhere/src"),
        windows_flag=False,
    )
    assert judge_claude_hooks(document, other_machine).state == STATE_SAME


# ------------------------------------------- 부트스트랩의 실 왕복(이 기계)


def test_the_bootstrap_argv_runs_the_hook_without_pythonpath(tmp_path: Path) -> None:
    """Windows 용 argv 지만 Python 이라 여기서도 돈다 — PYTHONPATH 없이, 한글 경로로."""
    import sys

    project = tmp_path / "프로젝트"
    (project / ".ln_context").mkdir(parents=True)
    sqlite3.connect(project / ".ln_context" / "store.sqlite3").close()
    intent = WiringIntent(
        InstallerLocations(interpreter=sys.executable, source_root=str(REPO_SRC)),
        windows_flag=True,
    )
    argv = intent.hook_argv(post_tool_use.__name__)
    assert argv[-2] == "-c"
    payload = {
        "session_id": "s", "hook_event_name": "PostToolUse", "cwd": str(project),
        "tool_name": "Read", "tool_input": {"file_path": str(project / "한글.md")},
    }
    done = subprocess.run(
        argv, input=json.dumps(payload, ensure_ascii=False), text=True,
        capture_output=True, env={"PATH": "/usr/bin:/bin"}, timeout=60,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    ledger = (project / ".ln_context" / "observed_paths.jsonl").read_text(encoding="utf-8")
    assert str(project / "한글.md") in [json.loads(line)["path"] for line in ledger.splitlines()]


def test_a_percent_in_a_path_refuses_the_windows_command_loudly(tmp_path: Path) -> None:
    """817 — cmd 는 큰따옴표 안의 %NAME% 도 펼친다. 깨질 줄 대신 거절이다."""
    intent = WiringIntent(
        InstallerLocations(
            interpreter=r"C:\Users\%USERNAME%\python.exe", source_root=str(tmp_path / "src")
        ),
        windows_flag=True,
    )
    with pytest.raises(ValueError, match="cannot be escaped"):
        intent.hook_command_windows(post_tool_use.__name__)


# ------------------------------------------------------ cmd 메타문자의 인용


def test_cmd_metacharacters_in_paths_are_quoted_and_round_trip() -> None:
    """``C:\\R&D\\python.exe`` 의 & 는 cmd 의 명령 구분자다 — 인용돼야 같은 argv 다."""
    from lninstallbase.launcher_intent import windows_quoted_argument

    def ms_crt_argv(line: str) -> list[str]:
        """CommandLineToArgvW 규칙의 참조 구현 — 시험이 되읽기를 직접 확인한다."""
        argv: list[str] = []
        current = ""
        in_quotes = False
        i = 0
        while i < len(line):
            ch = line[i]
            if ch == "\\":
                run = 0
                while i < len(line) and line[i] == "\\":
                    run += 1
                    i += 1
                if i < len(line) and line[i] == '"':
                    current += "\\" * (run // 2)
                    if run % 2:
                        current += '"'
                        i += 1
                    else:
                        in_quotes = not in_quotes
                        i += 1
                else:
                    current += "\\" * run
                continue
            if ch == '"':
                in_quotes = not in_quotes
            elif ch in " \t" and not in_quotes:
                if current:
                    argv.append(current)
                    current = ""
            else:
                current += ch
            i += 1
        if current:
            argv.append(current)
        return argv

    samples = [
        r"C:\R&D\python.exe", r"C:\Program Files\py.exe", "plain", r"C:\dir\\",
        'say "hi"', "a|b", "x%y%", "(paren)", "C:\\한글 경로\\src",
        "import runpy,sys;sys.path.insert(0,'C:\\\\x');runpy.run_module('m')",
    ]
    for sample in samples:
        quoted = windows_quoted_argument(sample)
        assert ms_crt_argv(quoted) == [sample], (sample, quoted)
    assert windows_quoted_argument(r"C:\R&D\python.exe").startswith('"')
    assert " ".join(windows_quoted_argument(s) for s in ["a b", "c&d"]) == '"a b" "c&d"'
