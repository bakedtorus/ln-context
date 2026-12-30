"""Windows repair contracts the design-the design; every configuration is synthetic."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lncontextservice.installer.codex_hook_wiring import install_codex_hooks
from lncontextservice.installer.launcher_wiring import install_launcher, launcher_path
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer.wiring_intent import WiringIntent


def wiring(root, python=sys.executable):
    src = root / "src"
    src.mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text('[project]\nname="ln-context"\n', encoding="utf-8")
    return WiringIntent(InstallerLocations(python, str(src)), windows_flag=True)


def legacy(intent, variant, windows=True):
    module = "lncontextservice.hooks." + (
        "session_start" if variant == 0 else "codex_session_start"
    )
    handler = {
        "type": "command",
        "command": intent.hook_command(module),
        "timeout": 15,
        "statusMessage": "restoring work context from ln-context",
        "additionalContextLimit": 5000,
    }
    if windows:
        handler["commandWindows"] = intent.hook_command_windows(module)
    return {
        "matcher": "^(startup|clear|compact)$" if variant == 2 else "^compact$",
        "hooks": [handler],
    }


@pytest.mark.parametrize("variant", range(3))
@pytest.mark.parametrize("move_python", [False, True])
@pytest.mark.parametrize("move_source", [False, True])
@pytest.mark.parametrize("windows", [False, True])
def test_issued_legacy_moves_with_backup_and_then_is_unchanged(
    tmp_path, variant, move_python, move_source, windows
):
    old = wiring(tmp_path / "이전 😀", r"C:\old Python\python.exe")
    new = wiring(
        tmp_path / ("새 😀" if move_source else "이전 😀"),
        r"C:\new Python\python.exe" if move_python else old.locations.interpreter,
    )
    group = legacy(old, variant, windows)
    other = {"matcher": "other", "hooks": [{"command": "other"}]}
    document = {"custom": "keep", "hooks": {"SessionStart": [other, group]}}
    path = tmp_path / "hooks.json"
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    before = path.read_bytes()
    result = install_codex_hooks(path, tmp_path / "config.toml", new, "one", "codex")
    assert result.state == "wrote", result
    assert next(tmp_path.glob("*backup*")).read_bytes() == before
    changed = json.loads(path.read_text(encoding="utf-8"))
    assert changed["custom"] == "keep"
    assert changed["hooks"]["SessionStart"][0] == other
    after = path.read_bytes()
    assert (
        install_codex_hooks(path, tmp_path / "config.toml", new, "two", "codex").state
        == "same"
    )
    assert path.read_bytes() == after
    assert len(list(tmp_path.glob("*backup*"))) == 1


@pytest.mark.parametrize(
    "change",
    ["timeout", "extra", "duplicate", "mixed", "option", "source", "cache", "shape"],
)
def test_legacy_conflict_preserves_whole_file(tmp_path, change):
    old, new = wiring(tmp_path / "old"), wiring(tmp_path / "new")
    group = legacy(old, 0)
    handler = group["hooks"][0]
    groups = [group]
    if change == "timeout":
        handler["timeout"] = 99
    elif change == "extra":
        handler["custom"] = True
    elif change == "duplicate":
        groups.append(copy.deepcopy(group))
    elif change == "mixed":
        handler["commandWindows"] = old.hook_command_windows(
            "lncontextservice.hooks.codex_session_start"
        )
    elif change == "option":
        handler["commandWindows"] += " --custom"
    elif change == "source":
        handler["commandWindows"] = new.hook_command_windows(
            "lncontextservice.hooks.session_start"
        )
    elif change == "cache":
        custom = WiringIntent(
            old.locations, windows_flag=True, bytecode_cache=r"C:\custom-cache"
        )
        handler["commandWindows"] = custom.hook_command_windows(
            "lncontextservice.hooks.session_start"
        )
    else:
        group["matcher"] = []
    path = tmp_path / "hooks.json"
    path.write_text(json.dumps({"hooks": {"SessionStart": groups}}), encoding="utf-8")
    before = path.read_bytes()
    result = install_codex_hooks(path, tmp_path / "config.toml", new, "one", "codex")
    assert result.state == "different"
    assert path.read_bytes() == before
    assert not list(tmp_path.glob("*backup*"))


@pytest.mark.parametrize(
    "value, expected",
    [
        (r"C:\cache", "\\\\?\\C:\\cache"),
        (r"\\server\share\cache", "\\\\?\\UNC\\server\\share\\cache"),
        ("relative", "relative"),
    ],
)
def test_cache_conversion_keeps_destination(value, expected):
    intent = WiringIntent(
        InstallerLocations(r"C:\python.exe", r"C:\src"),
        windows_flag=True,
        bytecode_cache=value,
    )
    assert intent.runtime_bytecode_cache() == expected
    assert intent.environment()["PYTHONPYCACHEPREFIX"] == expected
    assert intent.bytecode_arguments()[-1] == "pycache_prefix=" + expected


@pytest.mark.environment("windows", reason="Windows native cmd and long path filesystem")
def test_native_launcher_long_cache_is_created_and_reused(tmp_path):
    intent = wiring(tmp_path / ("한글 😀 " + "x" * 50))
    source = Path(intent.locations.source_root)
    (source / "helper_mod.py").write_text("VALUE=7\n", encoding="utf-8")
    (source / "entry_mod.py").write_text(
        "import sys,json,importlib.machinery as m\n"
        "reads=[]\noriginal=m.SourceFileLoader.get_data\n"
        "def traced(self,path):\n reads.append(path);return original(self,path)\n"
        "m.SourceFileLoader.get_data=traced\n"
        "import helper_mod\n"
        "print(json.dumps({'cache':helper_mod.__cached__,'reads':reads,'value':helper_mod.VALUE}))\n", encoding="utf-8")
    cache = tmp_path / ("cache" + "y" * 40)
    intent = WiringIntent(
        intent.locations, windows_flag=True, bytecode_cache=str(cache)
    )
    install_launcher(
        tmp_path / "bin", intent, "one", path_registrar=lambda p: "test only"
    )
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    # The launcher runs a module only for a hook command written with --global, in a place that holds a store
    # (cmd_gate); this is that gate's run on Windows.
    (tmp_path / ".ln_context").mkdir()
    command = [str(launcher_path(tmp_path / "bin", intent)), "--global", "entry_mod"]
    answers = []
    for _ in range(2):
        done = subprocess.run(
            command,
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        answers.append(json.loads(done.stdout))
    path = Path(answers[0]["cache"])
    assert len(str(path)) > 260
    assert path.exists()
    assert answers[1]["value"] == 7
    assert str(source / "helper_mod.py") not in answers[1]["reads"]
    assert str(path) in answers[1]["reads"]
    assert not (source / "__pycache__").exists()


@pytest.mark.environment("windows", reason="Windows short names, a junction and native cmd")
def test_a_launcher_through_a_hangul_junction_and_cache_is_ascii_and_runs(tmp_path):
    """비ASCII 인터프리터·캐시 경로는 8.3 짧은 이름으로 적혀 cmd 가 깨뜨리지 않는다."""
    import _winapi

    base = Path(getattr(sys, "_base_executable", sys.executable))
    junction = tmp_path / "파이썬 링크"
    _winapi.CreateJunction(str(base.parent), str(junction))
    intent = wiring(tmp_path / "ascii-root", python=str(junction / base.name))
    intent = WiringIntent(intent.locations, windows_flag=True, bytecode_cache=str(tmp_path / "캐시"))
    (Path(intent.locations.source_root) / "entry_mod.py").write_text("print('ran')\n", encoding="utf-8")
    install_launcher(tmp_path / "bin", intent, "one", path_registrar=lambda p: "test only")
    launcher = launcher_path(tmp_path / "bin", intent)
    command_line = launcher.read_bytes().split(b"\r\n")[2]
    assert command_line.isascii(), command_line
    (tmp_path / ".ln_context").mkdir()  # the cmd gate runs a module only where a store stands
    done = subprocess.run([str(launcher), "--global", "entry_mod"], cwd=tmp_path, capture_output=True, timeout=60,
                          check=False)
    assert done.returncode == 0, done.stderr
    assert b"ran" in done.stdout


def test_legacy_backup_failure_changes_nothing(tmp_path, monkeypatch):
    old, new = wiring(tmp_path / "old"), wiring(tmp_path / "new")
    path = tmp_path / "hooks.json"
    path.write_text(json.dumps({"hooks": {"SessionStart": [legacy(old, 1)]}}), encoding="utf-8")
    before = path.read_bytes()
    real_open = Path.open

    def denied(p, *args, **kwargs):
        if "backup" in p.name:
            raise PermissionError("synthetic backup failure")
        return real_open(p, *args, **kwargs)

    monkeypatch.setattr(Path, "open", denied)
    with pytest.raises(PermissionError):
        install_codex_hooks(path, tmp_path / "config.toml", new, "one", "codex")
    assert path.read_bytes() == before


def test_rewire_converts_only_known_default_cache(tmp_path):
    from lncontextservice.installer.server_rewiring import relocated_entry

    intent = wiring(tmp_path)
    entry = intent.codex_entry()
    entry["env"]["PYTHONPYCACHEPREFIX"] = intent.bytecode_cache
    moved = relocated_entry(entry, intent)
    assert moved["env"]["PYTHONPYCACHEPREFIX"] == intent.runtime_bytecode_cache()
    entry["env"]["PYTHONPYCACHEPREFIX"] = r"C:\custom cache"
    moved = relocated_entry(entry, intent)
    assert moved["env"]["PYTHONPYCACHEPREFIX"] == r"C:\custom cache"