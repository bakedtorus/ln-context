"""lnprofilehome.profile_place — where the profile home of this edition stands.

Given the same environment and home directory the place selection picks the root ln-context's selection picks. The
root and its archive stand under ``oss``, apart from every other edition's profile home, and nothing outside that
place is read or changed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lncontextservice.access.profile_selector import select_profile_home
from lnprofilehome.environment_descriptor import EnvironmentProbe
from lnprofilehome.profile_place import (
    ENV_PROFILE_HOME,
    profiles_archive_root,
    profiles_root,
    select_place,
    stands_under_profiles_root,
)


def _probe(environ: dict[str, str]) -> EnvironmentProbe:
    return EnvironmentProbe(environ)


def test_the_place_and_ln_context_choose_one_root(tmp_path: Path) -> None:
    environ: dict[str, str] = {}
    place = select_place(environ, tmp_path, _probe(environ))
    selection = select_profile_home(environ, tmp_path, _probe(environ))

    assert not place.explicit and not selection.explicit
    assert place.root == selection.home.root()
    assert place.root.parent == profiles_root(tmp_path)
    assert place.key() == selection.key()
    assert place.diagnostic_lines() == selection.diagnostic_lines()


def test_an_explicit_path_is_the_root_for_both(tmp_path: Path) -> None:
    environ = {ENV_PROFILE_HOME: str(tmp_path / "chosen")}

    assert select_place(environ, tmp_path).root == tmp_path / "chosen"
    assert select_profile_home(environ, tmp_path).home.root() == tmp_path / "chosen"


def test_the_profiles_and_their_archive_stand_under_oss(tmp_path: Path) -> None:
    assert profiles_root(tmp_path) == tmp_path / ".ln-context-profiles" / "oss" / "v1"
    assert profiles_archive_root(tmp_path) == tmp_path / ".ln-context-profiles-archive" / "oss"


@pytest.mark.parametrize("parts, stands", [
    ((".ln-context-profiles", "oss", "v1", "key"), True),
    ((".ln-context-profiles", "v1", "key"), False),
    ((".ln-context-profiles", "other", "v1", "key"), False),
    (("oss", "v1", "key"), False),
])
def test_a_place_stands_under_the_profiles_root_only_with_all_three_levels(
    tmp_path: Path, parts: tuple[str, ...], stands: bool,
) -> None:
    assert stands_under_profiles_root(tmp_path.joinpath(*parts)) is stands


def test_another_edition_s_profile_home_is_neither_read_nor_changed(tmp_path: Path) -> None:
    """The defence: a filled profile home of another edition stands beside this one's place, and stays as it is."""
    environ: dict[str, str] = {}
    key = select_place(environ, tmp_path, _probe(environ)).key()
    others = (tmp_path / ".ln-context-profiles" / "v1" / key, tmp_path / ".ln_context")
    for other in others:
        other.mkdir(parents=True)
        (other / "search_settings.json").write_text('{"embed_host": "http://other:1"}', encoding="utf-8")

    selection = select_profile_home(environ, tmp_path, _probe(environ))

    assert selection.home.root() == profiles_root(tmp_path) / key and not selection.home.root().exists()
    for other in others:
        assert [one.name for one in other.iterdir()] == ["search_settings.json"]
