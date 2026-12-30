"""The launcher's --global gate and fast fail, on a real sh launcher.

Each case makes the situation the gate guards against in the test — a command without --global, a directory no store
can be reached from — and asserts the launcher ended without running the module, then that the next case still runs.
The module is a stand-in that writes a marker file, so «ran» and «did not run» are both observed.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

import pytest

from lncontextservice.installer.hook_gate import GLOBAL_FLAG, sh_gate, storeless_modules
from lncontextservice.installer.launcher_wiring import hook_storeless_modules
from lncontextservice.installer.wiring_intent import WiringIntent
from lninstallbase.locations import PROJECT_DECLARATION_NAME, PROJECT_NAME, InstallerLocations

pytestmark = pytest.mark.environment("posix", reason="the POSIX sh launcher runs here; the .cmd gate is not run yet")

MODULE = "gate_marker_mod"


def _launcher(tmp_path: Path, storeless: Sequence[str] = ()) -> Path:
    source = tmp_path / "shared" / "src"
    (source / "lncontext").mkdir(parents=True)
    (tmp_path / "shared" / PROJECT_DECLARATION_NAME).write_text(f'[project]\nname = "{PROJECT_NAME}"\n', encoding="utf-8")
    (source / f"{MODULE}.py").write_text(
        "import os, pathlib, sys\npathlib.Path(os.environ['GATE_MARKER']).write_text(' '.join(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    intent = WiringIntent(InstallerLocations(interpreter=sys.executable, source_root=str(source)),
                          bytecode_cache=str(tmp_path / "pycache"))
    path = tmp_path / "bin" / "ln-context-hook"
    path.parent.mkdir()
    path.write_text(intent.launcher_sh_text(tuple(storeless)), encoding="utf-8")
    path.chmod(0o755)
    return path


def _run(launcher: Path, cwd: Path, *arguments: str, project_dir: Optional[Path] = None) -> tuple[int, Optional[str]]:
    marker = launcher.parent / "ran.txt"
    marker.unlink(missing_ok=True)
    environment = {"PATH": "/usr/bin:/bin", "GATE_MARKER": str(marker), "HOME": str(launcher.parent)}
    if project_dir is not None:
        environment["CLAUDE_PROJECT_DIR"] = str(project_dir)
    done = subprocess.run([str(launcher), *arguments], cwd=cwd, env=environment, capture_output=True, text=True,
                          encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL)
    assert not done.stderr, done.stderr
    return done.returncode, (marker.read_text(encoding="utf-8") if marker.exists() else None)


def _git(cwd: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *arguments], cwd=cwd, check=True,
                   capture_output=True)


def test_a_command_without_the_global_flag_ends_without_running(tmp_path: Path) -> None:
    launcher = _launcher(tmp_path)
    project = tmp_path / "project"
    (project / ".ln_context").mkdir(parents=True)
    assert _run(launcher, project, MODULE, "extra") == (0, None)
    assert _run(launcher, project, GLOBAL_FLAG, MODULE, "extra") == (0, "extra")  # the module sees only its own args


def test_no_store_outside_git_ends_and_a_store_here_runs(tmp_path: Path) -> None:
    launcher = _launcher(tmp_path)
    plain = tmp_path / "plain"
    plain.mkdir()
    assert _run(launcher, plain, GLOBAL_FLAG, MODULE) == (0, None)
    (plain / ".ln_context").mkdir()
    assert _run(launcher, plain, GLOBAL_FLAG, MODULE) == (0, "")


def test_the_hook_directory_comes_from_claude_project_dir(tmp_path: Path) -> None:
    launcher = _launcher(tmp_path)
    project, elsewhere = tmp_path / "project", tmp_path / "elsewhere"
    (project / ".ln_context").mkdir(parents=True)
    elsewhere.mkdir()
    assert _run(launcher, elsewhere, GLOBAL_FLAG, MODULE) == (0, None)
    assert _run(launcher, elsewhere, GLOBAL_FLAG, MODULE, project_dir=project) == (0, "")


def test_a_worktree_runs_only_when_its_main_checkout_carries_a_store(tmp_path: Path) -> None:
    launcher = _launcher(tmp_path)
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", "-b", "side", str(side))
    subdirectory = main / "deep"
    subdirectory.mkdir()
    for place in (side, subdirectory):
        assert _run(launcher, place, GLOBAL_FLAG, MODULE) == (0, None)
    (main / ".ln_context").mkdir()
    for place in (side, subdirectory):
        assert _run(launcher, place, GLOBAL_FLAG, MODULE) == (0, "")


def test_a_redirect_file_and_a_dangling_link_both_run(tmp_path: Path) -> None:
    """Both stand at .ln_context — discovery follows the one and reports the other loudly, so the gate passes both."""
    launcher = _launcher(tmp_path)
    redirected, dangling = tmp_path / "redirected", tmp_path / "dangling"
    redirected.mkdir()
    dangling.mkdir()
    (redirected / ".ln_context").write_text("store: ../somewhere/.ln_context\n", encoding="utf-8")
    (dangling / ".ln_context").symlink_to(tmp_path / "missing")
    assert _run(launcher, redirected, GLOBAL_FLAG, MODULE) == (0, "")
    assert _run(launcher, dangling, GLOBAL_FLAG, MODULE) == (0, "")


def test_a_storeless_module_runs_where_no_store_is(tmp_path: Path) -> None:
    launcher = _launcher(tmp_path, storeless=(MODULE,))
    plain = tmp_path / "plain"
    plain.mkdir()
    assert _run(launcher, plain, GLOBAL_FLAG, MODULE) == (0, "")
    assert _run(launcher, plain, MODULE) == (0, None)  # the global gate still stands in front


def test_the_storeless_list_comes_from_the_hook_modules_own_mark() -> None:
    from lncontextservice.hooks import codex_session_start, session_start

    found = hook_storeless_modules()
    assert codex_session_start.__name__ in found and session_start.__name__ not in found
    assert storeless_modules([session_start.__name__]) == ()
    with pytest.raises(ValueError):
        sh_gate(["bad name; rm -rf /"])


def test_the_fast_fail_costs_well_under_a_python_start(tmp_path: Path) -> None:
    """The cost is the launcher's own CPU time: the wall clock also holds the waiting for a busy machine's processors,
    which ran the same launcher past the bound. The fast fail (a sh and a git) with a Python start on top goes over it."""
    import resource

    def spent() -> float:
        children = resource.getrusage(resource.RUSAGE_CHILDREN)
        return children.ru_utime + children.ru_stime

    launcher = _launcher(tmp_path)
    plain = tmp_path / "plain"
    plain.mkdir()
    timings = []
    for _ in range(5):
        before = spent()
        assert _run(launcher, plain, GLOBAL_FLAG, MODULE) == (0, None)
        timings.append(spent() - before)
    assert min(timings) < 0.05, timings
    if os.environ.get("LN_CONTEXT_REPORT_TIMINGS"):
        print("fast fail CPU seconds:", sorted(timings))
