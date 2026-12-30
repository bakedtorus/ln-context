"""store_qualification — ``.ln_context`` 디렉터리 하나가 **무엇인가**를 읽는다.

★**디렉터리가 있다는 것은 저장소가 있다는 뜻이 아니다**. 같은
이름의 디렉터리가 세 가지로 선다 — git 이 워크트리·clone 마다 실어 나른 **설정
껍데기**(``.gitignore``·``domain.json`` 뿐), 옛 전역 설정 자리였던 **프로필 흔적**
(``credentials/``·``servers/`` …), 그리고 실제 **저장소**(DB 가 있거나, DB 가 아직
없어도 사람이 «여기에 둔다»고 말한 로컬 표식이 있는 자리). 디렉터리 존재만으로 고르던 발견은 앞의 둘을 저장소로 열었고, 그 자리에
빈 DB 가 태어나 본 저장소를 가렸다.

★**판정은 파일 내용을 읽지 않는다 — 로컬 표식과 redirect file, 그리고 DB의 봉인 여부만 예외다**.
이름과 종류로 가르고, ``local-store.json`` 만 «정확한 형식인가»를 본다: 그 파일은
DB 가 생기기 전의 «초기화 의사»라 형식이 어긋나면 의사를 모르는 것이고, 그때는
DB 가 있어도 멈춘다. ``.ln_context`` 자리에 디렉터리 대신 file 이 서 있으면 그것은
다른 저장소를 가리키는 redirect 이고, 그 한 줄을
:mod:`~lncontext.store.store_redirect` 가 읽어 대상을 이 판정에 **한 번** 묻는다 —
이 판정이 그 따라감의 유일한 seam 이라 발견·설치기·recovery 가 같은 대상을 본다.
DB 는 본문이 봉인됐는지만 읽기 전용으로 묻는다(:mod:`~lncontext.store.sealed_store`) — 봉인한 배포판만
열 수 있는 저장소라, 열기 전에 여기서 멈춰야 소유자 프로세스가 헛되이 뜨지 않는다.

★**모르는 것은 건너뛰지 않고 멈춘다.** 알려진 것만 남은 자리(껍데기·프로필
흔적)는 저장소가 아니라고 확언할 수 있어 걸음을 계속하지만, 알 수 없는 파일만
남은 자리는 DB 를 잃었거나 반쪽 복사일 수 있다 — 거기서 다른 저장소를 대신 열면
그 사고가 조용히 묻힌다. 그래서 그 자리는 «판독 불가»로 서고, 부르는 쪽 전부
(MCP·훅·Hermes·설치기)가 다른 저장소 선택도 일반 초기화도 처방하지 않는다.

★기능 ⊥ 판정: 이 모듈은 값 하나를 답할 뿐 걷지도 열지도 세우지도
않는다. 걷는 순서와 git 경계는 :mod:`~lncontext.store.store_discovery` 가,
세우는 일은 설치기가 진다 — 둘이 **같은 이 판정**을 읽으므로 «여기가 저장소인가»의 답이
자리마다 갈리지 않는다.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping, Optional, Tuple

from lncontext.store.external_store_marker import EXTERNAL_MARKER_NAMES, external_marker_in, external_store_statement
from lncontext.store.sealed_store import sealed_store_file, sealed_store_statement
from lncontext.store.store_redirect import read_redirect
from lncontext.store.unfollowable_entry import read_entry
from lncontext.store.wsl_link_path import follow_wsl_links, wsl_share_of
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

# 저장소 디렉터리 안의 관례 이름 — 발견의 상수와 같은 값이어야 한다(그쪽이 이
# 모듈을 import 하므로 여기서 정의하고 그쪽이 다시 내보낸다).
STORE_FILE_NAME = "store.sqlite3"
CACHE_FILE_NAME = "embed_cache.sqlite3"
DOMAIN_FILE_NAME = "domain.json"
GITIGNORE_NAME = ".gitignore"

# 로컬 생성 의사의 표식 — DB 가 아직 없는 자리를 «저장소»로 만드는
# 유일한 파일. 정확한 형식 하나만 받는다.
LOCAL_STORE_MARKER_NAME = "local-store.json"
LOCAL_STORE_MARKER_VERSION = 1
LOCAL_STORE_MARKER_MODE = "local"
LOCAL_STORE_MARKER_DOCUMENT: Mapping[str, object] = {
    "version": LOCAL_STORE_MARKER_VERSION,
    "mode": LOCAL_STORE_MARKER_MODE,
}

# 저장소가 여는 구성원 — 자격 판정이 이름 말고 «따라갈 수 있는가»까지 읽는 다섯.
STORE_MEMBERS: Tuple[str, ...] = (
    STORE_FILE_NAME,
    CACHE_FILE_NAME,
    DOMAIN_FILE_NAME,
    LOCAL_STORE_MARKER_NAME,
)

# git 이 실어 나르는 것들 — 이것만 있는 자리는 설정 껍데기다.
CONFIG_SHELL_MEMBERS: Tuple[str, ...] = (GITIGNORE_NAME, DOMAIN_FILE_NAME)

# 옛 전역 설정 자리(프로필 홈)의 흔적 — 이것이 서 있는 디렉터리는
# 저장소가 아니라 이행 대상이다. 바이트코드 캐시가 여기 있는 이유는 옛 launcher 가
# 프로필 홈 아래에 캐시를 두었기 때문이다.
LEGACY_PROFILE_MEMBERS: Tuple[str, ...] = (
    "credentials",
    "servers",
    "runtime",
    "operations",
    "journals",
    "pycache",
    # 새 프로필 홈의 역할 표식 — 명시 경로가 ``.ln_context`` 라는 이름을 가리켜도
    # 그 자리는 저장소가 아니라 프로필이다.
    "profile-home.json",
)

# 자격의 어휘 — 발견·설치기·거절 문면이 이 말을 그대로 쓴다.
QUALIFICATION_ABSENT = "absent"
QUALIFICATION_CONFIG_SHELL = "config_shell"
QUALIFICATION_LOCAL = "local"
# 다른 서버가 소유한다고 적힌 자리, 또는 다른 배포판이 본문을 봉인한 저장소 — 이 배포판은 열지 않고 멈춘다.
QUALIFICATION_EXTERNAL = "external_store"
QUALIFICATION_LEGACY_PROFILE = "legacy_profile"
QUALIFICATION_MIXED_LEGACY = "mixed_legacy"
QUALIFICATION_UNREADABLE = "unreadable"

# 걸음을 계속해도 되는 것 · 저장소인 것 · 멈춰야 하는 것.
CONTINUABLE_QUALIFICATIONS: Tuple[str, ...] = (
    QUALIFICATION_ABSENT,
    QUALIFICATION_CONFIG_SHELL,
    QUALIFICATION_LEGACY_PROFILE,
)
STORE_QUALIFICATIONS: Tuple[str, ...] = (
    QUALIFICATION_LOCAL,
)
HALTING_QUALIFICATIONS: Tuple[str, ...] = (
    QUALIFICATION_EXTERNAL,
    QUALIFICATION_MIXED_LEGACY,
    QUALIFICATION_UNREADABLE,
)


@dataclass(frozen=True)
class StoreQualification:
    """디렉터리 하나의 자격 — 종류 · 자리 · 근거(무엇을 보고 그리 정했나)."""

    kind: str
    directory: Path
    detail: str = ""
    # 이 판정이 redirect file 을 따라와 닿은 것이면 그 file 의 자리 — 아니면 없다.
    redirected_from: Optional[Path] = None

    def is_store(self) -> bool:
        """열 저장소인가."""
        return self.kind in STORE_QUALIFICATIONS

    def continuable(self) -> bool:
        """걸음이 이 자리를 지나쳐 위로 계속해도 되는가."""
        return self.kind in CONTINUABLE_QUALIFICATIONS

    def halting(self) -> bool:
        """걸음이 여기서 멈춰야 하는가 — 다른 저장소를 대신 열지 않는다."""
        return self.kind in HALTING_QUALIFICATIONS

    def statement(self) -> str:
        """«이 자리는 무엇인가» 한 문장 — 진단 로그와 거절의 ``detail`` 이 읽는다."""
        through = (
            f"{self.redirected_from} redirects to " if self.redirected_from is not None else ""
        )
        return f"{through}{self.directory}: {self.kind}" + (
            f" ({self.detail})" if self.detail else ""
        )


def qualify_store_directory(directory: Path) -> StoreQualification:
    """``.ln_context`` 디렉터리 하나 → 자격 하나. **순수**(전역을 안 읽는다).

    차례가 계약이다:

    1. 없으면 ``absent``. 디렉터리 대신 file 이면 redirect 로 읽어 그 대상을 이 판정에 한 번 묻는다
       (:func:`_redirected`).
    2. 목록을 못 읽으면 ``unreadable`` — 권한·깨진 링크는 «없음»이 아니다.
       목록에 있는 저장소 구성원(:data:`STORE_MEMBERS`) 가운데 하나라도 따라갈 수
       없으면 ``unreadable`` 이고, 사유에 그 구성원의 이름이 선다.
    3. 프로필 흔적이 있으면 — 저장소 신호(DB·외부 소유 파일·로컬 표식)와 함께면
       ``mixed_legacy`` 로 멈추고(어느 쪽 의도인지 추정하지 않는다), 아니면
       ``legacy_profile`` 로 건너뛴다.
    4. 다른 서버의 소유를 적은 파일(``connection.json``·``managed_by.json``)이 있으면 ``external_store`` 로
       멈춘다 — DB·표식과 공존해도 이것이 먼저다. 이 배포판은 로컬 저장소만 연다. DB 의 본문이 봉인돼 있어도
       같은 ``external_store`` 다.
    5. 로컬 표식이 있으면 형식을 검증한다 — 틀리면 DB 가 있어도 ``unreadable``.
    6. 표식이나 DB 가 있으면 ``local``.
    7. 비었거나 껍데기 구성원뿐이면 ``config_shell``.
    8. 그 밖의 것만 남았으면 ``unreadable`` — DB 를 잃었거나 반쪽 복사일 수 있다.
    """
    entry = read_entry(directory)
    if entry.absent():
        return StoreQualification(QUALIFICATION_ABSENT, directory)
    if entry.unfollowable():
        # 깨진 링크도, Windows 가 따라가지 못하는 WSL 링크도 «없음»이 아니다 —
        # 누군가 저장소를 가리켜 두었는데 그 끝에 닿을 수 없는 자리다. 우회하면 그
        # 저장소가 조용히 묻힌다.
        return StoreQualification(QUALIFICATION_UNREADABLE, directory, entry.reason)
    if directory.is_file():
        # 디렉터리 대신 file 이 선 자리는 redirect 다 — 그 file 이 적은 저장소를 한 번 따라간다.
        return _redirected(directory)
    if not directory.is_dir():
        return StoreQualification(
            QUALIFICATION_UNREADABLE, directory, "not a directory"
        )
    try:
        names = sorted(child.name for child in directory.iterdir())
    except OSError as unreadable:
        return StoreQualification(
            QUALIFICATION_UNREADABLE,
            directory,
            f"the directory could not be listed — {unreadable}",
        )

    present = set(names)
    for member in STORE_MEMBERS:
        if member not in present:
            continue
        # WSL 링크인 구성원은 그 기록이 가리키는 자리를 읽는다.
        reading = read_entry(follow_wsl_links(directory / member))
        if reading.unfollowable():
            # 구성원 하나라도 닿을 수 없으면 그 저장소를 열 수 없다 — 이름만 보고 저장소로
            # 고르면 그 뒤의 열기가 날 OSError나 엉뚱한 sqlite 오류로 끝난다.
            return StoreQualification(
                QUALIFICATION_UNREADABLE, directory, f"{member} — {reading.reason}"
            )
    profile_traces =[name for name in LEGACY_PROFILE_MEMBERS if name in present]
    store_signals = [
        name
        for name in (STORE_FILE_NAME, *EXTERNAL_MARKER_NAMES, LOCAL_STORE_MARKER_NAME)
        if name in present
    ]
    if profile_traces:
        if store_signals:
            return StoreQualification(
                QUALIFICATION_MIXED_LEGACY,
                directory,
                "profile traces "
                + " · ".join(profile_traces)
                + " stand beside "
                + " · ".join(store_signals),
            )
        return StoreQualification(
            QUALIFICATION_LEGACY_PROFILE,
            directory,
            "profile traces " + " · ".join(profile_traces) + ", no store",
        )
    for marker in EXTERNAL_MARKER_NAMES:
        if marker in present:
            return StoreQualification(
                QUALIFICATION_EXTERNAL, directory, external_store_statement(directory / marker)
            )
    sealed = _sealed_statement(directory) if STORE_FILE_NAME in present else None
    if sealed is not None:
        return StoreQualification(QUALIFICATION_EXTERNAL, directory, sealed)
    if LOCAL_STORE_MARKER_NAME in present:
        # WSL 링크인 표식은 그 기록이 가리키는 표식을 읽는다.
        fault = _marker_fault(follow_wsl_links(directory / LOCAL_STORE_MARKER_NAME))
        if fault is not None:
            return StoreQualification(QUALIFICATION_UNREADABLE, directory, fault)
        return StoreQualification(
            QUALIFICATION_LOCAL, directory, LOCAL_STORE_MARKER_NAME
        )
    if STORE_FILE_NAME in present:
        return StoreQualification(QUALIFICATION_LOCAL, directory, STORE_FILE_NAME)
    others = [name for name in names if name not in CONFIG_SHELL_MEMBERS]
    if not others:
        return StoreQualification(
            QUALIFICATION_CONFIG_SHELL,
            directory,
            "empty" if not names else "only " + " · ".join(names),
        )
    return StoreQualification(
        QUALIFICATION_UNREADABLE,
        directory,
        f"no {STORE_FILE_NAME} or {LOCAL_STORE_MARKER_NAME}, "
        "yet these stand here: "
        + " · ".join(others[:8])
        + (" …" if len(others) > 8 else ""),
    )


def external_store_refusal(directory: Path) -> Optional[str]:
    """저장소 디렉터리가 이 배포판이 열지 않는 것이면 그 사유와 조치 — 아니면 ``None``.

    발견을 거치지 않고 저장소 디렉터리를 직접 찾아가는 설치 걸음이 열기 전에 묻는다.
    """
    marker = external_marker_in(directory)
    return external_store_statement(marker) if marker is not None else _sealed_statement(directory)


def _sealed_statement(directory: Path) -> Optional[str]:
    """본문이 봉인된 저장소면 그 사유와 조치 — DB 는 읽기 전용으로만 묻는다."""
    database = follow_wsl_links(directory / STORE_FILE_NAME)
    if wsl_share_of(str(database)) is not None:
        # Windows 는 WSL 파일 시스템 위의 저장소를 직접 열지 않는다 — 묻지 않고 발견의 그 거절에 맡긴다.
        return None
    return sealed_store_statement(database) if sealed_store_file(database) else None


def _redirected(file: Path) -> StoreQualification:
    """redirect file 하나 → 그 대상의 자격 — **한 번만** 따라가고, 닿지 못하면 사유를 단 멈춤이다.

    대상이 저장소거나 멈추는 자리(혼재·판독 불가)면 그 판정에 이 file 의 자리를 붙여 답한다.
    그 밖(file 을 못 읽음 · 형식이 틀림 · 대상 이름이 틀림 · 대상이 없음 · 대상이 또 file · 대상이 저장소가
    아님)은 모두 판독 불가다 — 다른 자리로 넘어가면 사람이 적어 둔 가리킴이 조용히 묻힌다.
    """
    reading = read_redirect(file)
    if reading.target is None:
        return StoreQualification(QUALIFICATION_UNREADABLE, file, reading.fault, redirected_from=file)
    target = follow_wsl_links(reading.target)
    entry = read_entry(target)
    if entry.absent():
        return StoreQualification(
            QUALIFICATION_UNREADABLE, target, "the redirect target does not exist", redirected_from=file
        )
    if entry.unfollowable():
        return StoreQualification(QUALIFICATION_UNREADABLE, target, entry.reason, redirected_from=file)
    if target.is_file():
        return StoreQualification(
            QUALIFICATION_UNREADABLE, target,
            "the redirect target is itself a file; a redirect is followed once", redirected_from=file,
        )
    reached = qualify_store_directory(target)
    if reached.is_store() or reached.halting():
        return replace(reached, redirected_from=file)
    return StoreQualification(
        QUALIFICATION_UNREADABLE, target,
        f"the redirect target is not a store ({reached.kind}" + (f": {reached.detail})" if reached.detail else ")"),
        redirected_from=file,
    )


def marker_document_text() -> str:
    """로컬 표식의 정확한 본문 — 설치기가 쓰는 것과 판정이 받는 것이 같은 값이다."""
    return json.dumps(dict(LOCAL_STORE_MARKER_DOCUMENT), sort_keys=True) + "\n"


def _marker_fault(path: Path) -> Optional[str]:
    """로컬 표식이 정확한 형식인가 — 아니면 그 이유 한 줄."""
    try:
        payload = json.loads(read_text(path))
    except (OSError, ValueError) as bad:
        return f"{LOCAL_STORE_MARKER_NAME} could not be read as JSON — {bad}"
    if not isinstance(payload, Mapping):
        return f"{LOCAL_STORE_MARKER_NAME} has to hold a JSON object"
    if set(payload) != set(LOCAL_STORE_MARKER_DOCUMENT):
        return (
            f"{LOCAL_STORE_MARKER_NAME} has to hold exactly "
            f"{sorted(LOCAL_STORE_MARKER_DOCUMENT)}, got {sorted(payload)}"
        )
    if payload.get("version") != LOCAL_STORE_MARKER_VERSION:
        return (
            f"{LOCAL_STORE_MARKER_NAME} version {payload.get('version')!r} is "
            f"not {LOCAL_STORE_MARKER_VERSION}"
        )
    if payload.get("mode") != LOCAL_STORE_MARKER_MODE:
        return (
            f"{LOCAL_STORE_MARKER_NAME} mode {payload.get('mode')!r} is not "
            f"{LOCAL_STORE_MARKER_MODE!r}"
        )
    return None


__all__ = [
    "CACHE_FILE_NAME",
    "CONFIG_SHELL_MEMBERS",
    "CONTINUABLE_QUALIFICATIONS",
    "DOMAIN_FILE_NAME",
    "GITIGNORE_NAME",
    "HALTING_QUALIFICATIONS",
    "LEGACY_PROFILE_MEMBERS",
    "LOCAL_STORE_MARKER_DOCUMENT",
    "LOCAL_STORE_MARKER_MODE",
    "LOCAL_STORE_MARKER_NAME",
    "LOCAL_STORE_MARKER_VERSION",
    "QUALIFICATION_ABSENT",
    "QUALIFICATION_CONFIG_SHELL",
    "QUALIFICATION_EXTERNAL",
    "QUALIFICATION_LEGACY_PROFILE",
    "QUALIFICATION_LOCAL",
    "QUALIFICATION_MIXED_LEGACY",
    "QUALIFICATION_UNREADABLE",
    "STORE_FILE_NAME",
    "STORE_MEMBERS",
    "STORE_QUALIFICATIONS",
    "StoreQualification",
    "external_store_refusal",
    "marker_document_text",
    "qualify_store_directory",
]
