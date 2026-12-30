"""All recovery candidates are checked before any are moved or removed."""
import os
from pathlib import Path

import pytest

from environment_plugin import skip_unless
from lncontext.archive.publication import backup_file_names, recover_previous


@pytest.mark.parametrize("present", [False, True])
@pytest.mark.parametrize("bad_kind", ["file", "directory", "link", "inner_link", "incoming"])
def test_bad_candidate_preserves_every_candidate(tmp_path: Path, present: bool, bad_kind: str) -> None:
    target = tmp_path / "backup"
    if present:
        target.mkdir()
        (target / "manifest.json").write_text("old", encoding="utf-8")
    good = tmp_path / "backup.previous-good"
    good.mkdir()
    (good / "manifest.json").write_text("good", encoding="utf-8")
    bad = tmp_path / ("backup.incoming-bad" if bad_kind == "incoming" else "backup.previous-bad")
    if bad_kind == "link":
        skip_unless("symlink_privilege", reason="plants a symbolic link")
        bad.symlink_to(tmp_path / "absent")
    elif bad_kind == "file":
        bad.write_text("keep", encoding="utf-8")
    else:
        bad.mkdir()
        entry = bad / "notes.txt"
        if bad_kind == "directory":
            entry.mkdir()
        elif bad_kind == "inner_link":
            skip_unless("symlink_privilege", reason="plants a symbolic link")
            (bad / "manifest.json").symlink_to(tmp_path / "absent")
        else:
            entry.write_text("keep", encoding="utf-8")
    # The candidate's own time; Windows utime cannot leave a link unfollowed, and there a link keeps its own
    # time.
    if os.utime in os.supports_follow_symlinks:
        os.utime(bad, (1, 1), follow_symlinks=False)
    elif not bad.is_symlink():
        os.utime(bad, (1, 1))
    with pytest.raises(OSError):
        recover_previous(target, backup_file_names(), stale_before=2)
    assert target.exists() == present
    assert (good / "manifest.json").read_text(encoding="utf-8") == "good"
    assert bad.exists() or bad.is_symlink()


def test_literal_name_and_partial_incoming_cleanup(tmp_path: Path) -> None:
    target = tmp_path / "backup[1]"
    previous = tmp_path / "backup[1].previous-good"
    previous.mkdir()
    (previous / "manifest.json").write_text("old", encoding="utf-8")
    unrelated = tmp_path / "backup1.previous-personal"
    unrelated.mkdir()
    (unrelated / "notes.txt").write_text("keep", encoding="utf-8")
    incoming = tmp_path / "backup[1].incoming-old"
    incoming.mkdir()
    (incoming / "item_revision.jsonl").write_text("partial", encoding="utf-8")
    os.utime(incoming, (1, 1))
    recover_previous(target, backup_file_names(), stale_before=2)
    assert (target / "manifest.json").read_text(encoding="utf-8") == "old"
    assert (unrelated / "notes.txt").read_text(encoding="utf-8") == "keep"
    assert not previous.exists() and not incoming.exists()


def test_unreadable_candidate_prevents_partial_cleanup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "backup"
    candidates = [tmp_path / f"backup.previous-{i}" for i in range(2)]
    for path in candidates:
        path.mkdir()
        (path / "manifest.json").write_text("keep", encoding="utf-8")
    iterdir = Path.iterdir

    def unreadable(self: Path):
        if self == candidates[1]:
            raise PermissionError("injected unreadable backup")
        return iterdir(self)

    monkeypatch.setattr(Path, "iterdir", unreadable)
    with pytest.raises(PermissionError):
        recover_previous(target, backup_file_names())
    assert not target.exists()
    assert all((p / "manifest.json").read_text(encoding="utf-8") == "keep" for p in candidates)
