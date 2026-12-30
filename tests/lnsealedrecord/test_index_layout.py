"""색인 디렉터리의 자리·이름·현재 쌍 포인터.

과녁 넷:

- **세대가 갈리면 디렉터리가 갈린다** — 옛 세대의 벡터가 새 세대의 답에 섞일
  자리가 구조적으로 없다.
- **포인터는 물을 때마다 파일을 읽는다** — 형제 프로세스의 재구축이 그 자리에서
  보인다.
- **포인터 교체는 원자적이다** — 반쯤 쓰인 포인터가 읽히는 창이 없다.
- **깨진 포인터는 «처음»으로 접히지 않는다** — 살아 있는 쌍을 두고 빈
  쌍에 쓰기 시작하는 것이 그 조용한 폴백의 값이다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lnsealedrecord.index_layout import (
    FIRST_PAIR,
    INDEX_DIRECTORY_NAME,
    INDEX_FORMAT,
    IndexLayout,
    generation_digest,
)


def test_the_index_sits_beside_the_embedding_cache(tmp_path: Path) -> None:
    """자리는 캐시의 형제다 — 둘 다 재계산 가능한 파생물이고 백업 밖이다."""
    layout = IndexLayout.beside(
        str(tmp_path / "embed_cache.sqlite3"), "model|format"
    )

    assert layout.directory().parent.name == INDEX_DIRECTORY_NAME
    assert layout.directory().parent.parent == tmp_path.resolve()
    assert layout.directory().name == f"{generation_digest('model|format')}-{INDEX_FORMAT}"


def test_two_generations_never_share_a_directory(tmp_path: Path) -> None:
    """세대가 갈리면 자리가 갈린다 — 섞일 자리가 없다."""
    cache = str(tmp_path / "embed_cache.sqlite3")

    first = IndexLayout.beside(cache, "some-model|v1").directory()
    second = IndexLayout.beside(cache, "some-model|v2").directory()

    assert first != second
    assert first.parent == second.parent


def test_an_absent_pointer_means_the_first_pair(tmp_path: Path) -> None:
    """아직 아무도 안 썼다 — 첫 쌍이고, 지울 옛 쌍도 없다."""
    layout = IndexLayout.beside(
        str(tmp_path / "embed_cache.sqlite3"), "gen|one"
    )
    assert layout.current_pair() == FIRST_PAIR


def test_the_pointer_is_read_again_every_time(tmp_path: Path) -> None:
    """형제가 갈아 끼운 쌍이 그 자리에서 보인다 — 캐시하지 않는다."""
    cache = str(tmp_path / "embed_cache.sqlite3")
    mine = IndexLayout.beside(cache, "gen|one")
    sibling = IndexLayout.beside(cache, "gen|one")
    assert mine.current_pair() == FIRST_PAIR

    sibling.point_at(7)

    assert mine.current_pair() == 7


def test_a_broken_pointer_is_refused_loudly(tmp_path: Path) -> None:
    """«처음»으로 읽으면 살아 있는 쌍을 두고 빈 쌍에 쓰기 시작한다."""
    layout = IndexLayout.beside(
        str(tmp_path / "embed_cache.sqlite3"), "gen|one"
    )
    layout.prepare()
    (layout.directory() / "current").write_text("쌍", encoding="utf-8")

    with pytest.raises(ValueError) as raised:
        layout.current_pair()

    assert "index pointer" in str(raised.value)


def test_the_names_of_a_pair_carry_its_number(tmp_path: Path) -> None:
    """이름은 협상하지 않는다 — 쌍 번호가 두 파일 이름에 그대로 든다."""
    layout = IndexLayout.beside(
        str(tmp_path / "embed_cache.sqlite3"), "gen|one"
    )

    assert layout.matrix_path(3).parent == layout.directory()
    assert "3" in layout.matrix_path(3).name
    assert "3" in layout.ledger_path(3).name
    assert layout.matrix_path(3) != layout.matrix_path(4)
    assert layout.centroids_path(2) != layout.centroids_path(3)


def test_unused_pair_skips_partial_files_and_sqlite_sidecars(tmp_path: Path) -> None:
    """Partial pairs and leftover WAL/SHM files permanently reserve the name."""
    layout = IndexLayout.beside(
        str(tmp_path / "embed_cache.sqlite3"), "gen|one"
    )
    layout.prepare()
    layout.matrix_path(1).write_bytes(b"\x00\x00")
    Path(f"{layout.ledger_path(2)}-wal").write_bytes(b"wal")
    Path(f"{layout.ledger_path(3)}-shm").write_bytes(b"shm")
    layout.ledger_path(4).write_bytes(b"partial")
    assert layout.unused_pair() == 5
    assert layout.matrix_path(1).exists()
    assert layout.ledger_path(4).read_bytes() == b"partial"


def test_a_staged_plate_only_gets_its_name_when_it_is_installed(
    tmp_path: Path,
) -> None:
    """이름은 CAS를 이긴 뒤에 준다 — 진 쪽이 이긴 쪽의 파일을 못 지우게."""
    layout = IndexLayout.beside(
        str(tmp_path / "embed_cache.sqlite3"), "gen|one"
    )
    staged = layout.staged_centroids_path()
    staged.write_bytes(b"\x01\x02")
    assert layout.centroids_path(1).exists() is False

    layout.install_centroids(staged, 1)

    assert layout.centroids_path(1).read_bytes() == b"\x01\x02"
    assert not staged.exists()
