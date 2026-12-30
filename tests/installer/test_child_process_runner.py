"""Every child process of the installer runs through one runner, with its standard input closed and a time limit
— throwaway directories only; the children are short Python stand-ins.

* a child reads end-of-file on its standard input, never the installer's terminal;
* a child that does not finish in its limit is ended and raises ``ChildTimedOut`` whose words are «<command> did not
  finish in <N> s»;
* a project step whose git child times out is a [failed] line with that cause and an action that names the command to
  run by hand, and the installer ends (exit 1) with its other lines — the stand-in is the project wiring's git query;
  the branch diagnosis's git is not, because its timeout is an undetermined WARNING without a failure exit (proved in ``test_installer_seams.py`` and below);
* a child with a long limit writes a waiting line before it starts; a short one does not.

The structure test (no ``subprocess`` call outside the runner) is in ``test_output_and_input.py``.
"""

from __future__ import annotations

import io
import subprocess
import sys
import time
from pathlib import Path

import pytest

from lncontextservice.installer import branch_diagnosis, project_wiring
from lninstaller import cli
from lninstallbase.child_process import ChildTimedOut, run_child
from lninstallbase.installer_log import no_run_log
from lninstallbase.installer_names import PROJECT_VERB
from lninstallbase.output_sections import ERRORS_TITLE, SUMMARY_HEAD, sections_of
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lninstallbase.problem_report import MARK_WARNING
from lninstallbase.progress import ProgressStream, waiting_line

SLEEPER = (sys.executable, "-c", "import time; time.sleep(30)")


def test_a_child_reads_end_of_file_on_its_standard_input() -> None:
    done = run_child((sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"), timeout_seconds=5.0)
    assert done.returncode == 0 and done.stdout.strip() == "''"


def test_a_child_that_does_not_finish_in_its_limit_is_ended_and_raises_with_the_command() -> None:
    started = time.monotonic()
    with pytest.raises(ChildTimedOut) as raised:
        run_child(SLEEPER, timeout_seconds=0.5)
    assert time.monotonic() - started < 10
    assert str(raised.value) == f"{' '.join(SLEEPER)} did not finish in 0.5 s"
    assert isinstance(raised.value, subprocess.SubprocessError)


def test_a_long_limit_writes_a_waiting_line_and_a_short_one_does_not() -> None:
    sink = io.StringIO()
    with ProgressStream(sink, no_run_log()).active():
        run_child((sys.executable, "-c", "pass"), timeout_seconds=30.0, waiting_for="a stand-in child")
        run_child((sys.executable, "-c", "pass"), timeout_seconds=5.0, waiting_for="a short child")
    assert sink.getvalue() == waiting_line("a stand-in child", 30.0) + "\n"
    assert waiting_line("a stand-in child", 30.0) == "waiting for a stand-in child (up to 30 s)"


def _git_site(tmp_path: Path) -> Path:
    site = tmp_path / "project"
    site.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=str(site), check=True, capture_output=True)
    return site


def test_a_project_step_whose_git_child_times_out_is_failed_with_cause_and_action_and_the_run_ends(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    site = _git_site(tmp_path)

    # The project wiring's git query is a stand-in that sleeps past the limit; the branch diagnosis's
    # git keeps its own binding of the runner and answers normally.
    def sleeping_git(command: object, *, timeout_seconds: float, **options: object) -> object:
        return run_child(SLEEPER, timeout_seconds=0.5)

    monkeypatch.setattr(project_wiring, "run_child", sleeping_git)
    sink = io.StringIO()
    started = time.monotonic()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert time.monotonic() - started < 30, text
    assert code == 1, text
    errors = sections_of(text).split(ERRORS_TITLE, 1)[1].splitlines()
    failed = f"[failed] {project_wiring.MARKER_UNTRACKED_STEP} failed"
    index = next(i for i, line in enumerate(errors) if line.startswith(failed))
    cause, action = errors[index + 1].strip(), errors[index + 2].strip()
    assert cause == f"cause: {' '.join(SLEEPER)} did not finish in 0.5 s", errors
    assert action.startswith(f"action: run `{' '.join(SLEEPER)}` by hand to see what it waits for"), errors
    assert "[failed] branch diagnosis" not in text, text
    assert "[created] CLAUDE.md" in text  # the other steps still ran
    assert text.splitlines()[-1].startswith(SUMMARY_HEAD) and "· exit 1 ·" in text.splitlines()[-1]


def test_a_branch_diagnosis_git_timeout_warns_with_the_command_as_cause_and_running_it_by_hand_as_action(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """the branch diagnosis's git timeout is the design's undetermined WARNING with a cause line and an
    action line, the exit code is unchanged (0) and the store and the bridges still stand."""
    site = _git_site(tmp_path)
    monkeypatch.setattr(branch_diagnosis, "GIT_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(branch_diagnosis, "_command", lambda arguments: SLEEPER)
    sink = io.StringIO()
    started = time.monotonic()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert time.monotonic() - started < 30, text  # one timed-out query ends the diagnosis; the rest are not run
    assert code == 0, text
    assert "[failed]" not in text, text
    errors = sections_of(text).split(ERRORS_TITLE, 1)[1].splitlines()
    index = next(i for i, line in enumerate(errors) if "could not be checked" in line)
    assert errors[index].startswith(MARK_WARNING), errors
    cause, action = errors[index + 1].strip(), errors[index + 2].strip()
    assert cause == f"cause: {' '.join(SLEEPER)} did not finish in 0.5 s", errors
    assert action.startswith(f"action: run `{' '.join(SLEEPER)}` in {site} by hand to see what it waits for"), errors
    assert (site / STORE_DIRECTORY_NAME).is_dir(), text
    assert (site / "CLAUDE.md").is_file() and (site / "AGENTS.md").is_file(), text
    assert text.splitlines()[-1].startswith(SUMMARY_HEAD) and "· exit 0 ·" in text.splitlines()[-1]


def test_a_text_child_is_read_as_utf8_with_lf_on_every_platform() -> None:
    """The installer's children promise UTF-8; the locale's code page is not used."""
    child = (sys.executable, "-c", "import sys; sys.stdout.buffer.write('한글 경로\\r\\n둘째\\r\\n'.encode('utf-8'))")
    assert run_child(child, timeout_seconds=10.0).stdout == "한글 경로\n둘째\n"


def test_a_text_child_that_is_not_utf8_raises_instead_of_guessing() -> None:
    child = (sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'caf\\xe9')")
    with pytest.raises(UnicodeDecodeError):
        run_child(child, timeout_seconds=10.0)
    assert run_child(child, timeout_seconds=10.0, text=False).stdout == b"caf\xe9"


def test_a_successful_childs_undecodable_stderr_is_one_hex_warning_and_reads_empty(
        caplog: pytest.LogCaptureFixture) -> None:
    """no step judges by the stderr of a successful exit, so it does not change the answer."""
    child = (sys.executable, "-c",
             "import sys; sys.stdout.buffer.write(b'answer\\n'); sys.stderr.buffer.write(b'warning: caf\\xe9\\n')")
    with caplog.at_level("WARNING", logger="lninstallbase.child_process"):
        done = run_child(child, timeout_seconds=10.0)
    assert (done.returncode, done.stdout, done.stderr) == (0, "answer\n", "")
    warnings = [record.getMessage() for record in caplog.records]
    assert len(warnings) == 1 and "why=stderr_undecodable" in warnings[0], warnings
    assert "63 61 66 e9 0a" in warnings[0] and "�" not in warnings[0] and "café" not in warnings[0], warnings


def test_a_failed_childs_undecodable_stderr_still_raises() -> None:
    child = (sys.executable, "-c", "import sys; sys.stderr.buffer.write(b'fatal: caf\\xe9'); sys.exit(1)")
    with pytest.raises(UnicodeDecodeError):
        run_child(child, timeout_seconds=10.0)


def test_a_branch_diagnosis_git_answer_that_is_not_utf8_is_an_undetermined_warning_without_a_failure_exit(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """the diagnosis does not judge by an undecodable git answer, and fails nothing."""
    site = _git_site(tmp_path)
    failing = (sys.executable, "-c", "import sys; sys.stderr.buffer.write(b'fatal: caf\\xe9'); sys.exit(128)")
    monkeypatch.setattr(branch_diagnosis, "_command", lambda arguments: failing)
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert code == 0, text
    assert "[failed]" not in text, text
    errors = sections_of(text).split(ERRORS_TITLE, 1)[1].splitlines()
    index = next(i for i, line in enumerate(errors) if "could not be checked" in line)
    assert errors[index].startswith(MARK_WARNING), errors
    assert "not UTF-8" in "\n".join(errors[index:index + 3]), errors
    assert (site / STORE_DIRECTORY_NAME).is_dir(), text
