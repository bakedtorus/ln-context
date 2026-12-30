"""The installer runs three other commands on their behalf, with the same arguments.

``stages``, ``restore`` and ``recovery`` hand the remaining arguments to that command's ``main`` and end with
its exit code; the command's own output reaches the installer's sink. A delegation runs no step and writes no run log,
and the installer skeleton (:mod:`lninstallbase`) imports none of them.
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import List, Optional, Sequence, TextIO

import pytest

from lninstaller import cli

REPOSITORY = Path(__file__).resolve().parents[2]


def _run(argv: list[str], tmp_path: Path) -> tuple[int, str]:
    sink = io.StringIO()
    code = cli.main(argv, sink=sink, home=tmp_path / "home", cwd=tmp_path, run_log_directory=tmp_path / "logs")
    return code, sink.getvalue()


class _Recorder:
    def __init__(self, code: int) -> None:
        self.code = code
        self.calls: List[List[str]] = []

    def __call__(self, argv: Optional[Sequence[str]] = None, sink: Optional[TextIO] = None, **_: object) -> int:
        self.calls.append(list(argv or []))
        assert sink is not None
        sink.write("from the delegated command\n")
        return self.code


@pytest.mark.parametrize("verb, module, expected_argv", [
    ("stages", "lncontextservice.stage_definition_cli", ["preview", "--x"]),
    ("restore", "lncontext.archive.cli", ["import", "preview", "--x"]),
    ("recovery", "lncontext.recovery.cli", ["preview", "--x"]),
])
def test_a_delegated_verb_passes_its_arguments_and_returns_the_exit_code(
    verb: str, module: str, expected_argv: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib

    recorder = _Recorder(7)
    monkeypatch.setattr(importlib.import_module(module), "main", recorder)
    code, out = _run([verb, "preview", "--x"], tmp_path)
    assert code == 7
    assert recorder.calls == [expected_argv]
    assert out == "from the delegated command\n"
    assert not (tmp_path / "logs").exists()


def test_the_installer_skeleton_imports_none_of_the_delegated_commands() -> None:
    targets = ("lncontextservice", "lncontext.archive", "lncontext.recovery")
    for path in sorted((REPOSITORY / "src" / "lninstallbase").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for target in targets:
            assert not re.search(rf"^\s*(from|import)\s+{re.escape(target)}\b", text, re.MULTILINE), (path, target)
