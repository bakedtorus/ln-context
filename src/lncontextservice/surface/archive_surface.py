"""ArchiveSurface — 저장소를 git이 나를 텍스트로 내보내는 **백업 문**.

쓰기 문들 ⊥ 읽는 문들 옆에 선 셋째 결이다. 쓰기 큐를 안 지나므로(저장소를 읽기만
한다) 읽기의 결이고, 그런데 **파일을 낳는다** — 어느 한쪽에 얹으면 그 표면의
docstring이 거짓이 된다(읽기는 «저장소 밖에 아무것도 안 남긴다»가 계약이고, 쓰기는
«라이터 한 큐를 지난다»가 계약이다). 그래서 문 하나짜리 제 표면으로 선다.

★**인자가 0이다**: 고를 것이 없다. 범위는 전량이고(부분 백업은 «백업한 셈»이다),
자리는 고정 관례다 — 저장소 파일이 사는 디렉토리의 **부모** 아래
``ln_context_backup`` (``<repo>/.ln_context/store.sqlite3`` →
``<repo>/ln_context_backup``). 경로를 인자로 받으면
이 문은 «부르는 쪽이 지목한 자리에 파일을 쓰는 문»이 되고, 그건 백업 문이 아니라
임의 쓰기 문이다.

★**형태의 출처는 하나**: 산출물을 짓는 일은 전부
:class:`~lncontext.archive.store_archive.StoreArchive` 가 한다. 이 층이 하는 일은
자리를 정하고 연결을 열고 응답 봉투를 씌우는 것뿐이다 — 여기서 JSONL을 한 줄이라도
직접 쓰면 형태를 아는 코드가 둘이 되고, 그중 하나는 반드시 낡는다(2026-08-13 사고).

★**읽기 전용 연결 한 벌을 그 자리에서 연다**(CLI가 여는 방식 그대로): 라이터 큐
밖이고, 읽기 뷰들의 연결도 안 빌린다(그 연결은 트랜잭션 상태를 쥐고 있다). 스키마는
**세우지 않는다** — 기동에서 이미 형태 정합 검사를 지났고, DDL은 쓰기라 여기서
치면 라이터의 쓰기 잠금을 기다리게 된다(배경 채움과 같은 규율).

★**저장소에 사건 0 · 수명 장부 무관**: 이 문은 아무것도 등록하지 않고 본문을
내보내지도 않으므로 «이번 수명에 무엇을 줬나»를 물을 것도 적을 것도 없다. 만료
고지만은 다른 문과 똑같이 싣는다 — 만료 판정자는 «표면 진입 확인» 하나뿐이라
 진입하는 문이 그 확인을 건너뛰면 그 창에서 예약이 조용히 죽는다.
그리고 그 판정이 먼저 눕고 나서 내보내므로, 산출물은 판정을 마친 상태의 사본이다.

★**옛 이름의 자리는 고지로만 말한다**: 산출 자리의 이름이
``db_export`` 에서 지금 이름으로 갈렸고, 옛 이름으로 쓰던 서버가 도는 자리에는 그
디렉터리가 아직 남아 있다. 이 문은 거기 쓰지 않으므로 그것은 **갱신되지 않는
사본**이고, 침묵하면 최신 백업으로 보인다 — 내보낸 뒤에 그 자리를 보고 고지 하나를
싣는다. 옮기는 것은 설치기의 프로젝트 명령이 한다(백업 문이 프로젝트의 파일을
옮기기 시작하면 그건 백업 문이 아니다).

★**실패는 위로 올라간다**: 산출 자리에 쓸 수 없거나 중간에 멎으면 예외가 그대로
올라가 wire의 사고 경계가 ``fault`` 칸으로 loud하게 답한다(in-process 호출자는
traceback을 그대로 받는다 — 그게 답이다). 반쯤 쓰인 산출물이 성공으로 위장하지
않는 것은 :meth:`~lncontext.archive.store_archive.StoreArchive.export_to` 의 성질
이다: 한 DB snapshot의 완성된 staging만 잠금 아래 교체하므로 실패하면 기존
백업을 보존한다.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Mapping, Tuple

from lncontext.archive.archive_manifest import ArchiveManifest
from lncontext.archive.store_archive import StoreArchive
from lncontext.body.notice import Notice
from lncontext.store.sqlite_database import open_database
from lncontextservice.surface.expiry_watch import ExpiryWatch
from lncontextservice.surface.request_shape import shape_of
from lncontextservice.surface.response_wire import (
    archive_dict,
    surface_rejection_dict,
)
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import answered, refused
from lncontext.interface_text import (
    NOTICE_LEGACY_BACKUP_DIR_PRESENT,
    TOOL_EXPORT_TO_BACKUP,
)

logger = logging.getLogger(__name__)

EXPORT = TOOL_EXPORT_TO_BACKUP

# 고정 관례의 이름 — 값이 여기 한 자리에 살고, 도구 설명과 시험이 이것을 읽는다.
EXPORT_DIRECTORY_NAME = "ln_context_backup"

# 그 이름의 **옛 값** — 이 이름으로 산출물을 쓰던 서버가 아직 도는 자리가 있어,
# 새 코드가 알아보지 못하는 디렉터리가 저장소 옆에 남는다. 이름의
# 정본은 한 자리여야 하므로 옛 이름도 여기 산다: 설치기의 이관 걸음과 이 문의
# 고지가 같은 값을 읽는다.
LEGACY_EXPORT_DIRECTORY_NAME = "db_export"

# **빈 선언이 곧 계약이다**: 인자가 없다는 사실이 스키마로 광고되고, 선언 밖 키는
# 그 스키마와 :meth:`RequestShape.accept` 양쪽에서 닫힌다 — «경로를 실으면 되겠지»
# 가 조용히 무시되지 않고 문장으로 거절된다.
EXPORT_SHAPE = shape_of(EXPORT)


def export_directory(database_path: str) -> Path:
    """저장소 경로 → 산출 자리(고정 관례) — 저장소 디렉토리의 **부모** 아래.

    저장소는 프로젝트 안의 제 폴더(``.ln_context/``)에 살고 그 폴더는 git 밖이다.
    산출물은 git이 나르는 것이라 한 칸 위, 프로젝트 뿌리에 선다 — 지금 운용이
    손으로 쳐 온 자리와 같다(``lncontext-archive export … ln_context_backup``).
    """
    return Path(database_path).resolve().parent.parent / EXPORT_DIRECTORY_NAME


def legacy_export_directory(database_path: str) -> Path:
    """같은 관례를 **옛 이름**으로 계산한 자리 — 이관 대상이 거기 있는가를 본다."""
    return (
        Path(database_path).resolve().parent.parent
        / LEGACY_EXPORT_DIRECTORY_NAME
    )


class ArchiveSurface:
    """백업 문 하나 — 자리를 정하고, 보관 모듈을 부르고, 봉투를 씌운다."""

    def __init__(self, database_path: str, expiry: ExpiryWatch) -> None:
        """*database_path* 는 조립이 이미 쥔 그 경로다(env를 다시 읽지 않는다).

        경로를 여기서 다시 읽으면 «표면이 연 저장소»와 «백업이 내보내는 저장소»가
        갈릴 수 있다 — 한 자리에서 나와야 응답의 행 수가 이 세션의 사실이 된다.
        """
        self._database_path = database_path
        self._directory = export_directory(database_path)
        self._legacy_directory = legacy_export_directory(database_path)
        self._expiry = expiry

    def directory(self) -> Path:
        """산출 자리 — 관례의 계산 결과(부르지 않고도 어디인지 알 수 있게)."""
        return self._directory

    def legacy_directory(self) -> Path:
        """옛 이름의 자리 — 이 문은 여기 쓰지 않고, 남아 있으면 고지만 한다."""
        return self._legacy_directory

    def export(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """저장소 전량을 텍스트로 — 응답은 **변하는 것만** 싣는다.

        표별 행 수·총 행 수·산출 경로가 전부다. «git add 해서 커밋하라»·«시각은
        커밋이 안다» 같은 상수 안내는 매 응답에 실릴 이유가 없어 도구 설명이
        나른다(매번 같은 것은 매뉴얼의 자리다).
        """
        notices = self._expiry.notices()
        try:
            EXPORT_SHAPE.accept(payload)
        except SurfaceRejection as rejection:
            return refused(EXPORT, surface_rejection_dict(rejection), notices)
        try:
            exported = archive_dict(self._directory, self._exported())
        except SurfaceRejection as rejection:
            return refused(EXPORT, surface_rejection_dict(rejection), notices)
        return answered(
            EXPORT, exported, (*notices, *self._legacy_backup_notices())
        )

    # ------------------------------------------------------------------ 내부

    def _legacy_backup_notices(self) -> Tuple[Notice, ...]:
        """옛 이름의 산출 자리가 아직 있으면 그 사실을 값으로 싣는다.

        이 문은 :data:`EXPORT_DIRECTORY_NAME` 에만 쓰므로, 옆에 남은 옛 디렉터리는
        **갱신되지 않는 사본**이다 — 침묵하면 그것이 최신 백업으로 보인다. 판정은
        내보낸 뒤에 한다: 이번 호출이 실제로 새 자리를 채운 다음이라야 «저쪽은 이제
        낡았다»가 참이다. 옮기는 일은 이 문이 하지 않는다(백업 문이 프로젝트의
        파일을 옮기기 시작하면 그건 다른 문이다) — 설치기의 프로젝트 명령이 진다.
        """
        if not self._legacy_directory.is_dir():
            return ()
        logger.warning(
            "a backup directory under the previous name is still beside the "
            "store: %s — this door writes only %s; migrate it with the "
            "project install command",
            self._legacy_directory,
            self._directory,
        )
        return (
            Notice(
                kind=NOTICE_LEGACY_BACKUP_DIR_PRESENT,
                values={"path": str(self._legacy_directory)},
            ),
        )

    def _exported(self) -> ArchiveManifest:
        """읽기 전용 연결 한 벌의 한 트랜잭션 — 열고, 내보내고, 반납한다."""
        connection = open_database(self._database_path)
        try:
            manifest = StoreArchive(connection).export_to(self._directory)
        finally:
            connection.close()
        logger.info(
            "export_to_backup — %d tables · %d rows -> %s",
            len(manifest.tables),
            manifest.total_rows(),
            self._directory,
        )
        return manifest
