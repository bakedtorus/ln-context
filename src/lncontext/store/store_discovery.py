"""store_discovery — 저장소를 **어디서 여는가**를 프로세스 경계에서 정한다.

★**두 자리만 본다**: 프로세스가 선 자리의
``.ln_context`` 가 저장소면 그것으로 끝이고, 아니면 git 이 답하는 **본 체크아웃**
한 곳만 더 본다. 그 둘에 없으면 부재다. 부르는 쪽은 저장소를 가리키는 배선을 한
줄도 적지 않고, 그래서 **배선 한 벌이 모든 프로젝트를 먹인다**. 무대 다섯(CC ·
Codex 터미널 · Codex 앱 · hermes 플러그인 · 훅)이 전부 이 한 함수를 지나므로
«어느 저장소를 열었나»의 답이 무대마다 갈리지 않는다.

★**조상 사슬을 걷지 않는다**: cwd 에서 위로 걸어 «가장 가까운» 저장소를 고르던
규칙은 초기화하지 않은 자리가 조상의 저장소를 **상속**하게 했고, 그 상속의 범위를
파일계 위치만으로는 «내 프로젝트의 루트»와 «남의 작업공간·홈»으로 가를 수 없었다
(전역 설정 자리가 프로젝트 저장소로 열렸다). 프로젝트의 경계를 이미
아는 것은 git 이므로 발견은 그 사실을 빌려 쓴다. 그래서 작업공간이나 홈에 선
저장소는 그 아래 프로젝트의 **선택지에 없다**.

★**본 체크아웃은 git 에게 묻는다**(:mod:`~lnportableio.git_checkout`): 표식
파일을 손으로 해석하던 규칙은 여섯 번 틀렸고, 서브모듈과 그 워크트리에서는 본
체크아웃을 ``.git/modules`` 라는 git 내부 경로로 계산했다. git 을 실행하지 못한
것은 «git 밖»이 아니라 **묻지 못함**이고, 그 자리는 세우는 명령이 아니라 사유를
답한다 — 있는 저장소를 못 본 채 새것을 세우게 하지 않는다.

★**디렉터리가 있다는 것만으로 저장소로 열지 않는다**: 같은
이름의 디렉터리가 git 이 실어 나른 설정 껍데기(``.gitignore``·``domain.json`` 뿐)
일 수도, 옛 전역 설정 자리의 프로필 흔적일 수도 있다. 두
후보 모두 :func:`~lncontext.store.store_qualification.qualify_store_directory`
로 자격을 읽어 — 저장소(DB · 로컬 표식)면 고르고, 껍데기·프로필
흔적이면 «없음»으로 보며, 무엇인지 알 수 없는 자리(DB 없이 알 수 없는 파일만 남음
· 프로필 흔적과 저장소 신호의 혼재 · 목록 불가)에서는 **멈춘다** — 지나치는 것이
DB 유실·반쪽 복사를 조용히 묻는 길이기 때문이다. 그 멈춤은 사유를 단 부재이고,
세우는 명령을 싣지 않는다.

★**경로는 정규화한다**: 심링크로 한 저장소를 여러 자리에서
가리키는 배치(서로 다른 저장소가 한 기록을 함께 쓰는 통합 운용)에서 문자열이
갈리면 조립·색인·세션 운용 파일이 한 저장소에 여러 벌 선다. 어디서 열든 답은 한
문자열이다.

★**못박기는 이 모듈의 일이 아니다**: 저장소를 env로 고정하는 갈래가 한때 있었고
지금은 없다. 못박기는 정의상 «프로세스 하나 = 저장소 하나»를 전제하는데, 그
전제가 성립하지 않는 무대가 이미 서 있다 — hermes 게이트웨이는 서버명당 프로세스
하나로 여러 세션을 먹이므로 못박기를 세우면 **모든 세션이 한 저장소로 접힌다**
(설치기 도움말의 agents 주제가 그것을 금지한다). 갈래를 남겨 두면 그 접힘은
«내가 적은 게 왜 저기 있지» 하나로만 드러난다.

★**부재는 실패가 아니라 상태다** — 그리고 **서버의 정체도 아니다**.
저장소가 없으면 서버는 죽지 않고 부재 상태로 서서 문 전량을 광고하고, 호출이
오면 그때마다 이 모듈의 :func:`discover_store` 를 **다시** 부른다: 없으면 사유를
실은 거절로 답하고, 그 사이에 자리가 생겼으면 그 호출에서 조립을 세운다
(:class:`~lncontextservice.surface.store_opening.PendingStore`). 기동 1회 해소로 굳히면
이 모듈이 안내한 초기화를 이 서버가 못 보고, 기동 실패로 죽으면
클라이언트에 남는 것은 «Connection closed» 한 줄뿐이라 그것이 가장 조용한
실패다(2026-08-13 실측 · :mod:`~lncontextservice.surface.mcp_server` 모듈 도크).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from lnsealedrecord.index_layout import INDEX_DIRECTORY_NAME
from lnportableio.git_checkout import GitCheckout, main_checkout_of
from lncontext.store.store_redirect import REDIRECT_PREFIX
from lncontext.store.store_redirect import STORE_DIRECTORY_NAME as REDIRECT_STORE_DIRECTORY_NAME
from lncontext.store.store_qualification import (
    CACHE_FILE_NAME,
    DOMAIN_FILE_NAME,
    LOCAL_STORE_MARKER_NAME,
    QUALIFICATION_ABSENT,
    QUALIFICATION_EXTERNAL,
    QUALIFICATION_LOCAL,
    QUALIFICATION_MIXED_LEGACY,
    QUALIFICATION_UNREADABLE,
    STORE_FILE_NAME,
    StoreQualification,
    qualify_store_directory,
)
from lncontext.store.unfollowable_entry import EntryReading, read_entry
from lncontext.store.wsl_link_path import follow_wsl_links, wsl_share_of

logger = logging.getLogger(__name__)

# 발견의 관례 이름 — 발견은 «디렉토리 하나»를 고르는 일이고, 그 안의 파일 이름은
# 협상하지 않는다. 이름을 인자로 열면 «같은 저장소를 다른 이름으로 연 두 서버»가
# 생기고, 그 둘은 서로를 못 본다. 벡터 색인 디렉터리의 이름은 그것을 여는 자리가
# 소유한다(:mod:`~lnsealedrecord.index_layout` — 캐시 **옆**에 선다). 디렉터리
# 이름은 redirect 잎이, 안의 이름들은 자격 판정 모듈이 정의하고 여기서 다시 내보낸다
# (redirect 의 대상도 같은 이름이어야 한다).
STORE_DIRECTORY_NAME = REDIRECT_STORE_DIRECTORY_NAME

# 해소의 경위 셋 — 로그와 거절 문면이 이 말을 그대로 쓴다.
ORIGIN_HERE = "here"
ORIGIN_MAIN_CHECKOUT = "main_checkout"
ORIGIN_ABSENT = "absent"

# 부재의 사유들 — 이 자리에도 본 체크아웃에도
# 없다 · git 밖이라 둘째 자리가 아예 없다 · git 에게 묻지 못했다 · 자격 판정이 판독 불가로
# 멈췄다 · 프로필 흔적과 저장소 신호가 섞여 멈췄다 · 선 자리 자체를 따라갈 수 없다 ·
# 고른 로컬 저장소가 WSL 파일 시스템 위라 Windows 가 직접 열지 않는다 · 선 자리에
# 디렉터리가 없다 · redirect file 을 따라가 저장소에 닿지 못했다.
ABSENT_HERE_AND_MAIN = "no_store_here_or_in_main_checkout"
ABSENT_OUTSIDE_GIT = "no_store_here_and_outside_git"
ABSENT_GIT_UNASKED = "git_could_not_be_asked"
ABSENT_STORE_UNREADABLE = "store_directory_unreadable"
ABSENT_MIXED_LEGACY = "mixed_legacy_profile"
ABSENT_START_UNREADABLE = "start_directory_unreadable"
ABSENT_ON_WSL_FILE_SYSTEM = "store_on_wsl_file_system"
ABSENT_START_MISSING = "start_directory_missing"
# redirect file 을 따라가 저장소에 닿지 못했다 — 그 file 의 경로를 고칠 자리다.
ABSENT_REDIRECT_UNRESOLVED = "redirect_unresolved"
# 그 자리의 파일이 다른 서버를 소유자로 적었다 — 이 배포판은 로컬 저장소만 열므로 사람이 먼저 정한다.
ABSENT_EXTERNAL_STORE = "external_store"
# 한 대화의 작업 폴더 여럿이 서로 다른 저장소를 가리킨다 — :func:`discover_store` 는 자리 하나만 보므로 이 사유를 내지
# 않고, 폴더 목록을 받는 상위 판정(:mod:`~lncontextservice.hooks.agy_workspace_binding`)이 낸다.
ABSENT_MULTIPLE_WORKSPACE_STORES = "multiple_workspace_stores"
# 여러 대화가 함께 쓰는 서버가 부른 대화의 작업 폴더를 모른다 — 폴더를 적는 것은 훅이고, 이 사유도 같은 상위 판정이 낸다.
ABSENT_WORKSPACE_UNRECORDED = "workspace_not_recorded"
# 그런 서버를 부른 대화에 열린 폴더가 하나도 없다 — 훅의 기록은 있으나 폴더가 비었다. 이 사유도 같은 상위 판정이 낸다.
ABSENT_NO_WORKSPACE = "no_workspace_folder"

# 세우는 명령이 다음 걸음이 **아닌** 사유들 — 사람이 그 자리를 먼저 봐야 한다.
# 거절과 세션 주입이 이 표로 처방을 가른다.
REPAIR_FIRST_REASONS: Tuple[str, ...] = (
    ABSENT_GIT_UNASKED,
    ABSENT_STORE_UNREADABLE,
    ABSENT_MIXED_LEGACY,
    ABSENT_START_UNREADABLE,
    ABSENT_ON_WSL_FILE_SYSTEM,
    ABSENT_START_MISSING,
    ABSENT_REDIRECT_UNRESOLVED,
    ABSENT_EXTERNAL_STORE,
    ABSENT_MULTIPLE_WORKSPACE_STORES,
    ABSENT_WORKSPACE_UNRECORDED,
    ABSENT_NO_WORKSPACE,
)

# 발견의 동작 — 구현이 하는 일과 같은 말을 ``--help`` 가 읽는다.
DISCOVERY_NARRATION: Tuple[str, ...] = (
    "The store is not configured anywhere - it is discovered, and only two",
    f"places are ever looked at. First the {STORE_DIRECTORY_NAME}/ of the",
    "directory the process stands in; if that is a store, it is the one.",
    "Otherwise git is asked for this checkout's main working tree (its",
    "common git directory and that directory's declared work tree, which is",
    "how a submodule and a worktree of one resolve as well) and the",
    f"{STORE_DIRECTORY_NAME}/ there is the only other candidate. Ancestor",
    "directories are never walked, so a store standing in a workspace or a",
    "home directory is never taken for a project below it.",
    f"A {STORE_DIRECTORY_NAME}/ counts as a store only when it holds",
    f"{STORE_FILE_NAME} or the local marker {LOCAL_STORE_MARKER_NAME} (written",
    "by the project install command). One that holds connection.json or",
    "managed_by.json names a server as the owner of its records: this edition",
    "opens local stores only, so it stops there and says so. One that git",
    "carried along with only .gitignore and domain.json in it, or one that",
    "holds only the traces of an older profile home (credentials/, servers/",
    "...), counts as none. One that holds neither a store nor only those",
    "known files - or that mixes profile traces with a store - stops the",
    "search: it may be a lost database or a half copy, so nothing is opened",
    "in its place and no store is created there until a person has looked",
    "at it. Not being able to run git is not the same as being outside git:",
    "it is reported as its own reason, never as 'not initialised'.",
    f"A {STORE_DIRECTORY_NAME} that is a file, not a directory, is a redirect -",
    "the recommended way for several places to share one store, as a git",
    "worktree's .git file points at its repository. It holds one line",
    f"'{REDIRECT_PREFIX}<path>'; the path may be absolute or relative to the",
    f"directory the file stands in, and must name a {STORE_DIRECTORY_NAME}",
    "directory that is a store. The redirect is followed once; one that",
    "cannot be followed stops the search with the reason, and neither the",
    "main checkout nor any other place is opened in its place.",
    f"In the directory taken, {STORE_FILE_NAME} is the store and",
    f"{CACHE_FILE_NAME} the cache; the store holds its own stages. Its path is",
    "canonical, so several directories linking to one store all open the",
    "same one. The vector",
    f"index stands beside them in {INDEX_DIRECTORY_NAME}/"
    "<generation fingerprint>/ - a",
    "recomputable derivative like the cache, outside the backup",
    "scope, refilled by the next start if deleted.",
    "If none is found the server starts anyway, with no store: initialize",
    "and tools/list answer normally and every tool is advertised (its",
    "description uses the default stage vocabulary), while each real call",
    "resolves the store again - with none it answers with a sentence",
    "carrying the reason, and if a store has appeared",
    "it builds the assembly in that call, answers normally and sends a",
    "tools list-changed notification (no restart needed after "
    "initialising).",
)


@dataclass(frozen=True)
class StoreResolution:
    """저장소 해소 하나 — 경위 · 열 경로 · 어디서 물었나.

    상태는 둘이다: 발견됨(어느 디렉토리를 어떤 경위로 골랐다) · 부재(왜 없는가).
    둘을 한 값객체로 두는 이유는 소비자가 이 값 하나만 보고 갈리기 때문이다 —
    :func:`~lncontextservice.surface.mcp_server.main` 이 «조립을 세울까 · 부재 상태로
    설까»를 정하고, 부재로 선 서버는 호출마다
    :class:`~lncontextservice.surface.store_opening.PendingStore` 를 통해 같은 값을 다시
    받아 같은 갈림을 다시 지난다.
    """

    origin: str
    database_path: Optional[str]
    cache_path: Optional[str]
    directory: Optional[str] = None
    # 이 해소가 선 자리(정규 경로).
    searched_from: Optional[str] = None
    # git 이 답한 본 체크아웃 — git 밖이거나 묻지 못했으면 없다.
    main_checkout: Optional[str] = None
    # 부재의 사유 — 발견됐으면 빈 문자열.
    absence_reason: str = ""
    # 고른 디렉터리의 자격 — 부재면 빈 문자열.
    qualification: str = ""
    # 자격 판정이나 git 이 남긴 근거 한 줄.
    detail: str = ""
    # 자격 판정이 멈춘 디렉터리(``.ln_context`` 자체) — 그 밖에는 없다.
    halted_at: Optional[str] = None
    # 이 해소가 지나온 redirect file — redirect 를 거치지 않았으면 없다.
    redirected_from: Optional[str] = None

    # -------------------------------------------------------------- 생성

    @classmethod
    def discovered(
        cls,
        directory: Path,
        origin: str,
        searched_from: str,
        qualification: Optional[StoreQualification] = None,
        main_checkout: Optional[Path] = None,
    ) -> "StoreResolution":
        """디렉토리 하나를 골랐다 — 그 안의 이름은 관례가 정하고 경로는 정규화한다.

        *qualification* 은 그 디렉터리를 저장소라고 판정한 근거다 — 발견이 넘긴다.
        없이 부르는 자리(시험·직접 조립)는 «이미 저장소로 알고 있는 디렉터리»다.
        """
        canonical = canonical_path(directory)
        return cls(
            origin=origin,
            # 구성원이 WSL 링크면 그 기록이 가리키는 자리를 연다.
            database_path=str(follow_wsl_links(canonical / STORE_FILE_NAME)),
            cache_path=str(follow_wsl_links(canonical / CACHE_FILE_NAME)),
            directory=str(canonical),
            searched_from=searched_from,
            main_checkout=None if main_checkout is None else str(main_checkout),
            qualification="" if qualification is None else qualification.kind,
            detail="" if qualification is None else qualification.detail,
            redirected_from=_redirect_of(qualification),
        )

    @classmethod
    def absent(
        cls,
        searched_from: str,
        reason: str,
        main_checkout: Optional[Path] = None,
        halted: Optional[StoreQualification] = None,
        detail: str = "",
    ) -> "StoreResolution":
        """못 찾았다 — **사유를 반드시 쥔다**(부재는 문장으로 말해야 한다).

        *halted* 는 자격 판정이 멈춘 디렉터리다 — 그 자리와 «무엇이 있었나»를
        문장과 거절의 ``detail`` 이 그대로 나른다.
        """
        return cls(
            origin=ORIGIN_ABSENT,
            database_path=None,
            cache_path=None,
            searched_from=searched_from,
            main_checkout=None if main_checkout is None else str(main_checkout),
            absence_reason=reason,
            detail=detail or ("" if halted is None else halted.detail),
            halted_at=None if halted is None else str(halted.directory),
            redirected_from=_redirect_of(halted),
        )

    # -------------------------------------------------------------- 조회

    def found(self) -> bool:
        """열 저장소가 있는가 — 없으면 조립이 서지 않는다(부재 상태)."""
        return self.origin != ORIGIN_ABSENT

    def repair_first(self) -> bool:
        """이 부재는 세우기 전에 사람이 먼저 봐야 하는 자리인가.

        참이면 «세우는 명령»은 옳은 다음 걸음이 아니다 — 무엇인지 알 수 없는
        ``.ln_context`` 나 프로필 흔적과 섞인 자리에 세우면 잃은 DB 나 반쪽 복사가
        그 밑에 묻히고, git 에게 묻지 못한 자리에 세우면 본
        체크아웃에 이미 선 저장소를 못 본 채 갈라진 기록이 태어난다. 부재 거절과
        세션 주입이 이 물음으로 처방을 가른다.
        """
        return founding_refused(self.absence_reason)

    def opened(self) -> Tuple[str, str]:
        """열 저장소·캐시 경로 한 쌍 — 부재에는 이 자리가 없다.

        부재인 해소에 이걸 물으면 조용히 «빈 경로»를 주지 않고 올린다: 빈
        문자열로 연결을 열면 그 실패는 sqlite의 문면으로만 남는다.
        """
        if self.database_path is None or self.cache_path is None:
            raise ValueError(
                "an absent resolution has no paths to open; ask found() "
                f"first (origin {self.origin})"
            )
        return self.database_path, self.cache_path

    def statement(self) -> str:
        """«어느 저장소를 왜 열었나» 한 문장 — **기동 로그**가 읽는 자리다.

        ★**응답의 칸이 아니다**: 저장소를 못 찾은 거절은 코드
        (``NOT_RECOVERABLE``)와 사유를 값으로 싣고, 이 문장은 우리가 stderr에서
        읽는 관측이라 이 파일이 제자리 영어로 짓는다 — 카탈로그는 도구 설명·세션
        주입·접힘 마커만 진다.
        """
        if self.found():
            where = (
                f"the directory it stands in ({self.searched_from})"
                if self.origin == ORIGIN_HERE
                else f"the main checkout {self.main_checkout}"
            )
            through = (
                f", through the redirect file {self.redirected_from}"
                if self.redirected_from is not None else ""
            )
            return f"Store found at {self.directory}, taken from {where}{through}."
        if self.absence_reason == ABSENT_REDIRECT_UNRESOLVED:
            where = (
                f"cannot be followed ({self.detail})"
                if self.halted_at == self.redirected_from
                else f"points at {self.halted_at}, but {self.detail}"
            )
            return (
                f"There is no store: the redirect file {self.redirected_from} {where}. Correct "
                "the path in that file, or set up the store at the place it names; nothing is "
                "opened in its place and no store is created here."
            )
        if self.absence_reason == ABSENT_EXTERNAL_STORE:
            return f"There is no local store: {self.detail}"
        if self.absence_reason == ABSENT_MULTIPLE_WORKSPACE_STORES:
            return f"There is no single store to open: {self.detail}"
        if self.absence_reason == ABSENT_WORKSPACE_UNRECORDED:
            return f"The store of this conversation is not known: {self.detail}"
        if self.absence_reason == ABSENT_NO_WORKSPACE:
            return f"This conversation has no project folder: {self.detail}"
        if self.absence_reason == ABSENT_STORE_UNREADABLE:
            return (
                f"There is no store: {self.halted_at} is a "
                f"{STORE_DIRECTORY_NAME}/ that cannot be told apart from a "
                f"lost or half-copied store ({self.detail}). Look at that "
                "directory before anything else; nothing is opened in its "
                "place and no store is created there."
            )
        if self.absence_reason == ABSENT_START_UNREADABLE:
            return (
                f"There is no store: the directory it stands in, {self.halted_at}, "
                f"cannot be entered ({self.detail}). Open the directory that link "
                "points to instead; nothing is looked up through it and no store "
                "is created there."
            )
        if self.absence_reason == ABSENT_START_MISSING:
            return (
                f"There is no store: there is no directory at {self.searched_from} "
                f"({self.detail}), so neither its {STORE_DIRECTORY_NAME}/ nor git can "
                "be asked. If that directory was moved or removed, point whatever "
                "recorded it (a profile's project directory, a session's working "
                "directory) at where it is now; nothing is opened in its place and "
                "no store is created there."
            )
        if self.absence_reason == ABSENT_ON_WSL_FILE_SYSTEM:
            return (
                f"There is no store this process opens: {self.halted_at} is a store on WSL's file system, and "
                "Windows does not open a store there directly. Use that project from ln-context inside WSL. "
                "Nothing is opened in its place and no store is created there."
            )
        if self.absence_reason == ABSENT_MIXED_LEGACY:
            return (
                f"There is no store: at {self.halted_at} the traces of an "
                f"older profile home stand beside a store ({self.detail}). "
                "Decide first whether that directory is a project store or "
                "the profile home and move the other role out; nothing is "
                "opened in its place and no store is created there."
            )
        if self.absence_reason == ABSENT_GIT_UNASKED:
            return (
                f"There is no {STORE_DIRECTORY_NAME}/ in {self.searched_from}, "
                "and git could not be asked where the main checkout is "
                f"({self.detail}). "
                "That is not the same as 'not initialised': a store may well "
                "stand in the main checkout. Make git runnable for this "
                "process and try again; nothing is created here meanwhile."
            )
        if self.absence_reason == ABSENT_OUTSIDE_GIT:
            return (
                f"There is no {STORE_DIRECTORY_NAME}/ in {self.searched_from}, "
                "and it is not inside a git repository, so there is no main "
                "checkout to look at either. Create a store here with the "
                "project install command."
            )
        return (
            f"There is no {STORE_DIRECTORY_NAME}/ in {self.searched_from}, nor "
            f"in its main checkout {self.main_checkout}. Run the project "
            "install command in the one that should hold the record."
        )


def founding_refused(reason: str) -> bool:
    """이 부재 사유에서 «세우는 명령»은 처방이 아닌가 — 부재를 나르는 값 전부가 묻는다."""
    return reason in REPAIR_FIRST_REASONS


def _here_of(start: Path) -> StoreQualification:
    """발견의 첫째 자리 — 선 자리의 ``.ln_context``(디렉터리든 redirect file 이든)의 자격. git 은 묻지 않는다."""
    return _qualified(follow_wsl_links(start / STORE_DIRECTORY_NAME))


def discover_store(cwd: Path) -> StoreResolution:
    """cwd 하나 → 해소 하나. **자리 둘만 본다**.

    첫째는 선 자리의 ``.ln_context``, 둘째는 git 이 답한 본 체크아웃의 것뿐이다.
    조상 사슬은 걷지 않으므로 작업공간·홈의 저장소는 어느 경우에도 열리지 않는다.

    부르는 쪽이 자리를 넘겨 주므로 시험이 프로세스의 실제 cwd를 흔들지 않고 이
    결정 전체를 볼 수 있다. 그리고 무대 다섯이 **같은 이 함수를 각자의 자리로**
    부르므로(서버는 ``Path.cwd``, hermes는 세션의 실행위치, 훅은 payload의
    ``cwd``) 저장소가 무대마다 갈리지 않는다.

    ★**경로를 정규화한다**(``resolve``): 심볼릭 링크로 들어온 자리는 링크의
    자리와 실물의 자리가 갈리는데, 둘 중 하나로 정해 두지 않으면 같은 저장소가
    무대마다 다른 문자열로 열린다.
    """
    start = canonical_path(Path(cwd))
    entered = read_entry(start)
    if entered.unfollowable():
        # 선 자리 자체가 따라갈 수 없는 이름이다(Windows 에서 본 WSL 링크 등) — 그
        # 아래도 git 도 물을 수 없으니 여기서 멈추고, 사유를 git 으로 돌리지 않는다.
        logger.error(
            "store discovery stops: %s cannot be entered (%s)", start, entered.reason
        )
        return StoreResolution.absent(
            str(start),
            ABSENT_START_UNREADABLE,
            halted=StoreQualification(QUALIFICATION_UNREADABLE, start, entered.reason),
        )
    missing = _missing_directory(start, entered)
    if missing:
        # 선 자리에 디렉터리가 없다 — 그 아래도 git 도 물을 수 없으니, git 의 실패로
        # 내려보내지 않고 그 자리를 사유로 답한다.
        logger.error("store discovery stops: there is no directory at %s (%s)", start, missing)
        return StoreResolution.absent(
            str(start), ABSENT_START_MISSING, halted=StoreQualification(QUALIFICATION_ABSENT, start, missing)
        )
    here = _here_of(start)
    if _local_on_wsl_file_system(here):
        return _on_wsl_file_system(str(start), here)
    if here.is_store():
        return StoreResolution.discovered(
            here.directory, ORIGIN_HERE, str(start), qualification=here
        )
    if here.halting():
        return _halted(str(start), here)

    checkout = main_checkout_of(start)
    if checkout.unasked():
        return StoreResolution.absent(
            str(start), ABSENT_GIT_UNASKED, detail=checkout.detail
        )
    if checkout.main_checkout is None:
        return StoreResolution.absent(str(start), ABSENT_OUTSIDE_GIT)

    main = canonical_path(checkout.main_checkout)
    if main == start:
        # 여기가 본 체크아웃이다 — 둘째 자리가 첫째와 같으니 더 볼 것이 없다.
        return StoreResolution.absent(
            str(start), ABSENT_HERE_AND_MAIN, main_checkout=main
        )
    theirs = _qualified(follow_wsl_links(main / STORE_DIRECTORY_NAME))
    if _local_on_wsl_file_system(theirs):
        return _on_wsl_file_system(str(start), theirs, main_checkout=main)
    if theirs.is_store():
        return StoreResolution.discovered(
            theirs.directory,
            ORIGIN_MAIN_CHECKOUT,
            str(start),
            qualification=theirs,
            main_checkout=main,
        )
    if theirs.halting():
        return _halted(str(start), theirs, main_checkout=main)
    return StoreResolution.absent(
        str(start), ABSENT_HERE_AND_MAIN, main_checkout=main
    )


def main_checkout_for(cwd: Path) -> GitCheckout:
    """설치기가 «여기가 본 체크아웃인가»를 묻는 문 — 발견과 **같은 부품**을 쓴다.

    규칙을 두 벌로 적으면 그중 하나는 반드시 낡는다.
    """
    return main_checkout_of(canonical_path(Path(cwd)))


def canonical_path(path: Path) -> Path:
    """정규 경로 — 심링크를 지나 한 자리로 모은다.

    없는 경로도 답해야 하므로 ``strict`` 를 쓰지 않는다: 아직 만들어지지 않은
    저장소 파일의 자리도 이 함수를 지난다.

    Windows 의 ``resolve`` 는 WSL 이 만든 링크(LX reparse)를 링크로 보지 않으므로,
    그 기록을 읽어 따라가는 것까지가 이 정규화다 — 경로의 중간 이름이
    그 링크여도 같은 한 자리로 모인다.
    """
    resolved = Path(path).resolve()
    followed = follow_wsl_links(resolved)
    return resolved if followed == resolved else followed.resolve()


# ------------------------------------------------------------------ 잔손


def _missing_directory(start: Path, entered: EntryReading) -> str:
    """선 자리에 디렉터리가 없는 사유 — 디렉터리가 서 있으면 빈 글."""
    if entered.absent():
        return "nothing is there"
    if not os.path.isdir(start):
        return "it is not a directory"
    return ""


def _redirect_of(qualification: Optional[StoreQualification]) -> Optional[str]:
    """판정이 지나온 redirect file 의 자리 — 없으면 ``None``."""
    if qualification is None or qualification.redirected_from is None:
        return None
    return str(qualification.redirected_from)


def _qualified(candidate: Path) -> StoreQualification:
    """후보 하나의 자격 — 멈추는 자리는 크게 적는다(본문은 읽지 않는다)."""
    qualification = qualify_store_directory(candidate)
    if qualification.halting():
        logger.error("store discovery stops at %s", qualification.statement())
    return qualification


def _local_on_wsl_file_system(qualification: StoreQualification) -> bool:
    """WSL 파일 시스템 위의 로컬 저장소인가 — Windows 는 그것을 직접 열지 않는다.

    """
    return (qualification.kind == QUALIFICATION_LOCAL
            and wsl_share_of(str(qualification.directory)) is not None)


def _on_wsl_file_system(
    searched_from: str,
    qualification: StoreQualification,
    main_checkout: Optional[Path] = None,
) -> StoreResolution:
    """무엇이 열기 전에 그 저장소를 거절한다 — 사유와 갈 길을 싣는다."""
    logger.error(
        "store discovery stops at %s: a local store on WSL's file system, which Windows does not open directly "
        "— use it from ln-context inside WSL why=store_on_wsl_file_system",
        qualification.directory,
    )
    return StoreResolution.absent(
        searched_from, ABSENT_ON_WSL_FILE_SYSTEM, main_checkout=main_checkout, halted=qualification
    )


def _halted(
    searched_from: str,
    qualification: StoreQualification,
    main_checkout: Optional[Path] = None,
) -> StoreResolution:
    """자격 판정이 멈춘 자리 — 사유를 갈라 부재로 답한다.

    redirect 를 따라와 멈춘 것은 대상이 무엇이었든 ``redirect_unresolved`` 다 — 고칠 자리가 그 file 이기
    때문이다.
    """
    if qualification.kind == QUALIFICATION_EXTERNAL:
        # redirect 를 거쳐 닿았어도 사유는 그 자리의 소유다 — 고칠 것은 redirect file 이 아니다.
        reason = ABSENT_EXTERNAL_STORE
    elif qualification.redirected_from is not None:
        reason = ABSENT_REDIRECT_UNRESOLVED
    elif qualification.kind == QUALIFICATION_MIXED_LEGACY:
        reason = ABSENT_MIXED_LEGACY
    else:
        reason = ABSENT_STORE_UNREADABLE
    return StoreResolution.absent(
        searched_from, reason, main_checkout=main_checkout, halted=qualification
    )


__all__ = [
    "ABSENT_EXTERNAL_STORE",
    "ABSENT_GIT_UNASKED",
    "ABSENT_HERE_AND_MAIN",
    "ABSENT_MIXED_LEGACY",
    "ABSENT_MULTIPLE_WORKSPACE_STORES",
    "ABSENT_NO_WORKSPACE",
    "ABSENT_ON_WSL_FILE_SYSTEM",
    "ABSENT_OUTSIDE_GIT",
    "ABSENT_REDIRECT_UNRESOLVED",
    "ABSENT_START_MISSING",
    "ABSENT_START_UNREADABLE",
    "ABSENT_STORE_UNREADABLE",
    "ABSENT_WORKSPACE_UNRECORDED",
    "CACHE_FILE_NAME",
    "DISCOVERY_NARRATION",
    "DOMAIN_FILE_NAME",
    "LOCAL_STORE_MARKER_NAME",
    "ORIGIN_ABSENT",
    "ORIGIN_HERE",
    "ORIGIN_MAIN_CHECKOUT",
    "REPAIR_FIRST_REASONS",
    "STORE_DIRECTORY_NAME",
    "STORE_FILE_NAME",
    "StoreResolution",
    "canonical_path",
    "discover_store",
    "founding_refused",
    "main_checkout_for",
]
