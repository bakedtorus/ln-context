"""claude_hook_wiring — CC 세션 연속 공급 훅 넷의 프로젝트 층 배선.

훅 넷이 하는 일은 기능을 더하는 것이 아니라 **세션과 세션 사이·압축 앞뒤의
이어짐을 잇는** 것이다: ``PostToolUse`` 가 만진 파일을 적고, ``SessionStart`` 가
열린 잎의 지도와 그 목록을 공급하며, ``PreCompact`` 의 둘이 각각 압축 표식을 찍고
(:mod:`~lncontextservice.surface.cc_precompact_hook` · 소비자는 MCP 서버) 보존 지시를
낸다(:mod:`~lncontextservice.hooks.pre_compact` · 소비자는 압축기).

★**사용자 전역 설정에 산다**: Codex 의 ``~/.codex/hooks.json`` 처럼 ``~/.claude/settings.json`` 에
``ln-context-hook --global <모듈>`` 그룹으로 서서, 본 체크아웃·worktree·clone 어디서 띄운 세션이든 훅이 돈다. 저장소가
닿지 않는 자리의 비용은 launcher 의 fast fail 이 파이썬 앞에서 끊는다(:mod:`.hook_gate`). 프로젝트 자리의 기입
(:func:`install_claude_hooks`)은 옛 배선의 판정 재료로 남고, 프로젝트 층은 :func:`report_project_hooks` 로 알리기만 한다.

★**항목은 OS 중립이고 기계 값은 launcher 가 진다**: 프로젝트 폴더는 맥과 Windows
VM 이 같은 파일로 볼 수 있으므로 ``settings.json`` 의 훅 항목에는 인터프리터 경로도
소스 경로도 셸 변수도 실을 수 없다. 항목은 ``ln-context-hook <모듈>`` 한 줄이고, 그
이름의 실물(sh 와 ``.cmd``)은 전역 설치기가 기계마다 제 파이썬의 스크립트 디렉터리에
쓴다(:mod:`~lncontextservice.installer.launcher_wiring`). 그래서 이 파일은 프로젝트와 함께
공유돼도(git 추적) 어느 기계에서나 같은 뜻이다. 한때 기계별 파일(``settings.local.
json``)에 절대경로 항목을 두었는데 그 파일도 공유 폴더에서는 같은 파일이다 — 그
자리에 남은 우리 그룹은 이 설치기가 **걷어 낸다**(남의 그룹·남의 키는 그대로).
Claude Code 는 두 파일의 훅을 모두 돌리므로 안 걷으면 같은 훅이 두 번 돈다.

★**사용자 소유의 파일이라는 것은 안 고칠 이유가 아니다**: ``~/.codex/hooks.json``
도 똑같이 사용자의 것이고 그쪽은 자동으로 선다(:mod:`~lncontextservice.installer.
codex_hook_wiring`). 안 고치는 것은 «남이 적어 둔 값»이지 «남의 파일»이 아니다 —
그래서 이 모듈은 파일을 열되 **우리 그룹만** 얹고 나머지는 한 글자도 안 건드린다.

★**동일·부재·상이 셋**: 우리 모듈을 부르는 그룹이 없으면 기입, 정확히 같으면
무동작, 있는데 다르면 덮지 않고 차이를 보고한다. 같은 명령이 두 번 서면 훅이 매
호출·매 세션·매 압축마다 중복으로 도므로 «비슷한 것»을 부재로 치지 않는다. 세
이벤트 중 하나라도 «상이»면 **아무것도 쓰지 않는다** — 반쯤 얹은 배선은 사람이
조정해 둔 자리와 우리 자리가 섞인 파일을 남긴다.

★**자리는 인자로 받는다**: 판정(:func:`judge_claude_hooks`)은 내용 하나만 받는
순수 함수이고, 파일을 만지는 :func:`install_claude_hooks` 도 프로젝트 디렉터리를
인자로 받는다. 이 모듈은 ``Path.cwd``·``Path.home``·``os.environ`` 을 읽지
않는다 — 읽는 순간 «격리해서 불렀다»가 «격리된 자리에 쓴다»를 보증하지 못하게
된다(``codex mcp add`` 가 실 ``~/.codex`` 를 덮은 자리가 정확히 그것이었다).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from lninstallbase.host_places import CLAUDE_DIRECTORY_NAME, CLAUDE_SETTINGS_NAME, default_claude_settings
from lncontextservice.installer.hook_gate import GLOBAL_FLAG
from lncontextservice.hooks import (
    claude_post_tool_use,
    claude_prompt_recall,
    claude_reminder,
    post_tool_use,
    pre_compact,
    session_start,
)
from lncontextservice.hooks.post_tool_budget import HOST_TIMEOUT_SECONDS
from lncontextservice.installer.post_tool_merge import (
    LegacyRole,
    execution_identity,
    handler_is_issued,
    judge_unified,
    merged_groups,
)
from lncontextservice.installer.claude_wiring import BACKUP_INFIX
from lninstallbase.config_verdict import (
    STATE_SAME,
    STATE_STALE,
    ConfigVerdict,
    compare_entry,
    upgraded,
)
from lninstallbase.install_outcome import InstallOutcome
from lncontextservice.installer.wiring_intent import (
    LAUNCHER_COMMAND_MARK,
    LAUNCHER_NAME,
    WiringIntent,
)
from lncontextservice.surface import cc_precompact_hook
from lnportableio.preserved_text import encode_in_line_ending, line_ending_of_file
from lnportableio.replacing_file import DURABILITY_NONE, MODE_FROM_UMASK, replace_bytes
from lnportableio.text_file import read_text


# 우리 핸들러에서 **설치기가 소유한** 칸 — 기계 유래의 명령 줄. 옛 판의 절대경로
# 문면이나 exec 형태(``args``)가 남아 있으면 «낡음»으로 제자리에서 갈아 쓴다.
# timeout·statusMessage 는 사람이 조정할 수 있는 칸이라 여기 없다.
HANDLER_OWNED_KEYS: Tuple[str, ...] = ("hooks[*].command", "hooks[*].args")
# 한때 절대경로 항목을 두던 기계별 자리 — 우리 그룹이 남아 있으면 걷어 낸다(두 번
# 돌지 않게). 공유 폴더에서는 이 파일도 같은 파일이라 기계별이 아니었다.
CLAUDE_LOCAL_SETTINGS_NAME = "settings.local.json"
HOOKS_KEY = "hooks"

# 모든 호출·모든 세션·모든 압축에 선다 — 이 훅들이 고를 도구가 없다.
MATCHER = "*"

# 보고가 이 자리를 부르는 이름 — 설치기의 표준출력이라 문면 카탈로그가 아니라
# 여기에 산다(카탈로그가 지는 것은 도구 설명·세션 주입 산문·접기 표식뿐이다).
WHERE = "Claude Code project hooks"
# 사용자 전역 설정의 훅 — 결과 줄의 자리 이름.
USER_WHERE = "Claude Code user hooks"


@dataclass(frozen=True)
class UserHookIntent(WiringIntent):
    """사용자 훅 설정의 기대값 — 핸들러 명령만 ``ln-context-hook --global <모듈>`` 이다.

    판정·기입 함수는 :meth:`WiringIntent.hook_command_neutral` 한 자리에서 명령을 읽으므로, 그 자리만 바꾼 이
    값 하나로 프로젝트 자리와 같은 판정이 사용자 자리에서 선다.
    """

    @classmethod
    def of(cls, intent: WiringIntent) -> "UserHookIntent":
        return cls(**{field.name: getattr(intent, field.name) for field in fields(intent)})

    def hook_command_neutral(self, module: str) -> str:
        return self.hook_command_global(module)


@dataclass(frozen=True)
class HookHandler:
    """훅 하나 — 어느 모듈을 · 몇 초 안에 · 무엇을 하는 중이라고 말하며.

    ``timeout`` 과 ``statusMessage`` 는 **판정이 글자·값 단위로 대조하는 값**이다.
    바꾸면 이미 선 배선이 전부 «상이»로 갈리므로, 고칠 일이 생기면 그것은 배선
    변경이 아니라 이행 절차가 필요한 일이다.
    """

    module: str
    timeout: int
    status: str

    def entry(self, intent: WiringIntent) -> Dict[str, Any]:
        """설정에 적히는 핸들러 한 칸 — OS 중립 launcher 한 줄(모듈 도크)."""
        return {
            "type": "command",
            "command": intent.hook_command_neutral(self.module),
            "timeout": self.timeout,
            "statusMessage": self.status,
        }


@dataclass(frozen=True)
class HookPlacement:
    """이벤트 하나에 서는 우리 matcher 그룹 한 벌.

    ``PreCompact`` 에는 핸들러 둘이 **한 그룹 안에 나란히** 선다. 소비자도
    실패의 뜻도 달라 한 프로세스로 합칠 수 없고(합치면 한쪽의 실패가 다른 쪽을
    조용히 끈다), 그렇다고 그룹을 둘로 가를 이유도 없다 — matcher가 같다.
    """

    event: str
    handlers: Tuple[HookHandler, ...]

    matcher: str = MATCHER
    # 이 자리가 흡수한 옛 자리들(같은 이벤트) — 발행 꼴이면 한 단위로 갈아 끼운다
    # (:mod:`~lncontextservice.installer.post_tool_merge`). 비어 있으면 종전 판정이다.
    legacy: Tuple["HookPlacement", ...] = ()

    @property
    def key(self) -> str:
        return self.event + ":" + self.handlers[0].module

    def legacy_roles(self, intent: WiringIntent) -> Tuple[LegacyRole, ...]:
        return tuple(
            LegacyRole(old.handlers[0].module, old.owns, (old.group(intent),))
            for old in self.legacy
        )

    def group(self, intent: WiringIntent) -> Dict[str, Any]:
        """기대 그룹 한 벌 — 판정과 기입이 함께 읽는 SSOT."""
        return {
            "matcher": self.matcher,
            "hooks": [handler.entry(intent) for handler in self.handlers],
        }

    def owns(self, group: Any) -> bool:
        """그 그룹이 **이 이벤트의** 우리 모듈을 부르는가.

        matcher나 timeout이 달라도 우리 자리로 친다 — 같은 모듈을 부르는 그룹
        옆에 하나를 더 세우면 그 훅이 두 번 돈다. 반대로 이벤트를 넘나들며 찾지
        않는 것은, 남이 엉뚱한 이벤트에 우리 모듈을 걸어 둔 자리를 이쪽 기대값과
        대조해 «상이»로 잘못 부르지 않기 위해서다.
        """
        if not isinstance(group, Mapping):
            return False
        handlers = group.get(HOOKS_KEY)
        if not isinstance(handlers, list):
            return False
        needles = tuple(
            needle
            for handler in self.handlers
            for needle in (f"-m {handler.module}", f"{LAUNCHER_NAME} {handler.module}",
                           f"{LAUNCHER_NAME} {GLOBAL_FLAG} {handler.module}")
        )
        modules = tuple(handler.module for handler in self.handlers)
        return any(
            isinstance(handler, Mapping)
            and (
                (
                    isinstance(handler.get("command"), str)
                    and any(needle in handler["command"] for needle in needles)
                )
                or (
                    # exec 형태(Windows) — 모듈 이름은 args 안에 선다: ``-m``
                    # 뒤의 항이거나 부트스트랩 문자열 안이다.
                    isinstance(handler.get("args"), list)
                    and any(
                        isinstance(argument, str) and module in argument
                        for argument in handler["args"]
                        for module in modules
                    )
                )
            )
            for handler in handlers
        )

    def modules(self) -> Tuple[str, ...]:
        return tuple(handler.module for handler in self.handlers)


# ★**훅 넷의 정본이 이 표 하나다.** 모듈 이름은 문자열로 다시 적지 않는다 —
# 모듈 객체가 제 점 이름을 알고, 이름이 바뀌는 날 배선만 조용히 낡는 자리를
# 만들지 않는다(:mod:`~lncontextservice.installer.wiring_intent` 와 같은 규율).
# 통합 이전에 발행했던 PostToolUse 두 자리 — 이행 판정의 기준 꼴이라 남긴다.
LEGACY_FILE_OBSERVATION = HookPlacement(
    event="PostToolUse",
    handlers=(
        HookHandler(
            module=post_tool_use.__name__,
            timeout=10,
            status="noting which files ln-context saw",
        ),
    ),
)
LEGACY_POST_TOOL_REMINDER = HookPlacement(
    "PostToolUse",
    (HookHandler(claude_reminder.__name__, 5, "checking for missing ln-context documentation"),),
    "*",
)

PLACEMENTS: Tuple[HookPlacement, ...] = (
    HookPlacement(
        event="PostToolUse",
        handlers=(
            HookHandler(
                module=claude_post_tool_use.__name__,
                timeout=HOST_TIMEOUT_SECONDS,
                status="noting ln-context observations",
            ),
        ),
        legacy=(LEGACY_FILE_OBSERVATION, LEGACY_POST_TOOL_REMINDER),
    ),
    HookPlacement(
        event="SessionStart",
        handlers=(
            HookHandler(
                module=session_start.__name__,
                timeout=15,
                status="supplying the ln-context work map",
            ),
        ),
    ),
    # UserPromptSubmit — 사람의 턴 앞에 넣는 기억.
    HookPlacement(
        event="UserPromptSubmit",
        handlers=(
            HookHandler(
                module=claude_prompt_recall.__name__,
                timeout=5,
                status="recalling relevant ln-context records",
            ),
        ),
    ),
    HookPlacement(
        event="PreCompact",
        handlers=(
            HookHandler(
                module=cc_precompact_hook.__name__,
                timeout=10,
                status="marking the compaction for ln-context",
            ),
            HookHandler(
                module=pre_compact.__name__,
                timeout=15,
                status="telling the compactor what to keep",
            ),
        ),
    ),
)


PLACEMENTS += tuple(
    HookPlacement(event, (HookHandler(claude_reminder.__name__, 5,
                                    "checking for missing ln-context documentation"),),
                  "*")
    # SubagentStart 는 위임 표식의 근거다 — 그 id 의 SubagentStop 만 도착이다.
    for event in ("PreToolUse", "PostToolUseFailure", "Stop", "SubagentStart",
                  "SubagentStop", "StopFailure")
)

def default_project_settings(project: Path) -> Path:
    """그 프로젝트의 CC 설정 자리(공유) — 이름은 협상하지 않는다."""
    return project / CLAUDE_DIRECTORY_NAME / CLAUDE_SETTINGS_NAME


def local_project_settings(project: Path) -> Path:
    """한때 훅을 두던 기계별 자리 — 우리 그룹은 여기 있으면 안 된다."""
    return project / CLAUDE_DIRECTORY_NAME / CLAUDE_LOCAL_SETTINGS_NAME


def place_to_delete(path: Path) -> str:
    """이 배선이 세우는 그룹들 — 다시 세우려면 지워야 하는 곳.

    이름으로 부를 수 있는 칸 하나가 아니라 **핸들러 명령으로 알아보는 그룹**
    이라(우리 그룹은 남의 그룹과 같은 열에 나란히 선다), 사람이 눈으로 쓸 수
    있는 표식을 그대로 싣는다. 남의 그룹은 그 표식을 지니지 않는다.
    """
    return (
        f'the hook group(s) under "{HOOKS_KEY}" in {path} whose handler '
        f'command contains "{LAUNCHER_COMMAND_MARK}"'
    )


def expected_groups(intent: WiringIntent) -> Dict[str, List[Dict[str, Any]]]:
    """호스트 이벤트별 독립 그룹 전량 — 같은 이벤트를 덮지 않는다."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for placement in PLACEMENTS:
        groups.setdefault(placement.event, []).append(placement.group(intent))
    return groups


def judge_claude_hooks(
    document: Mapping[str, Any], intent: WiringIntent
) -> ConfigVerdict:
    """설정 내용 하나에서 **우리 그룹들만** 부재·동일·상이로 가른다.

    셋의 뜻이 여기서 한 칸 넓다: «부재»는 «셋 다 없다»가 아니라 **«쓸 것이
    남았고 부딪히는 것은 없다»**이다. 이벤트 하나에만 우리 그룹이 서 있는 파일에
    나머지 둘을 얹는 것은 덮어쓰기가 아니라 채우기이므로 그것을 막을 이유가
    없다. 반대로 하나라도 «상이»면 전체가 «상이»다 — 반쯤 얹으면 사람이 조정해
    둔 자리와 우리 자리가 한 파일에 섞인다.
    """
    hooks = document.get(HOOKS_KEY)
    if hooks is not None and not isinstance(hooks, Mapping):
        return ConfigVerdict.different(
            (
                f"{HOOKS_KEY} is not an object — found "
                f"{type(hooks).__name__}",
            )
        )
    return _aggregate(_verdicts(document, intent))


def install_claude_hooks(
    project: Path, intent: WiringIntent, stamp: str
) -> InstallOutcome:
    """프로젝트 하나에 훅을 세운다 — 사용자 훅 이전의 자리이고, 프로젝트 층은 더 부르지 않는다.

    시험과 옛 배선의 판정 재료로 남는다. 새 배선은 :func:`install_claude_user_hooks` 다.
    """
    return _install_at(default_project_settings(project), local_project_settings(project), intent, stamp, WHERE)


def report_project_hooks(project: Path, intent: WiringIntent, stamp: str) -> InstallOutcome:
    """프로젝트 층의 훅 걸음 — 훅은 사용자 설정에 서므로 이 자리는 쓰지 않고 남은 것을 알린다.

    공유 파일(``.claude/settings.json``)은 git 이 추적하는 파일이라 고치지 않는다 — worktree 마다 미커밋 변경을
    남기면 나중의 merge 를 막는다. 거기 남은 우리 그룹은 새 launcher 가 ``--global`` 없는 명령을
    무동작으로 끝내므로 두 번 돌지 않고, 그 사실과 «편할 때 커밋으로 걷으라»를 말한다. 기계별 파일
    (``settings.local.json``)에 남은 우리 그룹은 지금처럼 백업 뒤 걷는다 — 추적되지 않는 자리다.
    """
    path = default_project_settings(project)
    local = local_project_settings(project)
    plan = _eviction_plan(local, intent)
    if isinstance(plan, InstallOutcome):
        return plan
    evicted: Tuple[str, ...] = ()
    if plan is not None:
        local_backup = _backup(local, stamp)
        _write(local, plan.updated)
        evicted = tuple(f"moved out of {local}: {line}" for line in plan.removed) + (f"backup {local_backup}",)
    from lncontextservice.installer.hook_presence import missing_events, HOST_CLAUDE

    document: Mapping[str, Any] = {}
    if path.exists():
        document, broken = _document(path, read_text(path))
        if broken is not None:
            return broken
    events = tuple(dict.fromkeys(placement.event for placement in PLACEMENTS))
    standing = tuple(event for event in events if event not in missing_events(HOST_CLAUDE, [document]))
    if standing:
        why = (f"our hook groups in {path} ({', '.join(standing)}) do nothing now — the hooks stand in the user "
               "settings and the launcher ends a command without --global; remove them in a commit when convenient")
    else:
        why = f"no hook of ours in {path} — the hooks stand in the user settings (~/.claude/settings.json)"
    if evicted:
        return InstallOutcome.wrote(WHERE, why, evicted)
    return InstallOutcome.unchanged(WHERE, why)


def install_claude_user_hooks(home: Path, intent: WiringIntent, stamp: str) -> InstallOutcome:
    """사용자 전역 설정(``~/.claude/settings.json``)에 ``--global`` 훅 그룹을 세운다.

    ``~/.claude`` 가 없으면 이 기계에서 Claude Code 가 아직 돈 적이 없으므로 건너뛰고 그 사실을 말한다 —
    MCP 설명 상한 배선(:mod:`.claude_settings_env`)과 같은 규율이다. 판정·백업·기입은 프로젝트 자리와 같은 한
    함수가 지고, 기대 명령만 :class:`UserHookIntent` 가 ``--global`` 꼴로 짓는다. 옛 꼴(``--global`` 없는 launcher·
    ``-m`` 문면)의 우리 그룹은 낡음이라 제자리에서 갈아 쓴다.
    """
    path = default_claude_settings(home)
    if not path.parent.is_dir():
        return InstallOutcome.skipped(
            USER_WHERE, f"{path.parent} does not exist — Claude Code has not run on this machine yet")
    return _install_at(path, None, UserHookIntent.of(intent), stamp, USER_WHERE)


def _install_at(
    path: Path, local: Optional[Path], intent: WiringIntent, stamp: str, where: str
) -> InstallOutcome:
    """프로젝트 하나에 훅 넷을 멱등·비파괴·원자적으로 세운다.

    파일이 없으면 **짓는다**: ``~/.claude.json`` 과 달리 이 자리는 CC가 제
    온보딩으로 만드는 파일이 아니라 사람이 필요할 때 만드는 파일이고, 비어 있는
    것이 곧 «아직 아무 훅도 없다»이다.

    ★**차례는 두 파일을 한 벌로 본다**: 공유
    파일과 기계별 파일을 **둘 다 판정**하고, 두 파일에 걸친 우리 그룹의 실행
    정체성을 대조한 뒤, **둘 다 백업**하고 나서야 첫 쓰기를 한다 — 기계별 파일을
    먼저 비우고, 공유 파일에 통합 그룹을 쓴다. 공유 쓰기가 그 뒤에 실패하면
    무엇이 비었는지를 실어 실패로 보고하고, 재실행이 남은 상태에서 수렴한다.
    """
    existed = path.exists()
    raw = read_text(path) if existed else ""
    document: Mapping[str, Any] = {}
    if existed:
        document, broken = _document(path, raw)
        if broken is not None:
            return broken
    verdict = judge_claude_hooks(document, intent)
    if not verdict.writable() and verdict.state != STATE_SAME:
        # 공유 파일이 «상이»면 기계별 파일도 손대지 않는다.
        return InstallOutcome.differing(where, verdict, place_to_delete(path))
    plan = _eviction_plan(local, intent) if local is not None else None
    if isinstance(plan, InstallOutcome):
        return plan
    crossed = _cross_file_difference(document, plan, intent)
    if crossed is not None:
        return InstallOutcome.differing(where, crossed, place_to_delete(path))
    if verdict.state == STATE_SAME and plan is None:
        return InstallOutcome.unchanged(
            where,
            f"the four hooks already match what was expected — {path}",
        )
    verdicts = _verdicts(document, intent)
    pending = tuple(
        placement
        for placement in PLACEMENTS
        if verdicts[placement.key].writable()
    )
    writing_shared = verdict.state != STATE_SAME
    # ★백업 둘 다 먼저 — 하나라도 못 뜨면 아무것도 바뀌지 않은 채 멈춘다.
    backup = _backup(path, stamp) if (existed and writing_shared) else None
    local_backup = _backup(local, stamp) if (plan is not None and local is not None) else None
    evicted: Tuple[str, ...] = ()
    if plan is not None and local is not None:
        _write(local, plan.updated)
        evicted = tuple(f"moved out of {local}: {line}" for line in plan.removed) + (
            f"backup {local_backup}",
        )
    if not writing_shared:
        return InstallOutcome.wrote(
            where,
            f"the hooks already stand in {path}; moved our groups out of "
            "the machine-local settings",
            evicted,
        )
    try:
        _write(path, _with_groups(document, intent, pending))
    except OSError as failed:
        # 기계별 파일은 이미 비었고 공유 파일은 옛 그대로다 — 무엇이 비었는지를
        # 크게 말한다. 재실행은 남은 상태(공유 파일만)에서 통합 하나로 수렴한다.
        missing = tuple(
            f"{placement.event} — {', '.join(placement.modules())}" for placement in pending
        )
        return InstallOutcome.failure(
            where,
            f"the shared settings could not be written — {type(failed).__name__}: {failed}",
            (
                "these hooks are missing until the same command runs again: "
                + "; ".join(missing),
            ) + evicted,
            cause=f"writing {path} raised {type(failed).__name__}: {failed}",
            action=f"make {path} writable (permissions, a lock held by an editor) and run the project command "
                   "again — it converges from the state left here",
        )
    detail = tuple(
        f"{placement.event} — {', '.join(placement.modules())}"
        + (
            " (upgraded in place: "
            + "; ".join(verdicts[placement.key].differences) + ")"
            if verdicts[placement.key].state == STATE_STALE else ""
        )
        for placement in pending
    )
    if backup is not None:
        detail += (f"backup {backup}",)
    detail += evicted
    return InstallOutcome.wrote(
        where,
        f"wrote {len(pending)} hook group(s) — {path}",
        detail,
    )


@dataclass(frozen=True)
class _EvictionPlan:
    """기계별 파일에서 걷을 것 — 계산만 하고 쓰지 않는다(쓰기는 백업 뒤 한 자리)."""

    raw: str
    updated: Dict[str, Any]
    removed: Tuple[str, ...]
    # 걷힌 우리 그룹들 — 이벤트별(두 파일에 걸친 정체성 대조의 재료).
    groups_by_event: Dict[str, List[Any]]


def _issued_group(group: Any, placement: HookPlacement, intent: WiringIntent) -> bool:
    """그룹이 이 자리(또는 그 옛 자리)가 **발행한 그룹 전체**와 같은가.

    matcher·timeout·statusMessage 까지 발행 값이어야 하고(사람이 고친 값은 걷지
    않는다), 명령 줄만 기계 유래로 달라도 된다 — 그 명령도 설치기
    모양이어야 한다.
    """
    if not isinstance(group, Mapping) or not isinstance(group.get(HOOKS_KEY), list):
        return False
    for candidate in (placement, *placement.legacy):
        verdict = compare_entry(candidate.group(intent), group, HANDLER_OWNED_KEYS)
        if verdict.state not in (STATE_SAME, STATE_STALE):
            continue
        if all(
            isinstance(handler, Mapping)
            and any(handler_is_issued(handler, module) and _names(handler, module)
                    for module in candidate.modules())
            for handler in group[HOOKS_KEY]
        ):
            return True
    return False


def _names(handler: Mapping[str, Any], module: str) -> bool:
    command = handler.get("command")
    if isinstance(command, str) and module in command:
        return True
    arguments = handler.get("args")
    return isinstance(arguments, list) and any(
        isinstance(one, str) and module in one for one in arguments
    )


def _eviction_plan(local: Path, intent: WiringIntent) -> Any:
    """기계별 파일에 남은 우리 그룹을 걷는 계획 — 없으면 ``None``, 막히면 결과.

    파일이 없거나 우리 그룹이 없으면 ``None`` 이고, 파일이 깨졌으면 그 사실을
    실은 실패 결과다 — 깨진 파일을 조용히 지나치면 그 안의 우리 그룹이 공유
    파일의 것과 함께 두 번 돈다. 남의 그룹·다른 키는 한 글자도 안 건드린다.
    """
    if not local.exists():
        return None
    raw = read_text(local)
    document, broken = _document(local, raw)
    if broken is not None:
        return broken
    hooks = document.get(HOOKS_KEY)
    if not isinstance(hooks, Mapping):
        return None
    kept: Dict[str, Any] = dict(hooks)
    removed: List[str] = []
    groups_by_event: Dict[str, List[Any]] = {}
    for placement in PLACEMENTS:
        groups = kept.get(placement.event)
        if not isinstance(groups, list):
            continue
        ours = [placement.owns, *(old.owns for old in placement.legacy)]
        mine = [group for group in groups if any(own(group) for own in ours)]
        # 같은 역할이 둘이면 두 번 돌 위험이고 어느 쪽을 걷을지도 정할 수 없다 —
        # 공유 파일과 같은 판정으로 멈춘다(네 번째).
        for role in (placement, *placement.legacy):
            same = [group for group in mine if role.owns(group)]
            if len(same) > 1:
                return InstallOutcome.differing(
                    WHERE,
                    ConfigVerdict.different((
                        f"{placement.event}: there are {len(same)} of our "
                        f"{role.modules()[0]} groups in {local} — risk of running "
                        "twice; not moved",
                    )),
                    place_to_delete(local),
                )
        # 우리 것이라도 **발행한 꼴**(그룹 전체·설치기 모양의 명령)일 때만 걷는다 —
        # 사람이 고친 그룹은 어느 파일도 쓰지 않고 보고한다.
        foreign = [group for group in mine if not _issued_group(group, placement, intent)]
        if foreign:
            return InstallOutcome.differing(
                WHERE,
                ConfigVerdict.different((
                    f"{placement.event}: a group of ours in {local} differs from "
                    "what the installer issued — not moved; leave it or restore "
                    "the default first",
                )),
                place_to_delete(local),
            )
        if not mine:
            continue
        groups_by_event.setdefault(placement.event, []).extend(mine)
        removed.append(f"{placement.event} — {', '.join(placement.modules())}")
        remaining = [group for group in groups if group not in mine]
        if remaining:
            kept[placement.event] = remaining
        else:
            del kept[placement.event]
    if not removed:
        return None
    updated = dict(document)
    if kept:
        updated[HOOKS_KEY] = kept
    else:
        del updated[HOOKS_KEY]
    return _EvictionPlan(raw, updated, tuple(removed), groups_by_event)


def _cross_file_difference(
    document: Mapping[str, Any], plan: Any, intent: WiringIntent,
) -> Optional[ConfigVerdict]:
    """두 파일에 걸친 우리 그룹의 실행 정체성이 갈리면 그 «상이» — 아니면 ``None``.

    같은 파일 안의 대조는 :func:`~lncontextservice.installer.post_tool_merge.judge_unified`
    가 하지만, 공유 파일의 옛 파일 관측과 기계별 파일의 옛 상기가 서로 다른
    소스를 부르면 어느 쪽으로 합칠지 설치기가 고를 일이 아니다.
    """
    if plan is None:
        return None
    hooks = document.get(HOOKS_KEY)
    shared_hooks: Mapping[str, Any] = hooks if isinstance(hooks, Mapping) else {}
    for placement in PLACEMENTS:
        if not placement.legacy:
            continue
        local_groups = plan.groups_by_event.get(placement.event, [])
        if not local_groups:
            continue
        shared_groups = shared_hooks.get(placement.event)
        shared_list = shared_groups if isinstance(shared_groups, list) else []
        # 열로 모은다 — 같은 역할이 둘이어도 앞의 정체성이 덮이지 않는다.
        identities: List[Tuple[str, Tuple[str, ...]]] = []
        for where, groups in (("shared", shared_list), ("local", local_groups)):
            for group in groups:
                for candidate in (placement, *placement.legacy):
                    if candidate.owns(group):
                        module = candidate.modules()[0]
                        identities.append((f"{where}:{module}", execution_identity(group, module)))
                        break
        if len({identity for _name, identity in identities}) > 1:
            return ConfigVerdict.different((
                f"{placement.event}: our groups in the shared and the machine-local "
                "settings run from different sources or interpreters — "
                + "; ".join(f"{name}: {' '.join(identity)}" for name, identity in identities)
                + " — not merged; align them first",
            ))
    return None


# ------------------------------------------------------------------ 잔손


def _document(
    path: Path, raw: str
) -> Tuple[Mapping[str, Any], Optional[InstallOutcome]]:
    """읽은 내용 하나 → (내용, 실패). 못 읽으면 **크게 멈춘다**.

    깨진 JSON을 «빈 설정»으로 치면 그 위에 우리 그룹만 든 파일을 새로 써서
    사람의 배선이 통째로 사라진다. 조용한 폴백을 두지 않고 그 자리를 실패로
    말한다.
    """
    try:
        parsed = json.loads(raw)
    except ValueError as unreadable:
        return {}, InstallOutcome.failure(
            WHERE,
            f"{path} is not valid JSON — nothing was touched",
            cause=f"{path} does not parse as JSON: {unreadable}",
            action=f"repair the JSON of {path} by hand (keep its content — it is the person's), then run the "
                   "same command again",
        )
    if not isinstance(parsed, Mapping):
        return {}, InstallOutcome.failure(
            WHERE,
            f"the top level of {path} is not an object — nothing was touched",
            cause=f"a JSON object was expected at the top level of {path}; found {type(parsed).__name__}",
            action=f"make the top level of {path} an object by hand (keep its content), then run the same "
                   "command again",
        )
    return parsed, None


def _verdicts(
    document: Mapping[str, Any], intent: WiringIntent
) -> Dict[str, ConfigVerdict]:
    """이벤트마다 판정 하나 — 집계도 기입도 이 한 벌을 읽는다."""
    raw_hooks = document.get(HOOKS_KEY)
    hooks: Mapping[str, Any] = (
        raw_hooks if isinstance(raw_hooks, Mapping) else {}
    )
    return {
        placement.key: _event_verdict(hooks, placement, intent)
        for placement in PLACEMENTS
    }


def _event_verdict(
    hooks: Mapping[str, Any], placement: HookPlacement, intent: WiringIntent
) -> ConfigVerdict:
    groups = hooks.get(placement.event)
    if groups is None:
        return ConfigVerdict.absent()
    if not isinstance(groups, list):
        return ConfigVerdict.different(
            (
                f"{HOOKS_KEY}.{placement.event} is not a list — found "
                f"{type(groups).__name__}",
            )
        )
    if placement.legacy:
        return judge_unified(
            groups, placement.group(intent), placement.owns,
            placement.legacy_roles(intent), HANDLER_OWNED_KEYS,
        )
    owned = [group for group in groups if placement.owns(group)]
    if not owned:
        return ConfigVerdict.absent()
    if len(owned) != 1:
        return ConfigVerdict.different(
            (
                f"there are {len(owned)} of our {placement.event} groups — "
                "risk of running twice",
            )
        )
    return compare_entry(placement.group(intent), owned[0], HANDLER_OWNED_KEYS)


def _aggregate(verdicts: Mapping[str, ConfigVerdict]) -> ConfigVerdict:
    """이벤트별 판정을 하나로 — 상이가 하나라도 있으면 전체가 상이다.

    상이가 없고 낡음이 있으면 전체가 낡음이다(그 차이 줄은 «무엇을 올리는가»의
    보고가 된다) — 부재만 있으면 부재, 전부 같으면 동일.
    """
    differences: List[str] = []
    stale: List[str] = []
    for placement in PLACEMENTS:
        verdict = verdicts[placement.key]
        lines = [f"{placement.event}.{line}" for line in verdict.differences]
        if verdict.state == STATE_STALE:
            stale.extend(lines)
        else:
            differences.extend(lines)
    if differences:
        return ConfigVerdict.different(tuple(differences + stale))
    if stale:
        return ConfigVerdict.stale(tuple(stale))
    if all(verdict.state == STATE_SAME for verdict in verdicts.values()):
        return ConfigVerdict.same()
    return ConfigVerdict.absent()


def _with_groups(
    document: Mapping[str, Any],
    intent: WiringIntent,
    pending: Tuple[HookPlacement, ...],
) -> Dict[str, Any]:
    """비어 있던 이벤트에 우리 그룹을 **덧붙이고**, 낡은 우리 그룹은 제자리에서 올린 사본.

    최상위의 남의 칸(사람이 쓴 ``_설명`` 류 주석 키를 포함해)도, 다른 이벤트도,
    같은 이벤트의 남의 그룹도 그대로 실려 나간다. 낡은 우리 그룹(옛 절대경로
    명령 줄)은 그 자리에서 소유 칸만 갈아 쓰고 순서를 지킨다.
    """
    updated = dict(document)
    raw_hooks = updated.get(HOOKS_KEY)
    hooks: Dict[str, Any] = (
        dict(raw_hooks) if isinstance(raw_hooks, Mapping) else {}
    )
    for placement in pending:
        raw_groups = hooks.get(placement.event)
        groups: List[Any] = (
            list(raw_groups) if isinstance(raw_groups, list) else []
        )
        expected = placement.group(intent)
        if placement.legacy:
            groups = merged_groups(
                groups, expected, placement.owns,
                placement.legacy_roles(intent), HANDLER_OWNED_KEYS,
            )
        else:
            stale = [index for index, group in enumerate(groups) if placement.owns(group)]
            if stale:
                groups[stale[0]] = upgraded(expected, groups[stale[0]], HANDLER_OWNED_KEYS)
            else:
                groups.append(expected)
        hooks[placement.event] = groups
    updated[HOOKS_KEY] = hooks
    return updated


def _backup(path: Path, stamp: str) -> str:
    """시각이 박힌 사본 하나 — 같은 시각이면 덮지 않고 크게 멈춘다."""
    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{stamp}")
    if backup.exists():
        raise FileExistsError(
            f"the backup slot is already taken — {backup}. An existing copy "
            "is never overwritten."
        )
    backup.write_bytes(path.read_bytes())
    return str(backup)


def _write(path: Path, document: Mapping[str, Any]) -> None:
    """옆에 쓰고 갈아 끼운다 — 그 순간의 실패가 반쪽 파일을 남기지 않도록."""
    path.parent.mkdir(parents=True, exist_ok=True)
    replace_bytes(path, encode_in_line_ending(json.dumps(document, ensure_ascii=False, indent=2) + "\n",
                                              line_ending_of_file(path)),
                  durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)
