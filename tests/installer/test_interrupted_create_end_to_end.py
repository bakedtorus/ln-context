"""the accepted cost of the design, loud end to end, and its doc.

과녁:
1) a Ctrl-C right after the exclusive create, through the whole ``project --use-store`` command: KeyboardInterrupt
   goes up, the run's output names the step it was cut at, the error line names the empty ``.ln_context``, and
   discovery halts on it with redirect_unresolved;
2) a rerun of the same ``--use-store`` command over that very file (made by the interrupted run, not by hand) refuses
   with exit 1, names the file, and leaves it as it is;
3) ``_write_redirect``'s doc says that no signal is held off around the create (the doc is the text a
   reader of the caller meets).
"""

from __future__ import annotations

import io
import logging
import os
import signal
from pathlib import Path

from typing import Iterator

import pytest

from lninstaller import cli
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.project_wiring import _write_redirect
from lninstallbase.installer_names import USE_STORE
from lncontext.store.store_discovery import ABSENT_REDIRECT_UNRESOLVED, STORE_DIRECTORY_NAME, discover_store
from lnportableio import exclusive_file

@pytest.fixture(autouse=True)
def _sigint_raises_keyboard_interrupt() -> Iterator[None]:
    """These cases send a real SIGINT and expect KeyboardInterrupt: Python's default handler is put in place for
    the case and the one found is put back, whatever an earlier test in the run left there."""
    found = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    if found is not None:
        signal.signal(signal.SIGINT, found)


def _run(tmp_path: Path, cwd: Path, *words: str) -> tuple:
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB, *words], sink=sink, cwd=cwd, run_log_directory=tmp_path / "logs")
    return code, sink.getvalue()


def _interrupted_use_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                           caplog: pytest.LogCaptureFixture) -> tuple:
    code, text = _run(tmp_path, _made(tmp_path / "a"))
    assert code == 0, text
    root = _made(tmp_path / "b")
    real_open = exclusive_file.open_binary_descriptor
    made: list = []

    def signalled_once(path: Path, flags: int, mode: int = 0o600) -> int:
        made.append(real_open(path, flags, mode))  # the exclusive create has happened here
        signal.raise_signal(signal.SIGINT)
        return made[-1]

    monkeypatch.setattr(exclusive_file, "open_binary_descriptor", signalled_once)
    sink = io.StringIO()
    with caplog.at_level(logging.ERROR):
        with pytest.raises(KeyboardInterrupt):
            cli.main([PROJECT_VERB, USE_STORE, "../a"], sink=sink, cwd=root, run_log_directory=tmp_path / "logs")
    for descriptor in made:
        os.close(descriptor)
    monkeypatch.undo()
    return root, root / STORE_DIRECTORY_NAME, sink.getvalue()


def _made(path: Path) -> Path:
    path.mkdir()
    return path


def test_an_interrupted_use_store_names_the_step_and_the_empty_file_and_discovery_halts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    root, site, text = _interrupted_use_store(tmp_path, monkeypatch, caplog)

    assert site.read_bytes() == b""
    assert "interrupted at" in text and "KeyboardInterrupt" in text, text
    assert any("why=exclusive_create_interrupted" in r.getMessage() and str(site) in r.getMessage()
               for r in caplog.records), [r.getMessage() for r in caplog.records]
    resolution = discover_store(root)
    assert not resolution.found() and resolution.absence_reason == ABSENT_REDIRECT_UNRESOLVED, resolution.statement()


def test_a_rerun_over_the_file_the_interrupt_left_refuses_and_names_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    root, site, _ = _interrupted_use_store(tmp_path, monkeypatch, caplog)

    code, text = _run(tmp_path, root, USE_STORE, "../a")

    assert code == 1, text
    assert site.read_bytes() == b"", text
    assert str(site) in text, text


def test_the_redirect_write_doc_no_longer_describes_a_signal_deferral() -> None:
    doc = _write_redirect.__doc__ or ""
    assert "미루기" not in doc, doc
