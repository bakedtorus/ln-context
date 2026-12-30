"""The runtime area and the caches of this edition stand under ``ln-context-oss``, apart from every other edition's."""

from __future__ import annotations

from pathlib import Path

import pytest

from lncontextservice.hooks.agy_response_spool import default_spool_root
from lnportableio.local_paths import (
    ENV_CACHE_HOME,
    ENV_RUNTIME_HOME,
    PRODUCT_DIRECTORY_NAME,
    default_bytecode_cache_directory,
    local_cache_base,
    runtime_area,
)


def test_the_product_directory_is_this_editions_own() -> None:
    assert PRODUCT_DIRECTORY_NAME == "ln-context-oss"


@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
def test_every_default_place_stands_under_the_product_directory(tmp_path: Path, platform: str) -> None:
    for place in (local_cache_base({}, tmp_path, platform), runtime_area({}, tmp_path, platform).root,
                  default_bytecode_cache_directory({}, tmp_path, platform)):
        assert PRODUCT_DIRECTORY_NAME in place.relative_to(tmp_path).parts, place


def test_the_login_runtime_directory_of_linux_holds_the_product_directory(tmp_path: Path) -> None:
    area = runtime_area({"XDG_RUNTIME_DIR": str(tmp_path / "run")}, tmp_path, "linux")
    assert area.root == tmp_path / "run" / PRODUCT_DIRECTORY_NAME


def test_the_named_variables_are_taken_as_they_are(tmp_path: Path) -> None:
    environ = {ENV_RUNTIME_HOME: str(tmp_path / "r"), ENV_CACHE_HOME: str(tmp_path / "c")}
    assert runtime_area(environ, tmp_path).root == tmp_path / "r"
    assert local_cache_base(environ, tmp_path) == tmp_path / "c"


def test_the_antigravity_spool_stands_beside_this_editions_profiles(tmp_path: Path) -> None:
    assert default_spool_root(tmp_path) == tmp_path / ".ln-context-profiles" / "oss" / "agy_spool"
