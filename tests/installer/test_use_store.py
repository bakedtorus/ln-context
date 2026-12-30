"""The project command and redirect files — throwaway directories only.

* a site whose ``.ln_context`` is a redirect file to a store is a store site: nothing is created there, the store step
  says where it points, and no ignore rules are written;
* ``--use-store <path>`` writes the redirect with a path relative to the site, discovery follows it, and a second run
  changes nothing;
* it writes nothing over a ``.ln_context`` that already stands, nor for a path that holds no store, and it cannot be
  combined with another word;
* in a worktree it counts as the person saying where the record lives.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

from lninstaller import cli
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.use_store import judge_use_store
from lninstallbase.installer_names import USE_MAIN_STORE, USE_STORE
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, discover_store


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *arguments], cwd=str(root), check=True,
                   capture_output=True, text=True, encoding="utf-8")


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


def test_use_store_writes_a_relative_redirect_that_discovery_follows(tmp_path: Path) -> None:
    store = _project_with_store(tmp_path)
    site = tmp_path / "b"
    site.mkdir()

    code, text = _run(tmp_path, site, USE_STORE, "../a")

    assert code == 0, text
    assert (site / STORE_DIRECTORY_NAME).read_text(encoding="utf-8") == "store: ../a/.ln_context\n"
    assert discover_store(site).directory == str((store / STORE_DIRECTORY_NAME).resolve())
    assert "a redirect file — to" in text


def test_a_second_run_changes_nothing(tmp_path: Path) -> None:
    _project_with_store(tmp_path)
    site = tmp_path / "b"
    site.mkdir()
    assert _run(tmp_path, site, USE_STORE, str(tmp_path / "a" / STORE_DIRECTORY_NAME))[0] == 0
    before = (site / STORE_DIRECTORY_NAME).read_bytes()

    code, text = _run(tmp_path, site, USE_STORE, "../a")

    assert code == 0, text
    assert (site / STORE_DIRECTORY_NAME).read_bytes() == before
    assert "Nothing changed" in text


def test_a_redirect_site_is_a_store_site_without_ignore_rules(tmp_path: Path) -> None:
    _project_with_store(tmp_path)
    site = tmp_path / "b"
    site.mkdir()
    (site / STORE_DIRECTORY_NAME).write_text("store: ../a/.ln_context\n", encoding="utf-8")

    code, text = _run(tmp_path, site)

    assert code == 0, text
    assert (site / STORE_DIRECTORY_NAME).is_file()
    assert "not written — .ln_context is a redirect file" in text


def test_nothing_is_written_over_a_store_that_stands_here(tmp_path: Path) -> None:
    _project_with_store(tmp_path)
    site = _project_with_store(tmp_path, "b")

    code, text = _run(tmp_path, site, USE_STORE, "../a")

    assert code == 1, text
    assert (site / STORE_DIRECTORY_NAME).is_dir()
    assert "[failed] use-store choice" in text


def test_a_path_that_holds_no_store_writes_nothing(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    site = tmp_path / "b"
    site.mkdir()

    code, text = _run(tmp_path, site, USE_STORE, "../empty")

    assert code == 1, text
    assert not (site / STORE_DIRECTORY_NAME).exists()


def test_use_store_cannot_be_combined_with_another_word(tmp_path: Path) -> None:
    site = tmp_path / "b"
    site.mkdir()
    assert _run(tmp_path, site, USE_STORE, "../a", USE_MAIN_STORE)[0] == 2
    assert _run(tmp_path, site, USE_STORE)[0] == 2
    assert not (site / STORE_DIRECTORY_NAME).exists()


def test_a_store_naming_this_site_itself_is_refused(tmp_path: Path) -> None:
    site = _project_with_store(tmp_path, "b")
    assert judge_use_store(site, ".").refusal is not None


def test_use_store_in_a_worktree_says_where_its_record_lives(tmp_path: Path) -> None:
    other = _project_with_store(tmp_path, "other")
    main = tmp_path / "repo"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", "-b", "side", str(side))

    unstated, text = _run(tmp_path, side)
    assert unstated == 2 and USE_STORE in text

    code, text = _run(tmp_path, side, USE_STORE, str(other))
    assert code == 0, text
    assert discover_store(side).directory == str((other / STORE_DIRECTORY_NAME).resolve())
