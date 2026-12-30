"""worktree_choice — 워크트리에서 저장소를 어디에 둘 것인가의 판단 한 자리.

★**기본값이 없다.** 워크트리는 «본 체크아웃의 기록을 그대로 잇는 자리»일 수도,
«제 기록을 따로 쌓는 자리»일 수도 있고 둘 다 정당하다. 코드가 한쪽을 골라 주면
고르지 않은 쪽은 조용히 사라진다 — 본 체크아웃에 node가 가득한 프로젝트의
워크트리에 빈 저장소가 서면, 도구는 전부 정상으로 답하는데 검색만 아무것도 못
찾는 상태가 된다. 실패로 보이지 않는 실패라 더 나쁘다. 그래서 이
모듈은 **고르지 않는다**: 사람이 두 인자 중 하나를 말해야 하고, 말하지 않으면
설치기가 멈춘다.

★기능 ⊥ 제약: 자리를 세우는 일은 :mod:`~lncontextservice.installer.
project_wiring` 이 지고, 이 모듈은 «세워도 되는가»만 판단한다. 의존은 제약에서
기능으로만 흐르므로 이 모듈을 통째로 빼면 설치기는 옛 동작(언제나 세운다)으로
돌아간다.

★git 판정을 여기서 다시 짜지 않는다 — 발견이 쓰는 :func:`~lncontextservice.surface.
store_discovery.main_checkout_for` 를 그대로 부른다. 규칙이 두 벌이면 그중 하나는
반드시 낡는다.

★**물음의 자리는 워크트리가 아니라 «본 체크아웃이 아닌 모든 자리»다**:
발견이 조상 걷기를 버리고 «선 자리 → 본 체크아웃» 둘만 보게 되면서,
linked worktree 와 본 체크아웃의 하위 폴더와 서브모듈은 **같은 사정**이 되었다 —
셋 다 제 ``.ln_context`` 가 없으면 본 체크아웃의 기록을 읽는다. 그러니 그 자리에
저장소를 세우는 것은 셋 다 «본 체크아웃의 기록에서 갈라져 나온다»는 뜻이고, 옛
판이 워크트리에만 묻던 물음을 이제 그 전부에 묻는다. 본 체크아웃 자신과 git 밖의
자리만 묻지 않고 세운다.

★**git 에게 묻지 못한 자리에는 세우지 않는다**:
묻지 못한 것은 «git 밖»이 아니다. 그 자리에 세우면 본 체크아웃에 이미 선 기록과
갈라진 별도 저장소가 태어난다 — 발견이 같은 사정을 부재로 답하며 git 을 먼저
실행 가능하게 하라고 말하는 동안에.

★**프로필 자리에는 프로젝트를 세우지 않는다**:
선택된 프로필 홈이 이 자리이거나 이 자리가 프로필 홈 안이면 역할 충돌로 거절한다
— 이름이 아니라 실제 자리(정규 경로와 역할 표식)로 본다.

★**«이미 있다»는 디렉터리가 아니라 자격이 답한다**: git 이
워크트리마다 실어 나른 ``.ln_context/`` 껍데기(``.gitignore``·``domain.json``
뿐)는 독립 저장소가 아니다 — 옛 판은 그 껍데기를 «이미 제 저장소가 있다»로
읽어 인자 없이 종료 0으로 지나갔고, 그 워크트리는 본 저장소를 잃었다.
이제 껍데기는 «없음»이라 종전의 귀속 선택을 요구하고, 진짜 독립
저장소가 있는 자리에 ``--use-main-store`` 를 말하면 선택 충돌로 거절하며(무엇도
지우지 않는다), 무엇인지 알 수 없는 디렉터리나 프로필 흔적이 선 자리에는 어느
인자로도 세우지 않는다.

★**거절은 원인과 조치를 단다**: 거절마다 :class:`Refusal` 하나 — 지금의 문단(상세)과,
설치기의 [failed] 줄 아래 설 원인 줄·조치 줄이다. 문단만 두면 오류 구획에서 표지도 원인·조치도 없이 서고 끝 줄의
오류 수에도 들지 않는다.
"""

from __future__ import annotations

from lninstallbase.installer_names import MAKE_OWN_STORE, USE_MAIN_STORE, USE_STORE, help_command
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from lnportableio.git_checkout import GitCheckout
from lncontext.store.store_discovery import (
    STORE_DIRECTORY_NAME,
    canonical_path,
    main_checkout_for,
)
from lnprofilehome.profile_place import ENV_PROFILE_HOME, PROFILE_ROLE_MARKER_NAME, role_marker_fault
from lncontext.store.store_qualification import (
    QUALIFICATION_ABSENT,
    QUALIFICATION_EXTERNAL,
    QUALIFICATION_LEGACY_PROFILE,
    StoreQualification,
    qualify_store_directory,
)


# WSL 파일 시스템 위 저장소의 갈 길 — 새 저장소 거절·발견 불일치 거절·--use-store 대상 거절이 함께 쓰는 한
# 문면.
WSL_FILE_SYSTEM_ACTION = (
    "run the project command from ln-context inside WSL and use this project from WSL only; one store cannot be shared "
    "between Windows and WSL"
)


@dataclass(frozen=True)
class SiteSituation:
    """이 자리의 기록이 본 체크아웃의 것인가, 그곳에 저장소가 있는가, git 은 답했는가.

    ``main_checkout`` 은 **이 자리와 다른** 본 체크아웃일 때만 실린다: 본 체크아웃
    자신에 서 있으면 물을 것이 없고, git 밖에서도 없다. 그 하나로 «여기에 세우면
    갈라지는가»가 갈린다.
    """

    main_checkout: Optional[Path]
    main_store: Optional[Path]
    # git 에게 묻지 못한 자리 — «git 밖»이 아니라 «모른다»다.
    git_unasked: bool = False
    # 왜 못 물었나 — 거절 문면이 그대로 나른다.
    git_detail: str = ""
    # 본 체크아웃의 ``.ln_context`` 자격 — 있는데 저장소가 아닌 것을 가른다.
    main_qualification: Optional[StoreQualification] = None

    def record_belongs_to_main(self) -> bool:
        """제 저장소가 없으면 이 자리의 기록은 본 체크아웃의 것인가."""
        return self.main_checkout is not None

    def main_carries_store(self) -> bool:
        """본 체크아웃이 이미 저장소를 갖고 있는가."""
        return self.main_store is not None


def examine(root: Path) -> SiteSituation:
    """*root* 의 git 사정 — 판단하지 않고 사실만 답한다."""
    return situation_of(main_checkout_for(root), root)


def situation_of(checkout: GitCheckout, root: Path) -> SiteSituation:
    """git 의 답 → 설치기의 사정 값. 묻지 못한 것은 그대로 실린다."""
    if checkout.unasked():
        return SiteSituation(
            None, None, git_unasked=True, git_detail=checkout.detail
        )
    main = checkout.main_checkout
    if main is None or canonical_path(main) == canonical_path(root):
        # git 밖이거나, 여기가 본 체크아웃 자신이다 — 어느 쪽도 갈라질 기록이 없다.
        return SiteSituation(None, None)
    main = canonical_path(main)
    qualification = qualify_store_directory(main / STORE_DIRECTORY_NAME)
    return SiteSituation(
        main,
        qualification.directory if qualification.is_store() else None,
        main_qualification=qualification,
    )


# 종료 코드 — 설치기의 약속 그대로다(0 돌았다 · 1 실패 · 2 사용법).
EXIT_USAGE = 2
EXIT_FAILED = 1


@dataclass(frozen=True)
class Refusal:
    """거절 하나 — 그 문단(*text*)과 [failed] 줄의 원인·조치. ``str`` 은 문단이다."""

    text: str
    cause: str
    action: str

    def __str__(self) -> str:
        return self.text


@dataclass(frozen=True)
class ChoiceVerdict:
    """판정 하나 — 저장소를 세울 것인가, 아니면 무엇을 말해야 하는가.

    거절일 때 종료 코드까지 여기서 진다. 인자를 말하지 않은 것은 사용법이
    틀린 것이고, 본 체크아웃에 읽을 저장소가 없는 것은 상태가 안 맞는 것이라
    두 코드가 갈리는데, 그 판단이 부르는 쪽으로 흩어지면 한쪽이 낡는다.
    """

    make_store: bool
    uses_main_store: bool = False
    refusal: Optional[Refusal] = None
    exit_code: int = 0

    def refused(self) -> bool:
        return self.refusal is not None


def role_conflict(root: Path, profile_home: Path) -> Optional[Refusal]:
    """이 프로젝트 자리가 프로필 홈과 역할이 겹치는가 — 겹치면 그 문면.

    셋을 본다: 선택된 프로필 홈이 이 자리의 ``.ln_context`` 자체인가
    (별칭·심볼릭 링크를 지나 정규 경로로), 그 프로필 홈 **안**에 이 프로젝트가
    서는가, 그리고 조상 어딘가의 프로필 홈(역할 표식이 선 자리) 안에 있는가.
    ``~/.ln_context`` 라는 **이름만으로는** 막지 않는다 — 홈 디렉터리의 프로젝트는
    정당하고, 보호하는 것은 실제 프로필 자리뿐이다.
    """
    site = (root / STORE_DIRECTORY_NAME).resolve()
    profile = Path(profile_home).resolve()
    if site == profile:
        return _same_place(site)
    if _inside(root.resolve(), profile):
        return _inside_profile(root.resolve(), profile)
    marked = _marked_profile_above(root.resolve())
    if marked is not None:
        return _inside_profile(root.resolve(), marked)
    return None


def _inside(candidate: Path, container: Path) -> bool:
    try:
        candidate.relative_to(container)
    except ValueError:
        return False
    return True


def _marked_profile_above(root: Path) -> Optional[Path]:
    """조상 가운데 역할 표식이 선 프로필 홈 — 없으면 ``None``."""
    for directory in (root, *root.parents):
        if role_marker_fault(directory / PROFILE_ROLE_MARKER_NAME) is None:
            return directory
    return None


def _same_place(site: Path) -> Refusal:
    return Refusal((
        f"refused — {site} is this environment's ln-context profile home (the "
        "place for credentials and server profiles), so a project store cannot "
        "stand there too.\n"
        "\n"
        "Nothing was created. Run the project command in a project directory, "
        f"or point {ENV_PROFILE_HOME} somewhere else before initialising here."
    ), cause=f"the selected profile home resolves to {site}, the place this project's store would stand",
        action=f"run the project command in a project directory, or point {ENV_PROFILE_HOME} somewhere else first")


def _inside_profile(root: Path, profile: Path) -> Refusal:
    return Refusal((
        f"refused — {root} stands inside the profile home {profile}, which "
        "holds this environment's credentials and server profiles.\n"
        "\n"
        "Nothing was created. A project store there would put two roles in one "
        "place; initialise the project outside the profile home."
    ), cause=f"{root} is inside the profile home {profile}",
        action="run the project command in a project directory outside that profile home")


def judge(
    situation: SiteSituation, site: StoreQualification, choice: Optional[str]
) -> ChoiceVerdict:
    """무엇을 할지 정한다 — 본 체크아웃이 따로 있는데 인자가 없으면 거절한다.

    *site* 는 이 자리의 ``.ln_context`` 자격이다. 저장소(DB·표식·접속 설정)면
    이 자리의 귀속은 이미 정해져 있어 인자를 다시 요구하지 않는다 — 다시
    요구하면 «재실행은 언제나 안전하다»가 깨진다. 껍데기·부재는 «없음»이다.
    """
    site_exists = site.is_store()
    if site.kind == QUALIFICATION_EXTERNAL:
        # 다른 서버가 소유하거나 다른 배포판이 봉인한 저장소 — 사유와 조치가 판정에 있다.
        return ChoiceVerdict(
            False, uses_main_store=False,
            refusal=_external_store(site), exit_code=EXIT_FAILED
        )
    if site.halting():
        # 무엇인지 알 수 없는 디렉터리 · 프로필 흔적과 저장소의 혼재 — 어느
        # 인자로도 세우지 않는다: 그 위에 세우면 잃은 DB 나
        # 반쪽 복사가 그 밑에 묻힌다.
        return ChoiceVerdict(
            False, uses_main_store=False,
            refusal=_site_unreadable(site), exit_code=EXIT_FAILED
        )
    if site.kind == QUALIFICATION_LEGACY_PROFILE:
        # 프로필 홈(전역 설정 자리)에는 프로젝트 저장소를 세우지 않는다
        # 세우면 그 자리가 곧 혼재가 되어 발견이 멈춘다.
        return ChoiceVerdict(
            False, uses_main_store=False,
            refusal=_profile_home(site), exit_code=EXIT_FAILED
        )
    if situation.git_unasked and not site_exists:
        # git 에게 묻지 못한 자리에는 세우지 않는다 — 어느 인자를
        # 말했든 같다. 세우면 그 순간 본 체크아웃과 갈라진 별도 기록이 태어난다.
        return ChoiceVerdict(
            False, uses_main_store=False,
            refusal=_git_unasked(situation), exit_code=EXIT_FAILED
        )
    if site_exists and situation.record_belongs_to_main() and _redirects_to_main_store(situation, site):
        # 이 자리의 redirect 가 이미 본 저장소를 가리킨다 — 어느 말로 다시 돌려도 같은 기록이라 무동작이다
        # 재실행 안전).
        return ChoiceVerdict(make_store=False)
    if site_exists and situation.record_belongs_to_main() and choice == USE_MAIN_STORE:
        # 진짜 독립 저장소가 있는데 본체를 쓰라고 한다 — 선택 충돌이다.
        # 조용히 무동작으로 지나가면 «본체를 쓴다»는 거짓 문장이 나가고,
        # 지우는 것은 이 명령의 일이 아니다.
        return ChoiceVerdict(
            False, uses_main_store=False,
            refusal=_choice_conflict(situation, site), exit_code=EXIT_FAILED
        )
    if not situation.record_belongs_to_main() or site_exists:
        # «만들지 않는다»가 여기서는 «이미 있다»는 뜻이지 «본체를 쓴다»가
        # 아니다. 두 뜻을 한 값에 겹치면 이미 제 저장소를 가진 자리에 «본체를
        # 연다»는 거짓 문장이 나간다.
        return ChoiceVerdict(make_store=not site_exists)
    if choice == MAKE_OWN_STORE:
        return ChoiceVerdict(make_store=True)
    if choice == USE_MAIN_STORE:
        if not situation.main_carries_store():
            return ChoiceVerdict(
                False, uses_main_store=False,
                refusal=_no_main_store(situation), exit_code=EXIT_FAILED
            )
        return ChoiceVerdict(make_store=False, uses_main_store=True)
    return ChoiceVerdict(
        False, uses_main_store=False,
        refusal=_unstated(situation, site), exit_code=EXIT_USAGE
    )


def _unstated(situation: SiteSituation, site: StoreQualification) -> Refusal:
    """인자가 없다 — 두 갈래와 그 결과를 그 자리에서 전부 말한다."""
    main = situation.main_checkout
    carried = (
        f"It already has a store at {situation.main_store}."
        if situation.main_carries_store()
        else _main_without_store(situation)
    )
    shell = (
        f"  Here, {site.directory} holds only what git carried along "
        f"({site.detail}) — that is not a store of its own.\n"
        if site.kind != QUALIFICATION_ABSENT
        else ""
    )
    return Refusal((
        "refused — this directory is not the main checkout of its git "
        "repository, and where its record belongs is not something this "
        "command may decide.\n"
        f"  main checkout: {main}\n"
        f"  {carried}\n"
        f"{shell}"
        "\n"
        "Say which one you mean:\n"
        f"  {USE_MAIN_STORE}   almost always this one. This directory reads "
        "and writes the\n"
        "      main checkout's store; no store is created here. To keep the "
        "work of this\n"
        "      directory apart, open a new generation inside that one store "
        "rather than\n"
        "      splitting the store: the unresolved-work map then shows only "
        "the generation\n"
        "      you are in, while search still reaches every branch.\n"
        f"  {MAKE_OWN_STORE}   a separate, empty store here, blind to the "
        "main checkout's\n"
        "      nodes and unable to cite them. Rarely the answer for a "
        "worktree of the same\n"
        "      project — it fits when this directory is really a different "
        "project.\n"
        f"  {USE_STORE} <path>   this directory's record lives in the store of "
        "<path> (a project\n"
        "      directory or its .ln_context); .ln_context here becomes a "
        "redirect file to it.\n"
        "\n"
        "Creating one here silently would cut this directory off from the "
        "record already standing in the main checkout: every tool would "
        "keep answering, and only the searches would come back empty.\n"
        "\n"
        f"Do not copy the main checkout's {STORE_DIRECTORY_NAME}/ into this "
        "directory by hand. A copy is not a shared record: from the moment "
        "it is made, the two stores hand the same number to different "
        "content, and nothing merges them back. Pass "
        f"{USE_MAIN_STORE} to share the one that already exists, or "
        f"{MAKE_OWN_STORE} to start an empty one here."
    ), cause=f"this directory is not the main checkout ({main}) and the command was given none of {USE_MAIN_STORE}, "
             f"{MAKE_OWN_STORE} or {USE_STORE} <path>",
        action=f"run the same command again with {USE_MAIN_STORE} (almost always right: it shares the main checkout's "
               f"record), {MAKE_OWN_STORE} (a separate, empty record) or {USE_STORE} <path> (another store) — the "
               "lines below say what each does")


def _git_unasked(situation: SiteSituation) -> Refusal:
    """git 에게 묻지 못했다 — 세우지 않고 git 을 먼저 세우라고 말한다."""
    return Refusal((
        "refused — git could not be asked where this checkout's main working "
        f"tree is ({situation.git_detail}), so it is not known whether this "
        "directory shares a main checkout's record.\n"
        "\n"
        "That is not the same as being outside git. No store is created "
        "here: one created now would be a separate record cut off from the "
        "main checkout this directory may belong to. Make git runnable for "
        "this command, then run it again."
    ), cause=f"git could not be asked where this checkout's main working tree is — {situation.git_detail}",
        action="make git runnable for this command (on PATH, a readable repository), then run the project command "
               "again")


def _no_main_store(situation: SiteSituation) -> Refusal:
    """본체를 쓰겠다는데 본체에 저장소가 없다 — 세울 자리는 본체다."""
    return Refusal((
        f"refused — {USE_MAIN_STORE} was given, but the main checkout has "
        f"no store to read.\n"
        f"  main checkout: {situation.main_checkout}\n"
        f"  {_main_without_store(situation)}\n"
        "\n"
        "Run the project command in the main checkout first, or pass "
        f"{MAKE_OWN_STORE} to keep the record in this directory instead."
    ), cause=f"{USE_MAIN_STORE} was given, but the main checkout {situation.main_checkout} has no store — "
             f"{_main_without_store(situation)}",
        action=f"run the project command in the main checkout {situation.main_checkout} first and then here again "
               f"with {USE_MAIN_STORE}, or run it here with {MAKE_OWN_STORE}")


def _main_without_store(situation: SiteSituation) -> str:
    """본체에 저장소가 없다 — 디렉터리조차 없는지, 있는데 무엇인지를 가른다."""
    qualification = situation.main_qualification
    if qualification is None or qualification.kind == QUALIFICATION_ABSENT:
        return f"It has no {STORE_DIRECTORY_NAME}/ yet."
    if qualification.halting():
        return (
            f"Its {STORE_DIRECTORY_NAME}/ cannot be told apart from a lost or "
            f"half-copied store ({qualification.detail}) — look at it first."
        )
    return (
        f"Its {STORE_DIRECTORY_NAME}/ is not a store ({qualification.detail})."
    )


def _redirects_to_main_store(situation: SiteSituation, site: StoreQualification) -> bool:
    """이 자리의 ``.ln_context`` 가 본 체크아웃의 저장소를 가리키는 redirect 인가."""
    main_store = situation.main_store
    return (site.redirected_from is not None and main_store is not None
            and canonical_path(site.directory) == canonical_path(main_store))


def _external_store(site: StoreQualification) -> Refusal:
    """이 배포판이 열지 않는 저장소다 — 판정의 문장이 사유와 조치를 함께 말한다."""
    return Refusal(
        f"refused — {site.directory} holds a store this edition does not open: {site.detail}",
        cause=site.detail,
        action="ask the person which edition of ln-context keeps this record, then take the matching way the cause "
               "names; nothing here needs undoing")


def _site_unreadable(site: StoreQualification) -> Refusal:
    """이 자리의 ``.ln_context`` 가 무엇인지 알 수 없다 — 세우지 않는다."""
    if site.redirected_from is not None:
        return _redirect_unfollowable(site)
    return Refusal((
        f"refused — {site.directory} exists but is neither a store nor only "
        f"what git or an older profile home leaves behind ({site.detail}).\n"
        "\n"
        "It may be a store whose database was lost, or a half copy. No store "
        "is created over it and nothing in it is changed: look at that "
        "directory, move what does not belong there, and run this command "
        "again."
    ), cause=f"{site.directory} is neither a store nor what git or an older profile home leaves behind — {site.detail}",
        action=f"ask the person what {site.directory} holds before touching it (it may be a store whose database was "
               "lost); once what does not belong there is moved out, run the project command again")


def _redirect_unfollowable(site: StoreQualification) -> Refusal:
    """이 자리의 ``.ln_context`` 는 따라갈 수 없는 redirect file 이다 — 그 file 과 사유를 말한다)."""
    file = site.redirected_from
    # 대상은 정규 경로로 말한다 — 한 저장소는 한 문자열이다.
    where = site.detail if site.directory == file else f"it points at {canonical_path(site.directory)}, but {site.detail}"
    return Refusal((
        f"refused — the redirect file {file} cannot be followed: {where}.\n"
        "\n"
        "Nothing is created here and the file is left as it is: correct the path in it, or set up the store at the "
        "place it names, and run this command again."
    ), cause=f"{file} is a redirect file that discovery cannot follow — {where}",
        action=f"correct the path in {file}, or run the project command at the place it names so a store stands "
               "there, then run this command again")


def _profile_home(site: StoreQualification) -> Refusal:
    """이 자리의 ``.ln_context`` 는 프로필 홈이다 — 프로젝트 저장소를 세우지 않는다."""
    return Refusal((
        f"refused — {site.directory} is this machine's ln-context profile "
        f"home ({site.detail}), the private place for credentials and server "
        "profiles, not a project store.\n"
        "\n"
        "No store is created in it. Run the project command in a project "
        "directory instead; a store above your projects catches every "
        "uninitialised directory beneath it."
    ), cause=f"{site.directory} is this machine's ln-context profile home ({site.detail})",
        action="run the project command in a project directory instead")


def _choice_conflict(situation: SiteSituation, site: StoreQualification) -> Refusal:
    """본체를 쓰라는데 이 자리에 진짜 독립 저장소가 있다 — 지우지 않고 거절."""
    if site.redirected_from is not None:
        # 다른 저장소를 가리키는 redirect — 그 사실과 대상을 정규 경로로 말한다).
        target = canonical_path(site.directory)
        return Refusal((
            f"refused — {USE_MAIN_STORE} was given, but this directory's {STORE_DIRECTORY_NAME} is a redirect file "
            f"({site.redirected_from}) to another store, {target}.\n"
            f"  main checkout: {situation.main_checkout}\n"
            "\n"
            "Nothing is changed. To share the main checkout's record instead, point the redirect at "
            f"{situation.main_store} or remove it, and run this command again."
        ), cause=f"{USE_MAIN_STORE} was given, but {site.redirected_from} redirects to {target}, not to the "
                 f"main checkout's store {situation.main_store}",
            action=f"ask the person which record this directory keeps: to keep the redirect, run the project command "
                   f"again without {USE_MAIN_STORE}; to share the main checkout's, they point {site.redirected_from} "
                   f"at {situation.main_store} (or remove it) and the command runs again with {USE_MAIN_STORE}")
    return Refusal((
        f"refused — {USE_MAIN_STORE} was given, but this directory already "
        f"has a store of its own at {site.directory} ({site.detail}).\n"
        f"  main checkout: {situation.main_checkout}\n"
        "\n"
        "Nothing is deleted. To share the main checkout's record, move this "
        f"directory's {STORE_DIRECTORY_NAME}/ aside yourself (its nodes are "
        "not merged by this command; the recovery merge brings them over — "
        f"{help_command('backup')}) and run this command again with "
        f"{USE_MAIN_STORE}. To keep this separate record, run it without "
        "that argument."
    ), cause=f"{USE_MAIN_STORE} was given, but {site.directory} is a store of its own ({site.detail})",
        action="ask the person which record this directory keeps: to keep its own, run the project command again "
               f"without {USE_MAIN_STORE}; to share the main checkout's, they move {site.directory} aside first "
               f"(its nodes are not merged) and the command runs again with {USE_MAIN_STORE}")
