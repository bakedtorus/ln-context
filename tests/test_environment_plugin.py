"""The environment marker and skip_unless act as the design says — child pytest runs over planted test files.

Each case writes a small test file into a scratch folder and runs pytest on it in a child process with only this
plugin loaded. The requirement that holds is this platform's own name; the one that does not is the other side
(``windows`` here on POSIX, ``posix`` on Windows), so the same cases hold on every supported platform.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import environment_requirements as vocabulary

TESTS = Path(__file__).resolve().parent
HERE = vocabulary.this_platform()
HELD = {"darwin": "macos", "linux": "linux", "win32": "windows"}[HERE]
UNMET = "posix" if HERE == "win32" else "windows"


def _run(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "test_planted.py").write_text(textwrap.dedent(source), encoding="utf-8")
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join([str(TESTS), environment.get("PYTHONPATH", "")])
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "-p", "environment_plugin",
         "-c", os.devnull, "--rootdir", str(tmp_path), str(tmp_path)],
        cwd=tmp_path, env=environment, capture_output=True, text=True, encoding="utf-8", timeout=120,
        stdin=subprocess.DEVNULL, check=False)


def test_a_held_requirement_runs_and_an_unmet_one_skips_with_its_name_and_reason(tmp_path: Path) -> None:
    done = _run(tmp_path, f"""
        import pytest

        @pytest.mark.environment("{HELD}", reason="held here")
        def test_runs():
            pass

        @pytest.mark.environment("{UNMET}", reason="the other side")
        def test_left_out():
            raise AssertionError("must not run")
    """)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "1 passed, 1 skipped" in done.stdout
    unmet = vocabulary.REQUIREMENTS[UNMET]
    assert f"environment: needs {UNMET} ({unmet.description}) — the other side" in done.stdout
    assert f"environment skips: {UNMET} 1" in done.stdout
    assert f"environment here: {HERE}; holds: " in done.stdout


def test_a_module_marker_and_a_class_marker_reach_every_test_under_them(tmp_path: Path) -> None:
    done = _run(tmp_path, f"""
        import pytest

        pytestmark = pytest.mark.environment("{UNMET}", reason="module wide")

        def test_one():
            raise AssertionError("must not run")

        @pytest.mark.environment("{HELD}", reason="class wide")
        class TestTwo:
            def test_two(self):
                raise AssertionError("must not run either; the module requirement still holds back")
    """)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 skipped" in done.stdout
    assert f"environment skips: {UNMET} 2" in done.stdout


def test_an_unknown_name_stops_the_run_naming_the_test_and_the_name(tmp_path: Path) -> None:
    done = _run(tmp_path, """
        import pytest

        @pytest.mark.environment("no_such_place", reason="typo")
        def test_unknown():
            pass
    """)
    assert done.returncode == 4, done.stdout + done.stderr
    output = done.stdout + done.stderr
    assert "test_planted.py::test_unknown" in output
    assert "unknown environment requirement 'no_such_place'" in output


def test_an_empty_reason_stops_the_run(tmp_path: Path) -> None:
    done = _run(tmp_path, f"""
        import pytest

        @pytest.mark.environment("{HELD}", reason="  ")
        def test_reasonless():
            pass
    """)
    assert done.returncode == 4, done.stdout + done.stderr
    assert "gives no reason" in done.stdout + done.stderr


def test_skip_unless_leaves_out_a_module_and_a_fixture_in_place(tmp_path: Path) -> None:
    (tmp_path / "test_module_level.py").write_text(textwrap.dedent(f"""
        from environment_plugin import skip_unless

        skip_unless("{UNMET}", reason="imports need it")

        def test_never():
            raise AssertionError("must not run")
    """), encoding="utf-8")
    done = _run(tmp_path, f"""
        import pytest
        from environment_plugin import skip_unless

        @pytest.fixture(params=["{HELD}", "{UNMET}"])
        def place(request):
            skip_unless(request.param, reason="the parameter decides")
            return request.param

        def test_with_place(place):
            assert place == "{HELD}"
    """)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "1 passed, 2 skipped" in done.stdout
    assert f"{UNMET} 1" in done.stdout and f"{UNMET} (module) 1" in done.stdout


def test_the_vocabulary_names_where_each_requirement_can_hold() -> None:
    assert vocabulary.platforms_of(["posix"]) == vocabulary.POSIX_PLATFORMS
    assert vocabulary.platforms_of(["windows"]) == vocabulary.WINDOWS_PLATFORMS
    assert vocabulary.platforms_of(["posix", "unix_socket"]) == vocabulary.POSIX_PLATFORMS
    assert vocabulary.platforms_of(["symlink_privilege"]) == vocabulary.ALL_PLATFORMS
    assert vocabulary.platforms_of(["posix", "windows"]) == frozenset()
    assert vocabulary.holds(HELD) and not vocabulary.holds(UNMET)


def test_a_skip_unless_skip_is_reported_where_it_was_called(tmp_path: Path) -> None:
    """The -rs summary names the module or test line that called skip_unless, not the plugin."""
    (tmp_path / "test_left_module.py").write_text(textwrap.dedent(f"""
        from environment_plugin import skip_unless

        skip_unless("{UNMET}", reason="module left out")
    """), encoding="utf-8")
    done = _run(tmp_path, f"""
        from environment_plugin import skip_unless

        def test_left_in_place():
            skip_unless("{UNMET}", reason="test left out")
    """)
    assert done.returncode == 0, done.stdout + done.stderr
    skipped = [line for line in done.stdout.splitlines() if line.startswith("SKIPPED")]
    assert len(skipped) == 2, done.stdout
    assert not any("environment_plugin.py" in line for line in skipped), skipped
    assert any("test_left_module.py:4: " in line and "module left out" in line for line in skipped), skipped
    assert any("test_planted.py:5: " in line and "test left out" in line for line in skipped), skipped
