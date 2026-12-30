"""Text I/O in the tests names its encoding.

The src gate (:mod:`test_portable_io_gate`) sends every text call through ``lnportableio``. The tests may open text
directly, but a read, write or text child output without an encoding takes the platform's locale encoding, so a
test passes on macOS and reads cp1252 on Windows. The count (:func:`portable_io_gate_count.encodingless_text_calls`)
is those calls per tests file. There are none. A
test helper that needs text reads it with ``encoding="utf-8"`` or with ``lnportableio``'s ``text_file`` and
``child_output``.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from portable_io_gate_count import encodingless_text_calls

TESTS = Path(__file__).resolve().parent


def test_no_text_io_in_the_tests_leaves_its_encoding_out() -> None:
    found = encodingless_text_calls(TESTS)
    assert not found, "\n".join(f"{name}: name the encoding: {calls}" for name, calls in sorted(found.items()))


def test_the_count_catches_each_form_and_leaves_named_encodings_and_bytes_alone(tmp_path: Path) -> None:
    (tmp_path / "test_bad.py").write_text(textwrap.dedent('''
        """path.read_text() named in a doc is not a call."""
        import os
        import subprocess

        def run(path):
            path.read_text()
            path.write_text("x")
            open(path)
            open(path, "w")
            path.open("a")
            os.fdopen(3, "w")
            subprocess.run(["x"], text=True)
            subprocess.Popen(["x"], universal_newlines=True)
            path.read_text(encoding="utf-8")
            path.read_text("utf-8")
            path.write_text("x", encoding="utf-8")
            path.write_text("x", "utf-8")
            open(path, encoding="utf-8")
            open(path, "w", -1, "utf-8")
            path.open("a", encoding="utf-8")
            os.fdopen(3, "w", encoding="utf-8")
            subprocess.run(["x"], text=True, encoding="utf-8")
            subprocess.run(["x"], encoding="utf-8")
            subprocess.run(["x"], capture_output=True)
            open(path, "rb")
            path.open("wb")
            path.read_bytes()
            store.open(path)
    '''), encoding="utf-8")
    found = encodingless_text_calls(tmp_path)
    assert list(found) == ["test_bad.py"]
    assert [kind for _, kind in found["test_bad.py"]] == [
        ".read_text (no encoding)", ".write_text (no encoding)", "open (no encoding)", "open (no encoding)",
        ".open (no encoding)", "os.fdopen (no encoding)", "subprocess.run (text, no encoding)",
        "subprocess.Popen (text, no encoding)"]
