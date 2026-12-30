"""Environment separation of the test tree holds.

Three counts from :mod:`environment_gate_count`:

* no skip judges the platform by hand — a test that holds only somewhere says so with
  ``@pytest.mark.environment(<name>…, reason=…)`` or ``environment_plugin.skip_unless``;
* every marker and ``skip_unless`` names known requirements and gives a reason;
* one-sided names (POSIX or Windows only, the fixed ``/tmp``, POSIX permission bits, symbolic links) used with no
  marker, ``skip_unless`` or platform branch over them are exactly :data:`MIGRATION_PENDING`. That table is part of
  the Windows problem list of the design's second step: each entry is either fixed to run on every platform
  (through the product's platform doors) or marked as holding on one side by design, and its count lowered here.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from environment_gate_count import counts, hand_written_skips, malformed_requirements, unguarded_platform_uses

TESTS = Path(__file__).resolve().parent

MIGRATION_PENDING: dict = {}


def test_no_skip_judges_the_platform_by_hand() -> None:
    found = hand_written_skips(TESTS)
    assert not found, "\n".join(
        f"{name}:{line} {kind} — use @pytest.mark.environment(...) or skip_unless(...)"
        for name, findings in sorted(found.items()) for line, kind in findings)


def test_every_environment_requirement_names_known_requirements_and_a_reason() -> None:
    found = malformed_requirements(TESTS)
    assert not found, "\n".join(
        f"{name}:{line} {problem}" for name, findings in sorted(found.items()) for line, problem in findings)


def test_one_sided_names_without_a_guard_are_the_pending_list() -> None:
    found = unguarded_platform_uses(TESTS)
    now = counts(found)
    grown = {name: (MIGRATION_PENDING.get(name, 0), count) for name, count in now.items()
             if count > MIGRATION_PENDING.get(name, 0)}
    shrunk = {name: (count, now.get(name, 0)) for name, count in MIGRATION_PENDING.items()
              if now.get(name, 0) < count}
    lines = [f"{name}: {was} -> {is_} — {', '.join(f'{line} {kind}' for line, kind in found[name])}"
             for name, (was, is_) in sorted(grown.items())]
    lines += [f"{name}: {was} -> {is_} — lower MIGRATION_PENDING" for name, (was, is_) in sorted(shrunk.items())]
    assert not lines, "\n".join(lines)


def test_the_counts_catch_each_form_and_leave_guarded_uses_alone(tmp_path: Path) -> None:
    (tmp_path / "test_bad.py").write_text(textwrap.dedent('''
        """os.geteuid and /tmp named in a doc are not uses."""
        import os
        import socket
        import sys

        import msvcrt
        import pytest

        pytest.importorskip("pty")

        @pytest.mark.skipif(os.name != "posix", reason="by hand")
        def test_by_hand():
            if sys.platform == "win32":
                pytest.skip("by hand too")
            os.geteuid()
            socket.socket(socket.AF_UNIX)
            open("/tmp/x")

        @pytest.mark.environment("nowhere", reason="typo")
        def test_unknown():
            pass
    '''), encoding="utf-8")
    (tmp_path / "test_good.py").write_text(textwrap.dedent('''
        import os
        import signal
        import sys
        from pathlib import Path

        import pytest
        from environment_plugin import skip_unless

        @pytest.mark.environment("posix", reason="POSIX by design")
        def test_marked():
            os.geteuid()
            os.kill(0, signal.SIGKILL)

        def test_branched(tmp_path):
            if sys.platform != "win32":
                os.setsid()
            try:
                (tmp_path / "link").symlink_to(tmp_path)
            except OSError:
                pass

        def test_in_place(tmp_path):
            skip_unless("symlink_privilege", reason="makes a link")
            (tmp_path / "link").symlink_to(tmp_path)
    '''), encoding="utf-8")
    assert [kind for _, kind in hand_written_skips(tmp_path)["test_bad.py"]] == [
        "importorskip", "skipif on the platform", "pytest.skip under a platform branch"]
    assert sorted(kind for _, kind in unguarded_platform_uses(tmp_path)["test_bad.py"]) == [
        "POSIX /tmp", "POSIX os.geteuid", "POSIX socket.AF_UNIX", "Windows import msvcrt"]
    assert "test_good.py" not in unguarded_platform_uses(tmp_path)
    assert malformed_requirements(tmp_path) == {"test_bad.py": [(20, "unknown nowhere")]}
