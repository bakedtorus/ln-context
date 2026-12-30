"""an interrupt inside the create call, after the exclusive create.

과녁):
1) a Ctrl-C that lands right after the exclusive create, before the descriptor is held, cannot tell whether the file
   was made. The signal deferral that once held it off is gone (Python does not make that
   guarantee), so this case now pins the accepted cost of the design: ``KeyboardInterrupt`` goes up, the empty
   ``.ln_context`` stays, an error line names it, and discovery halts on it loudly instead of opening another store.
2) the guard any withdrawal of that window must keep: an interrupt that arrives before the create, while a file that
   was there before the run stands at the site, leaves that file as it was (a file that was there before the
   run is never removed).
"""

from __future__ import annotations

import logging
import os
import signal
from pathlib import Path

from typing import Iterator

import pytest

from lncontextservice.installer.project_wiring import _write_redirect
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


def _sites(tmp_path: Path) -> tuple:
    target = tmp_path / "a" / STORE_DIRECTORY_NAME
    target.mkdir(parents=True)
    site = tmp_path / "b" / STORE_DIRECTORY_NAME
    site.parent.mkdir()
    return site, target


def test_a_sigint_right_after_the_create_leaves_an_empty_redirect_that_halts_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    site, target = _sites(tmp_path)
    real_open = exclusive_file.open_binary_descriptor
    made: list = []

    def signalled_once(path: Path, flags: int, mode: int = 0o600) -> int:
        made.append(real_open(path, flags, mode))  # the exclusive create has happened at this point
        signal.raise_signal(signal.SIGINT)
        return made[-1]

    monkeypatch.setattr(exclusive_file, "open_binary_descriptor", signalled_once)

    with caplog.at_level(logging.ERROR, logger=exclusive_file.__name__):
        with pytest.raises(KeyboardInterrupt):
            _write_redirect(site, target)
    os.close(made[0])

    assert site.read_bytes() == b""
    assert any("why=exclusive_create_interrupted" in r.getMessage() and str(site) in r.getMessage()
               for r in caplog.records)
    resolution = discover_store(site.parent)
    assert not resolution.found() and resolution.absence_reason == ABSENT_REDIRECT_UNRESOLVED, resolution.statement()


def test_an_interrupt_before_the_create_leaves_a_file_that_was_there_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site, target = _sites(tmp_path)
    site.write_bytes(b"someone else's file\n")

    def interrupted_before(path: Path, flags: int, mode: int = 0o600) -> int:
        raise KeyboardInterrupt  # the signal lands before the create is tried

    monkeypatch.setattr(exclusive_file, "open_binary_descriptor", interrupted_before)

    with pytest.raises(KeyboardInterrupt):
        _write_redirect(site, target)

    assert site.read_bytes() == b"someone else's file\n"
