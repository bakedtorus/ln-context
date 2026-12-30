"""Reviewer tests for the design: current behaviour, not agreed.

These pin what the review of the follow-up implementation found outside the settings.json fix:

- :meth:`InstallerLocations.is_source_checkout` caught only ``(OSError, TOMLDecodeError)``, so a
  ``pyproject.toml`` next to ``src`` that is not UTF-8 raised ``UnicodeDecodeError`` instead of answering «not a
  checkout» as the design says. 808 is restored: these three now pin the agreed behaviour — the
  declaration answers False, the project layer prints its step lines with no config words, and the global layers
  raise no ``UnicodeDecodeError`` (also on a win32 stand-in, where ``_next_layer`` reaches the judgement outside any
  layer's containment).
- ``codex_wiring._rewire`` reads the config file again after ``read_config_text``/``parse_toml_config`` passed. That
  re-read is a config read like the first: a file that is no longer UTF-8, or no longer TOML, at that read is
  reported «the config could not be read: <path> — …», nothing replaced.

Stand-ins only: throwaway HOME, project and checkout directories; Codex is a path that is never run; the resident layer
gets the refusing runner and no confirmation a test sink implies.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Tuple

import pytest

from lncontextservice.installer import codex_wiring
from lninstaller import cli
from lncontextservice.installer import global_steps as service_steps
from lninstallbase import installer_run
from lninstallbase import locations as locations_module
from lninstallbase.config_reading import CONFIG_UNREADABLE_WORDS, ConfigUnreadable
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer.wiring_intent import WiringIntent
from lninstallbase.host_places import SERVER_KEY

NOT_UTF8_DECLARATION = b'[project]\nname = "\xff"\n'
FAKE_CODEX = "/nonexistent/reviewer/codex"


def _checkout_with_declaration(root: Path, declaration: bytes) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "pyproject.toml").write_bytes(declaration)
    return root / "src"


def test_a_declaration_that_is_not_utf8_answers_not_a_checkout(tmp_path: Path) -> None:
    source_root = _checkout_with_declaration(tmp_path / "other", NOT_UTF8_DECLARATION)
    locations = InstallerLocations(sys.executable, str(source_root))
    # 808: an unreadable declaration — here not UTF-8 — answers «not a checkout».
    assert locations.is_source_checkout() is False
    assert locations.is_installed_distribution() is True
    # The neighbouring branch 808 also names — a declaration that is UTF-8 but not TOML — answers False.
    (tmp_path / "other" / "pyproject.toml").write_text("[project\n", encoding="utf-8")
    assert locations.is_source_checkout() is False


def test_the_project_layer_does_not_report_a_users_non_utf8_declaration_as_an_unreadable_config(
        tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    project = tmp_path / "project"
    _checkout_with_declaration(project, NOT_UTF8_DECLARATION)
    (project / ".git").mkdir()
    sink = io.StringIO()
    code = cli.main(["project"], sink, home=home, cwd=project, scripts=tmp_path / "scripts", environ={})
    text = sink.getvalue()
    # 808 restored: the user's declaration is «not a checkout», so the project layer runs its steps.
    assert code == 0, text
    assert CONFIG_UNREADABLE_WORDS not in text, text
    assert "UnicodeDecodeError" not in text, text
    assert [line for line in text.splitlines() if line.startswith("[")], text


def _global_run_from_a_non_utf8_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Tuple[int, str]:
    source_root = _checkout_with_declaration(tmp_path / "checkout", NOT_UTF8_DECLARATION)
    monkeypatch.setattr(InstallerLocations, "from_runtime",
                        classmethod(lambda _cls: InstallerLocations(sys.executable, str(source_root))))
    monkeypatch.setattr(service_steps, "find_executable", lambda _explicit: None)
    home = tmp_path / "home"
    home.mkdir()
    sink = io.StringIO()
    code = cli.main([], sink, home=home, scripts=tmp_path / "scripts", environ={}, platform="darwin")
    return code, sink.getvalue()


def test_a_global_run_from_a_checkout_whose_declaration_is_not_utf8_fails_no_layer_with_unicode_decode_error(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _code, text = _global_run_from_a_non_utf8_checkout(tmp_path, monkeypatch)
    failed = [line for line in text.splitlines() if line.startswith("[failed]")]
    assert not any("UnicodeDecodeError" in line for line in failed), failed
    assert "UnicodeDecodeError" not in text, text


def test_on_windows_the_next_layer_paragraph_of_a_non_utf8_checkout_is_printed_not_raised(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # _next_layer → project_command → _prefix judges the checkout outside any layer's _contained, and only on win32;
    # a win32 stand-in for the locations module's sys reaches that branch on this machine.
    monkeypatch.setattr(locations_module, "sys", SimpleNamespace(platform="win32", executable=sys.executable))
    code, text = _global_run_from_a_non_utf8_checkout(tmp_path, monkeypatch)
    assert isinstance(code, int)
    # The installed-distribution form of the Windows command: the checkout judgement answered «not a checkout».
    assert f"'-m' '{locations_module.INSTALLER_MODULE}' project" in text, text
    assert "UnicodeDecodeError" not in text, text


def _rewire_after_the_file_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, on_disk: bytes) -> Path:
    config = tmp_path / "codex" / "config.toml"
    config.parent.mkdir()
    config.write_bytes(on_disk)
    # The first read (read_config_text) saw a UTF-8 file with our entry; the file changed before _rewire read it.
    seen = f'[mcp_servers."{SERVER_KEY}"]\ncommand = "python3"\n'
    monkeypatch.setattr(codex_wiring, "read_config_text", lambda _path: seen)
    return config


def test_a_config_that_stops_being_utf8_before_the_rewire_read_is_reported_as_an_unreadable_config(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    on_disk = b'[mcp_servers."ln-context"]\ncommand = "\xff"\n'
    config = _rewire_after_the_file_changed(tmp_path, monkeypatch, on_disk)
    intent = WiringIntent(InstallerLocations(sys.executable, str(tmp_path / "src")))
    # The rewire re-read is a config read like the first.
    with pytest.raises(ConfigUnreadable):
        codex_wiring.install_codex(config, intent, FAKE_CODEX, rewire=True)
    outcome = installer_run.contained(codex_wiring.WHERE,
                             lambda: codex_wiring.install_codex(config, intent, FAKE_CODEX, rewire=True))
    rendered: Tuple[str, ...] = tuple(outcome.lines())
    assert outcome.failed
    assert any(f"{CONFIG_UNREADABLE_WORDS}: {config} — 'utf-8' codec can't decode" in line for line in rendered), \
        rendered
    assert not any("UnicodeDecodeError" in line for line in rendered), rendered
    assert config.read_bytes() == on_disk
    assert not list(config.parent.glob("*.bak-rewire-*"))


def test_a_config_that_stops_being_toml_before_the_rewire_read_is_reported_as_an_unreadable_config(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    on_disk = b'[mcp_servers."ln-context"\ncommand = "python3"\n'
    config = _rewire_after_the_file_changed(tmp_path, monkeypatch, on_disk)
    intent = WiringIntent(InstallerLocations(sys.executable, str(tmp_path / "src")))
    outcome = installer_run.contained(codex_wiring.WHERE,
                             lambda: codex_wiring.install_codex(config, intent, FAKE_CODEX, rewire=True))
    rendered: Tuple[str, ...] = tuple(outcome.lines())
    assert outcome.failed
    assert any(f"{CONFIG_UNREADABLE_WORDS}: {config} — " in line for line in rendered), rendered
    assert not any("TOMLDecodeError" in line for line in rendered), rendered
    assert config.read_bytes() == on_disk
