"""IndexLayout — 색인 디렉터리의 자리·이름·현재 쌍 포인터.

색인은 저장소 옆에 선다. 자리는 ``index/<세대 지문>-<색인 형식>/``
이고, 세대는 임베딩 캐시가 이미 쓰는 문자열(모델과 색인 텍스트 형식)이며 지문은
그 해시의 앞부분이다. 세대가 갈리면 디렉터리가 갈리므로 **옛 세대의 벡터가 새
세대의 답에 섞일 자리가 없다** — 옛 디렉터리는 그냥 버려진다(임베딩 캐시가 세대
불일치에서 전량을 접는 것과 같은 규율).

디렉터리 안의 이름은 협상하지 않는다(저장소 발견의 관례 이름과 같은 결):

- ``matrix-<쌍>.f16`` — 덧붙이기만 하는 float16 행렬. 행 번호 = 파일 안의 물리
  적 위치.
- ``ledger-<쌍>.sqlite3`` — 행 장부와 메타.
- ``current`` — 지금 유효한 **쌍 번호** 한 줄. 재구축이 새 쌍을 다 쓴 뒤 이 한
  파일을 원자 교체(임시 파일 → 이름 바꾸기)해 교대가 한 순간에 일어나게 한다.
- ``centroids-<판>.f32`` — 라우팅 판의 중심 행렬. 판은 쌍과 독립이라(재구축은
  버킷 칸을 그대로 옮긴다) 쌍 번호가 이름에 안 들어간다.

★**포인터는 읽을 때마다 다시 읽는다**: 형제 프로세스가 재구축으로 쌍을 갈아
끼울 수 있으므로, 이 객체는 «현재 쌍»을 캐시하지 않고 물을 때마다 파일을 읽는다.
캐시하는 쪽(연결·매핑)은 그 답이 바뀌었을 때 다시 여는 책임을 진다.

★**포인터 파일이 없으면 첫 쌍(0)이다** — 조용한 폴백이 아니라 «아직 아무도 안
썼다»의 정직한 표현이다(빈 디렉터리에는 지울 옛 쌍도 없다). 그러나 **읽을 수는
있는데 읽히지 않는** 포인터는 다른 사실이라 크게 올린다.
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
from pathlib import Path

from lnportableio.replacing_file import DURABILITY_FILE_AND_DIRECTORY, replace_text
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

# 저장소 옆 색인 뿌리의 관례 이름 — 세대 디렉터리들이 이 아래 선다.
INDEX_DIRECTORY_NAME = "index"

# Old servers do not participate in the lifecycle lock and may remove their
# entire generation directory. Keep the new protocol in a sibling directory.
INDEX_FORMAT = "locked-v2"

# 세대 지문의 길이. 충돌 확률이 아니라 «디렉터리 이름이 읽히는가»가 이 값을
# 정한다 — 16자면 사람이 눈으로 두 세대를 가른다.
_DIGEST_CHARS = 16

_POINTER_NAME = "current"
_MATRIX_PREFIX = "matrix-"
_MATRIX_SUFFIX = ".f16"
_LEDGER_PREFIX = "ledger-"
_LEDGER_SUFFIX = ".sqlite3"
_CENTROIDS_PREFIX = "centroids-"
_CENTROIDS_SUFFIX = ".f32"

FIRST_PAIR = 0


class IndexLayout:
    """한 세대의 색인 디렉터리 — 자리·이름·현재 쌍 포인터만 안다."""

    def __init__(self, directory: Path, generation: str) -> None:
        self._directory = Path(directory)
        self._generation = generation

    @classmethod
    def beside(cls, cache_path: str, generation: str) -> "IndexLayout":
        """임베딩 캐시 **옆**에 선다 — 같은 프로젝트 디렉터리의 형제 파일.

        캐시와 같은 자리인 것이 계약이다: 행렬은 그 캐시의 값이 검색 자리에
        앉은 사본이라 둘의 수명과 백업 범위가 같아야 한다 — 둘 다
        재계산 가능한 파생물이고 백업 밖이다.
        """
        root = Path(cache_path).resolve().parent / INDEX_DIRECTORY_NAME
        return cls(root / f"{generation_digest(generation)}-{INDEX_FORMAT}", generation)

    # ------------------------------------------------------------------ 조회

    def generation(self) -> str:
        """이 디렉터리가 담는 세대 문자열(모델 · 색인 텍스트 형식)."""
        return self._generation

    def directory(self) -> Path:
        """이 세대의 색인 디렉터리."""
        return self._directory

    def matrix_path(self, pair: int) -> Path:
        """그 쌍의 행렬 파일."""
        return self._directory / f"{_MATRIX_PREFIX}{pair}{_MATRIX_SUFFIX}"

    def ledger_path(self, pair: int) -> Path:
        """그 쌍의 장부 파일."""
        return self._directory / f"{_LEDGER_PREFIX}{pair}{_LEDGER_SUFFIX}"

    def centroids_path(self, epoch: int) -> Path:
        """그 판의 중심 파일 — 판 번호가 곧 이름이다."""
        return (
            self._directory
            / f"{_CENTROIDS_PREFIX}{epoch}{_CENTROIDS_SUFFIX}"
        )

    # ------------------------------------------------------------------ 쓰기

    def prepare(self) -> None:
        """디렉터리를 세운다(있으면 no-op) — 첫 기동 bootstrap."""
        if self._directory.is_dir():
            return
        self._directory.mkdir(parents=True, exist_ok=True)
        logger.info(
            "index directory created — %r (generation %r)",
            str(self._directory),
            self._generation,
        )

    def current_pair(self) -> int:
        """지금 유효한 쌍 번호 — **물을 때마다 파일을 읽는다**.

        파일이 없으면 첫 쌍이다(아직 아무도 안 썼다). 있는데 숫자가 아니면
        조용히 첫 쌍으로 접지 않고 올린다 — 깨진 포인터를 «처음»으로 읽으면
        살아 있는 쌍을 두고 빈 쌍에 쓰기 시작한다.
        """
        pointer = self._directory / _POINTER_NAME
        try:
            text = read_text(pointer).strip()
        except FileNotFoundError:
            return FIRST_PAIR
        try:
            return int(text)
        except ValueError as unreadable:
            raise ValueError(
                f"unreadable index pointer — the content {text!r} of "
                f"{pointer} is not a pair number. Reading this as \"first\" "
                "would leave the live pair behind and start writing into an "
                "empty one."
            ) from unreadable

    def point_at(self, pair: int) -> None:
        """포인터를 새 쌍으로 **원자 교체**한다(임시 파일 → 이름 바꾸기).

        반쯤 쓰인 포인터가 읽히는 창을 아예 없앤다 — 그 창에서 읽은 프로세스는
        존재하지 않는 쌍을 열게 된다.
        """
        self.prepare()
        replace_text(self._directory / _POINTER_NAME, f"{pair}\n", durability=DURABILITY_FILE_AND_DIRECTORY,
                     mode=0o600)
        logger.info(
            "index pointer replaced — pair %d (%s)", pair, self._directory
        )

    def unused_pair(self) -> int:
        """Allocate after current; caller holds IndexAccess.

        Partial and retired pairs reserve their names permanently. In particular
        a live SQLite connection must never meet another DB under its old name.
        """
        pair = self.current_pair() + 1
        while (
            self.matrix_path(pair).exists()
            or self.ledger_path(pair).exists()
            or Path(f"{self.ledger_path(pair)}-wal").exists()
            or Path(f"{self.ledger_path(pair)}-shm").exists()
        ):
            pair += 1
        return pair

    def staged_centroids_path(self) -> Path:
        """아직 이름을 못 받은 중심 파일의 임시 자리.

        ★**판 번호가 이름인데 그 번호를 아직 못 이겼다**: 두 프로세스가 같은 판
        번호를 노리고 동시에 학습하면 둘 다 ``centroids-<번호>`` 를 쓰게 되고, 진
        쪽이 «자기 파일»을 지우면 **이긴 쪽의 파일이 사라진다**. 그래서 학습은
        임시 이름으로 쓰고, 번호 CAS를 이긴 쪽만 :meth:`install_centroids` 로
        제 이름을 준다.
        """
        self.prepare()
        handle, staged = tempfile.mkstemp(
            dir=str(self._directory), prefix=f"{_CENTROIDS_PREFIX}staged."
        )
        os.close(handle)
        return Path(staged)

    def install_centroids(self, staged: Path, epoch: int) -> None:
        """임시 중심 파일에 판 번호의 이름을 준다 — 원자 교체.

        CAS를 이긴 트랜잭션 **안에서** 부른다: 커밋 뒤에 부르면 «메타는 새 판을
        가리키는데 파일이 아직 없는» 창이 열려, 그 창의 질의가 판을 못 읽고
        전수로 내려간다(정답은 같지만 이유 없이 느려진다).
        """
        os.replace(str(staged), str(self.centroids_path(epoch)))

    def discard_epoch(self, epoch: int) -> None:
        """옛 판의 중심 파일을 지운다 — 새 판이 커밋된 뒤에만 부른다."""
        path = self.centroids_path(epoch)
        try:
            path.unlink(missing_ok=True)
        except OSError as stuck:
            logger.error(
                "could not delete the old routing epoch file — %s (%s)",
                path,
                stuck,
            )


def generation_digest(generation: str) -> str:
    """세대 문자열 → 디렉터리 이름이 되는 지문.

    이름 짓는 자리가 하나여야 «같은 세대를 다른 이름으로 연 두 프로세스»가 안
    생긴다(저장소 발견이 파일 이름을 협상하지 않는 것과 같은 이유).
    """
    return hashlib.sha256(generation.encode("utf-8")).hexdigest()[
        :_DIGEST_CHARS
    ]
