"""the withdrawal of a ``--use-store`` redirect at boundaries the change's tests miss.

과녁):
1) discovery raising after the write: the redirect this run wrote is removed and the [failed] output says so, and the
   rerun once discovery works again exits 0.
2) a ``.ln_context`` file that someone else put in place between the judgement and the write is not written by this run,
   so this run does not remove it («그 실행이 새로 쓴 redirect file을 지워 … 실행 전부터 있던 file은 어느 경우에도
   지우지 않는다»).
3) a redirect written from a site reached through a symbolic link is relative to the canonical site, and discovery from
   both the link and the real place reaches the same store.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from environment_plugin import skip_unless
from lninstaller import cli
from lncontextservice.installer import project_layer
from lninstallbase.installer_names import PROJECT_VERB
from lninstallbase.installer_names import USE_STORE
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, canonical_path, discover_store


def _run(tmp_path: Path, cwd: Path, *words: str) -> tuple:
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB, *words], sink=sink, cwd=cwd, run_log_directory=tmp_path / "logs")
    return code, sink.getvalue()


def _project_with_store(tmp_path: Path, name: str = "a") -> Path:
    project = tmp_path / name
    project.mkdir()
    code, text = _run(tmp_path, project)
    assert code == 0, text
    return project


def test_discovery_raising_after_the_write_removes_the_redirect_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project_with_store(tmp_path)
    site = tmp_path / "b"
    site.mkdir()
    real_discover = project_layer.discover_store

    def raising(root: Path) -> object:
        raise OSError("discovery broke")

    monkeypatch.setattr(project_layer, "discover_store", raising)
    code, text = _run(tmp_path, site, USE_STORE, "../a")

    assert code == 1, text
    assert not (site / STORE_DIRECTORY_NAME).exists(), text
    failed = [line for line in text.splitlines() if line.startswith("[failed]")]
    assert any("removed" in line for line in failed), text

    monkeypatch.setattr(project_layer, "discover_store", real_discover)
    code, text = _run(tmp_path, site, USE_STORE, "../a")
    assert code == 0, text


def test_a_file_this_run_did_not_write_is_not_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project_with_store(tmp_path, "a")
    _project_with_store(tmp_path, "other")
    site = tmp_path / "b"
    site.mkdir()
    foreign = "store: ../other/.ln_context\n"
    real_judge = project_layer.judge_use_store

    def judge_then_someone_else_writes(root: Path, given: str) -> object:
        verdict = real_judge(root, given)
        # Between the judgement («nothing stands here, write») and the write, another actor puts its own redirect.
        (root / STORE_DIRECTORY_NAME).write_text(foreign, encoding="utf-8")
        return verdict

    monkeypatch.setattr(project_layer, "judge_use_store", judge_then_someone_else_writes)
    code, text = _run(tmp_path, site, USE_STORE, "../a")

    assert code == 1, text
    placed = site / STORE_DIRECTORY_NAME
    assert placed.is_file(), "a redirect file this run did not write was removed:\n" + text
    assert placed.read_text(encoding="utf-8") == foreign


def test_a_redirect_written_through_a_link_resolves_from_both_places(tmp_path: Path) -> None:
    store = _project_with_store(tmp_path, "a")
    real = tmp_path / "deep" / "er" / "b"
    real.mkdir(parents=True)
    link = tmp_path / "b_link"
    skip_unless("symlink_privilege", reason="the project command run from a directory reached by a link")
    link.symlink_to(real, target_is_directory=True)

    code, text = _run(tmp_path, link, USE_STORE, str(store))

    assert code == 0, text
    expected = canonical_path(store / STORE_DIRECTORY_NAME)
    assert (real / STORE_DIRECTORY_NAME).read_text(encoding="utf-8") == "store: ../../../a/.ln_context\n"
    for place in (link, real):
        resolved = discover_store(place)
        assert resolved.directory is not None and Path(resolved.directory) == expected, resolved.statement()
