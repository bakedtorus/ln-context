"""Claude Code 훅 launcher — 기계 값을 지는 실물이 스크립트 디렉터리에 선다.

과녁: 1) POSIX 는 sh(실행 비트), Windows 는 ``.cmd`` — 각각 이 기계의 인터프리터가
박힌다 2) 세운 sh launcher 는 이 기계에서 실제로 훅 모듈을 돌린다(PYTHONPATH 없이,
한글 경로로) 3) 재실행은 무동작, 낡은 우리 파일은 백업 뒤 갱신, 남의 파일은 안
덮는다 4) PATH 에서 안 잡히면 결과가 크게 말한다 5) ``.cmd`` 본문은 MS CRT
규칙으로 되읽어 같은 argv 다 6) 전역 층이 launcher 를 세운다.
"""

from __future__ import annotations

import io
import json
import os
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from lncontextservice.installer.hook_gate import GLOBAL_FLAG
from lncontextservice.hooks import post_tool_use
from lninstallbase.install_outcome import STATE_SAME, STATE_WROTE
from lncontextservice.installer.launcher_wiring import (install_launcher, launcher_path)
from lninstallbase.launcher_files import default_launcher_directory, windows_user_path_registrar
from lninstallbase.locations import (
    INSTALLED_RESOURCES_RELATIVE,
    PROJECT_DECLARATION_NAME,
    PROJECT_NAME,
    InstallerLocations,
)
from lncontextservice.installer.wiring_intent import (
    LAUNCHER_CMD_NAME,
    LAUNCHER_NAME,
    LAUNCHER_OWNERSHIP_MARK,
    WiringIntent,
)

REPO_SRC = Path(__file__).resolve().parents[2] / "src"
STAMP = "20260915T000000"


def _this_machine(windows: bool = False) -> WiringIntent:
    return WiringIntent(
        InstallerLocations(interpreter=sys.executable, source_root=str(REPO_SRC)),
        windows_flag=windows,
    )


# ------------------------------------------------------------ 자리와 꼴


def test_the_launcher_directory_is_this_interpreters_scripts_directory() -> None:
    directory = default_launcher_directory()
    assert directory.is_absolute()
    assert directory.name in {"bin", "Scripts"}


def test_posix_launcher_is_an_executable_sh_script_naming_this_interpreter(
    tmp_path: Path,
) -> None:
    intent = _this_machine()
    outcome = install_launcher(tmp_path, intent, STAMP)
    assert outcome.state == STATE_WROTE, outcome
    path = launcher_path(tmp_path, intent)
    assert path.name == LAUNCHER_NAME
    assert os.access(path, os.X_OK)
    body = path.read_text(encoding="utf-8")
    assert body.startswith("#!/bin/sh\n")
    assert LAUNCHER_OWNERSHIP_MARK in body
    assert shlex.split(body.splitlines()[-1])[1] == sys.executable
    assert repr(str(REPO_SRC)) in shlex.split(body.splitlines()[-1])[-2]
    assert body.rstrip().endswith('"$@"')


def test_windows_launcher_is_a_cmd_file_with_crlf(tmp_path: Path) -> None:
    site = tmp_path / "venv" / "Lib" / "site-packages"
    (site / INSTALLED_RESOURCES_RELATIVE).mkdir(parents=True)
    intent = WiringIntent(
        InstallerLocations(interpreter=r"C:\venv\Scripts\python.exe", source_root=str(site)),
        windows_flag=True,
    )
    outcome = install_launcher(tmp_path, intent, STAMP)
    assert outcome.state == STATE_WROTE, outcome
    path = launcher_path(tmp_path, intent)
    assert path.name == LAUNCHER_CMD_NAME
    raw = path.read_bytes()
    assert raw.startswith(b"@echo off\r\n") and b"\n" not in raw.replace(b"\r\n", b"")
    # The installed form runs a bootstrap too: it turns a former module name into the current one.
    # The gate in front strips --global into LN_HOOK_ARGS, which follows the command.
    assert raw.rstrip().endswith(b" %LN_HOOK_ARGS%") and b" -c " in raw and b"runpy.run_module(m," in raw
    assert b"python.exe -X utf8 -X " in raw
    assert b"pycache_prefix=" in raw


def test_a_percent_in_a_path_refuses_the_windows_launcher_loudly(tmp_path: Path) -> None:
    intent = WiringIntent(
        InstallerLocations(
            interpreter=r"C:\Users\%USERNAME%\python.exe", source_root=str(tmp_path / "src")
        ),
        windows_flag=True,
    )
    with pytest.raises(ValueError, match="contains '%'"):
        intent.launcher_cmd_text()


# ------------------------------------------------- .cmd 명령 줄은 ASCII


def _windows_intent(root: Path, interpreter: str, cache: str, short_path=None):
    """A checkout under *root* (its src is the source root) wired as a Windows launcher; short names are faked."""
    source = root / "src"
    source.mkdir(parents=True, exist_ok=True)
    (root / PROJECT_DECLARATION_NAME).write_text(f'[project]\nname = "{PROJECT_NAME}"\n', encoding="utf-8")
    calls = []

    def fake_short_path(path: str, *, make_directory: bool = False):
        calls.append((path, make_directory))
        return path.replace("류호일", "5B2C~1")

    intent = WiringIntent(
        InstallerLocations(interpreter=interpreter, source_root=str(source)),
        windows_flag=True, bytecode_cache=cache, short_path=short_path or fake_short_path,
    )
    return intent, calls


def _command_line(body: str) -> str:
    """The line cmd.exe runs — the last; before it stand ``@echo off``, the ``rem`` ownership mark and, in the daemon
    launcher, ``setlocal`` and its ``set`` lines."""
    return [line for line in body.split("\r\n") if line][-1]


def test_non_ascii_interpreter_and_cache_are_written_by_their_short_names(tmp_path: Path) -> None:
    intent, calls = _windows_intent(tmp_path / "ascii", "C:\\Users\\류호일\\python.exe",
                                    "C:\\Users\\류호일\\cache")
    line = _command_line(intent.launcher_cmd_text())
    assert line.isascii(), line
    assert "C:\\Users\\5B2C~1\\python.exe" in line
    assert "C:\\Users\\5B2C~1\\cache" in line
    assert ("C:\\Users\\류호일\\python.exe", False) in calls
    assert any(path.endswith("C:\\Users\\류호일\\cache") and made for path, made in calls)


@pytest.mark.parametrize("answer", [None, "C:\\Users\\류호~1\\python.exe"],
                         ids=["no_short_name", "short_name_not_ascii"])
def test_a_non_ascii_interpreter_without_an_ascii_short_name_refuses_loudly(tmp_path: Path, answer) -> None:
    intent, _ = _windows_intent(tmp_path / "ascii", "C:\\Users\\류호일\\python.exe", "C:\\cache",
                                short_path=lambda path, *, make_directory=False: answer)
    with pytest.raises(ValueError, match="is not ASCII") as refused:
        intent.launcher_cmd_text()
    assert "류호일" in str(refused.value)
    assert "8.3 short names" in str(refused.value)


# ------------------------------------------------- .cmd 본문 전체 ASCII와 옛 표식


@pytest.mark.parametrize("windows", [False, True], ids=["sh", "cmd"])
def test_a_launcher_with_the_older_em_dash_mark_is_ours_and_rewritten(tmp_path: Path, windows: bool) -> None:
    """Second condition — the em-dash mark of an earlier version is recognised; the file is backed up and rewritten."""
    if windows:
        intent, _ = _windows_intent(tmp_path / "ascii", "C:\\Python\\python.exe", "C:\\cache")
        current = intent.launcher_cmd_text()
    else:
        intent = _this_machine()
        current = intent.launcher_sh_text()
    old = current.replace(f"{LAUNCHER_OWNERSHIP_MARK}", LAUNCHER_OWNERSHIP_MARK.replace(" - ", " \u2014 ", 1))
    assert old != current and "\u2014" in old
    scripts = tmp_path / "scripts"
    path = launcher_path(scripts, intent)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(old.encode("utf-8"))
    outcome = install_launcher(scripts, intent, STAMP)
    assert outcome.state == STATE_WROTE and not outcome.failed, outcome.lines()
    assert path.read_bytes().decode("utf-8").replace("\r\n", "\n") == current.replace("\r\n", "\n")
    assert (path.parent / f"{path.name}.ln-context-backup-{STAMP}").read_bytes() == old.encode("utf-8")


# ------------------------------------------------------ 실 왕복(이 기계)


@pytest.mark.environment("posix", reason="POSIX executable; native cmd covered separately")
def test_the_sh_launcher_runs_the_hook_module_it_is_handed(tmp_path: Path) -> None:
    """사용자 설정의 ``ln-context-hook --global <모듈>`` 이 실제로 이 기계의 훅을 돌린다(훅은 프로젝트에서 돈다)."""
    intent = _this_machine()
    install_launcher(tmp_path, intent, STAMP)
    project = tmp_path / "프로젝트"
    (project / ".ln_context").mkdir(parents=True)
    sqlite3.connect(project / ".ln_context" / "store.sqlite3").close()
    payload = {
        "session_id": "s", "hook_event_name": "PostToolUse", "cwd": str(project),
        "tool_name": "Read", "tool_input": {"file_path": str(project / "한글.md")},
    }
    done = subprocess.run(
        [str(launcher_path(tmp_path, intent)), GLOBAL_FLAG, post_tool_use.__name__],
        input=json.dumps(payload, ensure_ascii=False), text=True, cwd=project,
        capture_output=True, env={"PATH": "/usr/bin:/bin"}, timeout=60, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    ledger = (project / ".ln_context" / "observed_paths.jsonl").read_text("utf-8")
    assert str(project / "한글.md") in [json.loads(line)["path"] for line in ledger.splitlines()]


def test_the_launcher_caches_bytecode_under_the_profile_home_not_the_source(
    tmp_path: Path,
) -> None:
    """공유 폴더의 src 에 __pycache__ 를 쓰지 않는다 — 캐시는 이 기계의 프로필 홈."""
    source = tmp_path / "shared" / "src"
    (source / "lncontext").mkdir(parents=True)  # 체크아웃 꼴 — 부트스트랩 갈래
    (tmp_path / "shared" / PROJECT_DECLARATION_NAME).write_text(
        f'[project]\nname = "{PROJECT_NAME}"\n', encoding="utf-8"
    )
    (source / "helper_mod.py").write_text("VALUE = 7\n", encoding="utf-8")
    (source / "entry_mod.py").write_text(
        "import sys, helper_mod\nprint(sys.pycache_prefix, helper_mod.VALUE)\n",
        encoding="utf-8",
    )
    cache = tmp_path / "machine" / "pycache"
    intent = WiringIntent(
        InstallerLocations(interpreter=sys.executable, source_root=str(source)),
        bytecode_cache=str(cache),
    )
    install_launcher(tmp_path, intent, STAMP)
    project = tmp_path / "project"
    (project / ".ln_context").mkdir(parents=True)  # fast fail 이 지나가는 자리
    done = subprocess.run(
        [str(launcher_path(tmp_path, intent)), GLOBAL_FLAG, "entry_mod"], text=True, cwd=project,
        capture_output=True, env={"PATH": "/usr/bin:/bin"}, timeout=60, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == intent.runtime_bytecode_cache() + " 7"
    assert not (source / "__pycache__").exists()
    assert any(Path(intent.runtime_bytecode_cache()).rglob("helper_mod*.pyc"))


def test_the_default_bytecode_cache_is_this_machines_local_cache_not_the_profile_home() -> None:
    """캐시는 프로필 홈 밖이다 — 옛 자리의 캐시 쓰기가 옛 홈을 되살렸다."""
    from lnportableio.local_paths import default_bytecode_cache_directory

    cache = Path(_this_machine().bytecode_cache)
    import os

    assert cache == default_bytecode_cache_directory(os.environ)
    assert ".ln-context-profiles" not in cache.parts 
    assert cache.name == "pycache"


# ------------------------------------------------------------ 멱등과 소유


def test_rerunning_is_a_noop_and_a_stale_launcher_of_ours_is_replaced_with_backup(
    tmp_path: Path,
) -> None:
    intent = _this_machine()
    install_launcher(tmp_path, intent, STAMP)
    again = install_launcher(tmp_path, intent, "20260916T000000")
    assert again.state == STATE_SAME
    path = launcher_path(tmp_path, intent)
    stale = WiringIntent(
        InstallerLocations(interpreter="/old/bin/python3", source_root="/old/src")
    )
    path.write_text(stale.launcher_sh_text(), encoding="utf-8")
    replaced = install_launcher(tmp_path, intent, "20260917T000000")
    assert replaced.state == STATE_WROTE
    assert sys.executable in path.read_text(encoding="utf-8")
    backups = list(tmp_path.glob(f"{LAUNCHER_NAME}.ln-context-backup-*"))
    assert len(backups) == 1 and "/old/bin/python3" in backups[0].read_text("utf-8")


def test_a_file_we_did_not_write_is_never_overwritten(tmp_path: Path) -> None:
    intent = _this_machine()
    path = launcher_path(tmp_path, intent)
    path.write_text("#!/bin/sh\necho theirs\n", encoding="utf-8")
    outcome = install_launcher(tmp_path, intent, STAMP)
    assert outcome.failed and "not written by this installer" in outcome.why
    assert path.read_text(encoding="utf-8") == "#!/bin/sh\necho theirs\n"


def test_a_launcher_off_path_is_reported_loudly(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    outcome = install_launcher(tmp_path, _this_machine(), STAMP)
    assert outcome.state == STATE_WROTE
    assert any("WARNING" in line and "not on PATH" in line for line in outcome.lines())


def test_a_launcher_on_path_is_reported_without_warning(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}/usr/bin:/bin")
    outcome = install_launcher(tmp_path, _this_machine(windows=os.name == "nt"), STAMP, path_registrar=lambda p: "test")
    assert outcome.state == STATE_WROTE
    assert not any("WARNING" in line for line in outcome.lines())


# ------------------------------------------------------ 전역 층이 세운다


def test_the_global_layer_stands_the_launcher(tmp_path: Path, monkeypatch) -> None:
    from lninstaller import cli
    from lncontextservice.installer import global_steps as service_steps

    scripts = tmp_path / "scripts"
    monkeypatch.setattr(service_steps, "install_codex_hooks", lambda *a, **k: _quiet("Codex hooks"))
    monkeypatch.setattr(service_steps, "install_claude", lambda *a, **k: _quiet("Claude Code"))
    monkeypatch.setattr(service_steps, "install_codex", lambda *a, **k: _quiet("Codex"))
    sink = io.StringIO()
    assert cli.main([], sink, home=tmp_path / "home", scripts=scripts) == 0
    assert (scripts / (LAUNCHER_CMD_NAME if os.name == "nt" else LAUNCHER_NAME)).exists()
    assert "Claude Code hook launcher" in sink.getvalue()


def _quiet(where: str):
    from lninstallbase.install_outcome import InstallOutcome

    return InstallOutcome.unchanged(where, "stubbed")


def test_windows_off_path_hands_the_directory_to_the_user_path_registrar(
    tmp_path: Path, monkeypatch,
) -> None:
    """Windows 는 사람에게 PATH 편집을 시키지 않는다 — 레지스트리 손이 덧붙인다."""
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    site = tmp_path / "venv" / "Lib" / "site-packages"
    (site / INSTALLED_RESOURCES_RELATIVE).mkdir(parents=True)
    intent = WiringIntent(
        InstallerLocations(interpreter=r"C:\venv\Scripts\python.exe", source_root=str(site)),
        windows_flag=True,
    )
    handed: list[Path] = []

    def registrar(directory: Path) -> str:
        handed.append(directory)
        return f"added {directory} to the user PATH (registry)"

    outcome = install_launcher(tmp_path, intent, STAMP, path_registrar=registrar)
    assert outcome.state == STATE_WROTE
    assert handed == [tmp_path]
    assert any("added" in line and "user PATH" in line for line in outcome.detail)
    assert not any("WARNING" in line for line in outcome.lines())


def test_a_failing_registrar_is_reported_not_raised(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    site = tmp_path / "venv" / "Lib" / "site-packages"
    (site / INSTALLED_RESOURCES_RELATIVE).mkdir(parents=True)
    intent = WiringIntent(
        InstallerLocations(interpreter=r"C:\venv\Scripts\python.exe", source_root=str(site)),
        windows_flag=True,
    )

    def registrar(directory: Path) -> str:
        raise PermissionError("registry is read-only here")

    outcome = install_launcher(tmp_path, intent, STAMP, path_registrar=registrar)
    assert outcome.state == STATE_WROTE and not outcome.failed
    lines = outcome.lines()
    assert any(line.startswith("WARNING: could not add") for line in lines)
    assert any(line.strip().startswith("action: add") and "by hand" in line for line in lines)


@pytest.mark.environment("posix", reason="the registrar reaches winreg only on Windows")
def test_the_user_path_registrar_off_windows_stops_as_the_winreg_import_did(tmp_path: Path) -> None:
    """Windows 가 아닌 곳에서 부르면 winreg import 와 같은 ModuleNotFoundError 로 멈추고 아무것도 안 쓴다."""
    with pytest.raises(ModuleNotFoundError) as stopped:
        windows_user_path_registrar(tmp_path)
    assert stopped.value.name == "winreg"
    assert list(tmp_path.iterdir()) == []
