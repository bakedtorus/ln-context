"""Fixtures of the service pattern tests: a short private root for sockets and the test service body."""

from __future__ import annotations

import shutil
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from lnservicepattern_test_service import ServiceBodyUnderTest


def _short_parent() -> str:
    # An AF_UNIX path on macOS must fit in 104 bytes; the per-user TMPDIR is already about 50.
    return tempfile.gettempdir() if sys.platform == "win32" else "/" + "tmp"


@pytest.fixture
def short_root() -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix="lnsp-", dir=_short_parent())).resolve()
    root.chmod(0o700)
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def body(tmp_path: Path) -> ServiceBodyUnderTest:
    return ServiceBodyUnderTest(tmp_path / "effects.sqlite3")
