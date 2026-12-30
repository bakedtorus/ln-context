"""Platform file I/O in src goes through lnportableio.

The count (:mod:`portable_io_gate_count`) is the direct calls in each src file outside ``lnportableio``. The third
batch moved the last of them, so the count must be empty: a new direct call fails here with its file,
line and kind — write it with ``lnportableio`` instead.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from portable_io_gate_count import direct_io_calls

SRC = Path(__file__).resolve().parents[1] / "src"


def test_no_direct_platform_io_is_left_in_src() -> None:
    calls = direct_io_calls(SRC)
    assert not calls, "\n".join(
        f"{name}: {line} {kind} — use lnportableio" for name, found in sorted(calls.items()) for line, kind in found)


def test_the_count_catches_each_kind_and_skips_binary_and_the_package(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "bad.py").write_text(textwrap.dedent('''
        """os.open and open(path, "w") named in a doc are not calls."""
        import os
        import subprocess
        from pathlib import Path

        def run(path: Path) -> None:
            os.open(path, os.O_RDWR)
            open(path, "w")
            open(path)
            path.open("a")
            os.fdopen(3, "w")
            path.write_text("x")
            path.read_text()
            subprocess.run(["x"], text=True)
            subprocess.Popen(["x"], encoding="utf-8")
            path.open(encoding="utf-8")
            open(path, "rb")
            path.open("wb")
            os.fdopen(3, "rb")
            os.fdopen(3, "wb" if path else "rb")
            store.open(path)
            stream.open("a title")
            ServiceAssembly.open(path, transport)
            path.read_bytes()
            subprocess.run(["x"], capture_output=True)
    '''), encoding="utf-8")
    (tmp_path / "lnportableio").mkdir()
    (tmp_path / "lnportableio" / "text_file.py").write_text("open('x', 'w')\n", encoding="utf-8")
    calls = direct_io_calls(tmp_path)
    assert list(calls) == ["pkg/bad.py"]
    assert [kind for _, kind in calls["pkg/bad.py"]] == [
        "os.open", "open (text mode)", "open (text mode)", ".open (text mode)", "os.fdopen (text mode)",
        ".write_text", ".read_text", "subprocess.run (text)", "subprocess.Popen (text)", ".open (text mode)"]
