"""codex_hook_wiring — Codex 훅 둘의 전역 배선(재공급 하나 · 관측 하나).

세우는 것은 두 자리다.

- ``SessionStart(source=startup·clear·compact)`` — Codex의 ``PostCompact`` 는 사건 관측 자리지만
  모델 문맥을 더하는 채널은 아니다. 실제 재주입 자리는 컴팩션 뒤 다음 모델 호출
  직전에 오는 이 경계이고, 여기에 :mod:`~lncontextservice.hooks.codex_session_start` 가
  선다. 훅 본문은 열린 일의 지도·최근 파일 목록을 공급하고 압축 표식을 찍어 MCP
  서버의 ``already_shown_nos`` 장부를 리셋한다.
- ``PostToolUse(apply_patch·Bash)`` — 그 세션이 **고친 파일**의 관측이다. 봉투가 CC와
  동형이라 엔트리를 새로 만들지 않고 :mod:`~lncontextservice.hooks.post_tool_use` 를
  그대로 부른다. matcher는 수집기의 지원 도구 표에서 파생한다.

★**Bash는 읽기 후보만 수집한다**: 단순 리터럴 명령은 제한된 해석기를 지나고,
복합 구문·확장·목록 검색은 보류 사유를 남긴다. 후보는 실제 읽음으로 승격하지
않는다.

★**config.toml은 손대지 않는다**: MCP 항목처럼 그 파일의 형태는 Codex의 것이다.
훅은 공식 별도 파일 ``~/.codex/hooks.json`` 에 둔다. 이미 파일이 있으면 남의
이벤트·핸들러를 그대로 두고 우리 그룹만 얹는다.

★**동일·부재·상이 셋**: 우리 모듈을 부르는 그룹이 없으면 기입, 정확히 같으면
무동작, 있는데 다르면 덮지 않고 차이를 보고한다. 같은 명령을 두 번 세우면 컴팩션
마다·도구 호출마다 중복으로 도므로 «비슷한 것»을 부재로 치지 않는다. 이벤트 둘 중
하나라도 «상이»면 **아무것도 쓰지 않는다** — 반쯤 얹은 배선은 사람이 조정해 둔
자리와 우리 자리가 섞인 파일을 남긴다. 판정이 이벤트별로 서는 이 꼴은
:mod:`~lncontextservice.installer.claude_hook_wiring` 과 같은 결이되 한 표로 합치지
않는다: 이쪽 matcher는 정규표현식이고 핸들러가 ``additionalContextLimit`` 을
지므로, 같은 표로 묶으면 두 호스트의 봉투가 한 자리에서 갈린다.

★**inline hooks와 섞지 않는다**: 같은 config 층에 ``config.toml`` inline hooks와
``hooks.json`` 이 함께 있으면 Codex가 둘을 합치되 경고한다. inline hooks가 이미
있으면 별도 파일의 존재와 무관하게 자동 기입을 멈추고 크게 보고한다.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from lninstallbase.host_places import CODEX_HOME_NAME, CODEX_HOOKS_NAME
from lncontextservice.hooks import (
    codex_post_tool_use,
    codex_prompt_recall,
    codex_reminder,
    codex_session_start,
    post_tool_use,
    session_start,
)
from lncontextservice.hooks.post_tool_budget import HOST_TIMEOUT_SECONDS
from lncontextservice.installer.post_tool_merge import (
    LegacyRole,
    judge_unified,
    merged_groups,
)
from lncontextservice.installer.legacy_session import is_legacy_session
from lncontextservice.hooks.file_tool_table import CODEX_FILE_TOOLS
from lncontextservice.installer.claude_wiring import BACKUP_INFIX
from lninstallbase.config_verdict import (
    STATE_SAME,
    STATE_STALE,
    ConfigVerdict,
    compare_entry,
    upgraded,
)
from lninstallbase.config_reading import parse_json_config, parse_toml_config, read_config_text
from lninstallbase.install_outcome import InstallOutcome
import lncontextservice
from lncontextservice.installer.hook_gate import GLOBAL_FLAG
from lncontextservice.installer.wiring_intent import (
    HOOK_COMMAND_MARK,
    LAUNCHER_NAME,
    WiringIntent,
)
from lnportableio.preserved_text import encode_in_line_ending, line_ending_of_file
from lnportableio.replacing_file import DURABILITY_NONE, MODE_FROM_UMASK, replace_bytes

HOOKS_KEY = "hooks"

EVENT_SESSION_START = "SessionStart"
EVENT_POST_TOOL_USE = "PostToolUse"
EVENT_USER_PROMPT_SUBMIT = "UserPromptSubmit"

# matcher는 **정규표현식**이다 — CC의 ``"*"`` 와 다른 어휘라 그대로 옮기면 아무
# 것도 안 잡힌다.
MATCHER_COMPACT = "^compact$"
MATCHER_APPLY_PATCH = "^apply_patch$"
MATCHER_SESSION_SUPPLY = (
    "^("
    + "|".join(
        (
            session_start.SOURCE_STARTUP,
            session_start.SOURCE_CLEAR,
            session_start.SOURCE_COMPACT,
        )
    )
    + ")$"
)
MATCHER_FILE_TOOLS = "^(" + "|".join(map(re.escape, CODEX_FILE_TOOLS)) + ")$"

# 전문(최대 12,000자)과 좌표를 함께 나른다. 한글도 preview로 접히지 않을 여유.
CONTEXT_LIMIT = 32000
PROMPT_RECALL_CONTEXT_LIMIT = 8000

# 보고가 이 자리를 부르는 이름과 hooks.json에 **적히는** 상태 문구 — 둘 다
# 설치기의 출력·생성 파일의 내용이라 문면 카탈로그가 아니라 여기에 산다(카탈로그가
# 지는 것은 도구 설명·세션 주입 산문·접기 표식뿐이다).
# ★상태 문구는 **판정이 글자 단위로 대조하는 값**이다 — 바꾸면 이미 선 배선이
# «상이»로 갈린다.
WHERE = "Codex hooks"
HOOK_STATUS = "restoring work context from ln-context"
OBSERVATION_STATUS = "noting which files ln-context saw"


@dataclass(frozen=True)
class CodexHookPlacement:
    """이벤트 하나에 서는 우리 그룹 한 벌 — 무엇을 언제 얼마 만에 부르나.

    ``timeout``·``status``·``context_limit`` 은 **판정이 값 단위로 대조하는
    값**이다. 고칠 일이 생기면 그것은 배선 변경이 아니라 이행 절차가 필요한
    일이다(아래 구형 이행이 그 선례).
    """

    event: str
    matcher: str
    module: str
    timeout: int
    status: str
    context_limit: Optional[int] = None
    # 구형 배선이 이 자리에서 부르던 모듈들 — 이름이 갈렸다고 «부재»로 오인하면
    # 같은 자리에 둘째 그룹이 서서 훅이 두 번 돈다.
    aliases: Tuple[str, ...] = ()
    # 이 자리가 흡수한 옛 자리들(같은 이벤트) — 발행 꼴이면 한 단위로 갈아 끼운다
    # (:mod:`~lncontextservice.installer.post_tool_merge`).
    legacy: Tuple["CodexHookPlacement", ...] = ()
    # Explicit machine default; old placement fixtures keep the empty value.
    # Windows Codex names a PowerShell call ``Bash``/``exec_command`` without a
    # shell field, so the tool hooks carry the dialect on ``commandWindows`` only.
    windows_default_shell: str = ""

    @property
    def key(self) -> str:
        return self.event + ":" + self.module

    def legacy_roles(self, intent: WiringIntent) -> Tuple[LegacyRole, ...]:
        """옛 역할마다 발행했던 꼴 전부 — 현행 꼴과 그 앞의 구형 fixture."""
        return tuple(
            LegacyRole(
                old.module, old.owns,
                (old.group(intent), *_legacy_groups(old, intent)),
            )
            for old in self.legacy
        )

    def group(self, intent: WiringIntent) -> Dict[str, Any]:
        """기대 그룹 한 벌 — 판정과 기입이 함께 읽는 SSOT."""
        handler: Dict[str, Any] = {
            "type": "command",
            # 같은 launcher 를 지난다 — --global 관문과 fast fail 이 Codex 에도 선다.
            "command": intent.hook_command_global(self.module),
            "timeout": self.timeout,
            "statusMessage": self.status,
        }
        if intent.windows_flag:
            # 호스트의 Windows 전용 재정의 칸 — ``command`` 는 그대로 두고(필수)
            # 셸 없는 argv 를 MS C 런타임 규칙으로 적는다.
            handler["commandWindows"] = intent.hook_command_windows(self.module)
            if self.windows_default_shell:
                if self.windows_default_shell not in {"powershell", "pwsh", "bash", "sh", "zsh", "dash"}:
                    raise ValueError("Unsupported Windows hook shell default")
                handler["commandWindows"] += " --default-shell " + self.windows_default_shell
        if self.context_limit is not None:
            handler["additionalContextLimit"] = self.context_limit
        return {"matcher": self.matcher, "hooks": [handler]}

    def owns(self, group: Any) -> bool:
        """그 그룹이 **이 이벤트의** 우리 모듈을 부르는가.

        matcher나 timeout이 달라도 우리 자리로 친다. 반대로 이벤트를 넘나들며
        찾지 않는 것은, 남이 엉뚱한 이벤트에 우리 모듈을 걸어 둔 자리를 이쪽
        기대값과 대조해 «상이»로 잘못 부르지 않기 위해서다.
        """
        if not isinstance(group, Mapping):
            return False
        handlers = group.get(HOOKS_KEY)
        if not isinstance(handlers, list):
            return False
        needles = tuple(
            needle
            for name in (self.module,) + self.aliases
            for needle in (f"-m {name}", f"{LAUNCHER_NAME} {name}", f"{LAUNCHER_NAME} {GLOBAL_FLAG} {name}")
        )
        return any(
            isinstance(handler, Mapping)
            and isinstance(handler.get("command"), str)
            and any(needle in handler["command"] for needle in needles)
            for handler in handlers
        )


# ★**Codex 훅 둘의 정본이 이 표 하나다.** 모듈 이름은 문자열로 다시 적지 않는다 —
# 모듈 객체가 제 점 이름을 알고, 이름이 바뀌는 날 배선만 조용히 낡는 자리를 만들지
# 않는다(:mod:`~lncontextservice.installer.wiring_intent` 와 같은 규율).
SESSION_START = CodexHookPlacement(
    event=EVENT_SESSION_START,
    matcher=MATCHER_SESSION_SUPPLY,
    module=codex_session_start.__name__,
    timeout=15,
    status=HOOK_STATUS,
    context_limit=CONTEXT_LIMIT,
    aliases=(session_start.__name__,),
)
# 통합 이전에 발행했던 PostToolUse 두 자리 — 이행 판정의 기준 꼴이라 남긴다.
LEGACY_FILE_OBSERVATION = CodexHookPlacement(
    event=EVENT_POST_TOOL_USE,
    matcher=MATCHER_FILE_TOOLS,
    module=post_tool_use.__name__,
    timeout=10,
    status=OBSERVATION_STATUS,
)
LEGACY_POST_TOOL_REMINDER = CodexHookPlacement(
    EVENT_POST_TOOL_USE, ".*", codex_reminder.__name__, 5,
    "checking for missing ln-context documentation",
)
POST_TOOL_USE = CodexHookPlacement(
    event=EVENT_POST_TOOL_USE,
    matcher=".*",
    module=codex_post_tool_use.__name__,
    timeout=HOST_TIMEOUT_SECONDS,
    status="noting ln-context observations",
    legacy=(LEGACY_FILE_OBSERVATION, LEGACY_POST_TOOL_REMINDER),
    windows_default_shell="powershell",
)
# 사람의 턴 앞에 넣는 기억. Codex는 상한을 말하지 않은 훅의 글을 2,500 토큰에서 자른다(실측).
PROMPT_RECALL = CodexHookPlacement(
    event=EVENT_USER_PROMPT_SUBMIT,
    matcher=".*",
    module=codex_prompt_recall.__name__,
    timeout=5,
    status="recalling relevant ln-context records",
    context_limit=PROMPT_RECALL_CONTEXT_LIMIT,
)

PLACEMENTS: Tuple[CodexHookPlacement, ...] = (SESSION_START, PROMPT_RECALL, POST_TOOL_USE) + tuple(
    CodexHookPlacement(event,
        ".*",
        codex_reminder.__name__, 1 if event == "Interrupt" else 5,
        "checking for missing ln-context documentation", windows_default_shell="powershell")
    # SubagentStart·SubagentStop 은 위임 표식의 시작과 도착이다.
    for event in ("PreToolUse", "Stop", "Interrupt", "SubagentStart", "SubagentStop")
)

# 핸들러에서 설치기가 소유한 기계 유래 칸 — POSIX 문면과 Windows 재정의 문면.
HANDLER_OWNED_KEYS: Tuple[str, ...] = ("hooks[*].command", "hooks[*].commandWindows")


def default_codex_hooks(home: Path) -> Path:
    """Codex 사용자 훅 파일의 공식 관례 자리."""
    return home / CODEX_HOME_NAME / CODEX_HOOKS_NAME


def place_to_delete(path: Path) -> str:
    """이 배선이 세우는 그룹들 — 다시 세우려면 지워야 하는 곳.

    CC 쪽과 같은 결이되 파일이 다르다: 이 자리는 프로젝트가 아니라 사용자 홈의
    ``hooks.json`` 이고, 그래서 문면도 그 배선이 스스로 낸다.
    """
    return (
        f'the hook group(s) under "{HOOKS_KEY}" in {path} whose handler '
        f'command contains "{LAUNCHER_NAME} {GLOBAL_FLAG} {lncontextservice.__name__}." (or, written by an '
        f'earlier installer, "{HOOK_COMMAND_MARK}")'
    )


def expected_groups(intent: WiringIntent) -> Dict[str, List[Dict[str, Any]]]:
    """호스트 이벤트별 독립 그룹 전량 — 같은 이벤트를 덮지 않는다."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for placement in PLACEMENTS:
        groups.setdefault(placement.event, []).append(placement.group(intent))
    return groups


def judge_codex_hooks(
    document: Mapping[str, Any], intent: WiringIntent
) -> ConfigVerdict:
    """hooks.json 내용 하나에서 **우리 그룹들만** 부재·동일·상이로 가른다.

    셋의 뜻이 여기서 한 칸 넓다: «부재»는 «둘 다 없다»가 아니라 **«쓸 것이 남았고
    부딪히는 것은 없다»**이다. 이벤트 하나에만 우리 그룹이 선 파일에 나머지를
    얹는 것은 덮어쓰기가 아니라 채우기다. 반대로 하나라도 «상이»면 전체가 상이다.
    """
    hooks = document.get(HOOKS_KEY)
    if hooks is not None and not isinstance(hooks, Mapping):
        return ConfigVerdict.different(
            (f"{HOOKS_KEY} is not an object — found {type(hooks).__name__}",)
        )
    return _aggregate(_verdicts(document, intent))


# What the person does after this step wrote or changed hook groups: Codex keeps a new or changed hook
# off until it is approved there, so the hooks would otherwise do nothing with no word said.
APPROVAL_LINE = "next: approve them with /hooks in Codex; Codex runs no new or changed hook until then"


def install_codex_hooks(
    path: Path,
    config_path: Path,
    intent: WiringIntent,
    stamp: str,
    executable: Optional[str],
) -> InstallOutcome:
    """훅 둘을 멱등·비파괴·원자적으로 세운다."""
    if executable is None:
        return InstallOutcome.skipped(
            WHERE,
            "codex is not on PATH — there is no host to run the hooks",
        )
    if _has_inline_hooks(config_path):
        return InstallOutcome.failure(
            WHERE,
            "config.toml carries inline hooks, so hooks.json was not "
            "created or changed alongside it",
            (
                "Codex merges two hook sources at the same layer and warns "
                "about it — decide first whether to merge into the existing "
                "inline wiring by hand",
            ),
            cause=f"{config_path} carries inline [hooks]; Codex would merge it with hooks.json at the same layer",
            action=f"ask the person whether to move the inline hooks of {config_path} out by hand; once it "
                   "carries none, run the global installer again",
        )
    existed = path.exists()
    document = _read_document(path) if existed else {}
    hooks = document.get(HOOKS_KEY)
    if hooks is not None and not isinstance(hooks, Mapping):
        return InstallOutcome.differing(
            WHERE, judge_codex_hooks(document, intent), place_to_delete(path)
        )

    verdicts = _verdicts(document, intent)
    legacy = _legacy_events(document, intent)
    blocking = _blocking(verdicts, legacy)
    if blocking is not None:
        return InstallOutcome.differing(WHERE, blocking, place_to_delete(path))
    pending = tuple(
        placement for placement in PLACEMENTS if verdicts[placement.key].writable()
    )
    if not pending and not legacy:
        return InstallOutcome.unchanged(
            WHERE,
            f"the hooks already match what was expected — {path}",
        )

    backup = _backup(path, stamp) if existed else None
    updated = (
        _replace_legacy_groups(document, intent, legacy) if legacy else dict(document)
    )
    updated = _with_groups(updated, pending, intent)
    _write(path, updated)
    detail: Tuple[str, ...] = ()
    detail += tuple(f"{event} — migrated exact legacy wiring" for event in legacy)
    detail += tuple(
        f"{placement.event} — {placement.module}"
        + (
            " (upgraded in place: " + "; ".join(verdicts[placement.key].differences) + ")"
            if verdicts[placement.key].state == STATE_STALE else ""
        )
        for placement in pending
    )
    if backup is not None:
        detail += (f"backup {backup}",)
    # The written groups wait for approval in Codex.
    detail += (APPROVAL_LINE,)
    return InstallOutcome.wrote(
        WHERE,
        f"wrote {len(pending) + len(legacy)} hook group(s) — {path}",
        detail,
    )


# ------------------------------------------------------------------ 판정


def _verdicts(
    document: Mapping[str, Any], intent: WiringIntent
) -> Dict[str, ConfigVerdict]:
    """이벤트마다 판정 하나 — 집계도 기입도 이 한 벌을 읽는다."""
    raw_hooks = document.get(HOOKS_KEY)
    hooks: Mapping[str, Any] = raw_hooks if isinstance(raw_hooks, Mapping) else {}
    return {
        placement.key: _event_verdict(hooks, placement, intent)
        for placement in PLACEMENTS
    }


def _event_verdict(
    hooks: Mapping[str, Any],
    placement: CodexHookPlacement,
    intent: WiringIntent,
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
    """이벤트별 판정을 하나로 — 상이가 하나라도 있으면 전체가 상이다."""
    differences = _differences(verdicts, skip_events=())
    if differences:
        return ConfigVerdict.different(differences)
    if all(verdict.state == STATE_SAME for verdict in verdicts.values()):
        return ConfigVerdict.same()
    return ConfigVerdict.absent()


def _blocking(
    verdicts: Mapping[str, ConfigVerdict], legacy: Tuple[str, ...]
) -> Optional[ConfigVerdict]:
    """쓰기를 막는 «상이»가 있는가 — 자동 이행이 걸린 자리는 빼고 센다.

    구형 배선은 기대값과 «다르지만» 설치기가 써 둔 그 하나임이 확인된 자리라
    갈아 끼울 수 있다. 그것을 상이로 세면 이행이 영원히 안 일어난다.
    """
    differences = _differences(verdicts, skip_events=legacy)
    return ConfigVerdict.different(differences) if differences else None


def _differences(
    verdicts: Mapping[str, ConfigVerdict], skip_events: Tuple[str, ...]
) -> Tuple[str, ...]:
    lines: List[str] = []
    for placement in PLACEMENTS:
        if placement.key in skip_events:
            continue
        verdict = verdicts[placement.key]
        if verdict.state == STATE_STALE:
            continue  # 낡음의 차이 줄은 «무엇을 올리는가»의 보고이지 막는 상이가 아니다
        lines.extend(f"{placement.event}.{line}" for line in verdict.differences)
    return tuple(lines)


# ------------------------------------------------------------------ 구형 이행


def _legacy_groups(
    placement: CodexHookPlacement, intent: WiringIntent
) -> Tuple[Dict[str, Any], ...]:
    """발행했던 형식을 고정한다 — 현 기대값에서 과거를 역산하지 않는다."""
    if placement.module == codex_reminder.__name__:
        return ()
    if placement.event == EVENT_SESSION_START:
        compact_only = tuple(
            CodexHookPlacement(
                EVENT_SESSION_START,
                MATCHER_COMPACT,
                module,
                15,
                "restoring work context from ln-context",
                5000,
            ).group(intent)
            for module in (session_start.__name__, codex_session_start.__name__)
        )
        return compact_only + (
            CodexHookPlacement(
                EVENT_SESSION_START, "^(startup|clear|compact)$",
                codex_session_start.__name__, 15,
                "restoring work context from ln-context", 5000,
            ).group(intent),
        )
    return (
        CodexHookPlacement(
            EVENT_POST_TOOL_USE,
            MATCHER_APPLY_PATCH,
            post_tool_use.__name__,
            10,
            "noting which files ln-context saw",
        ).group(intent),
    )


def _legacy_events(
    document: Mapping[str, Any], intent: WiringIntent
) -> Tuple[str, ...]:
    """사람이 고친 것이 아닌, 설치기가 써 둔 구형 하나인지 본다."""
    hooks = document.get(HOOKS_KEY)
    if not isinstance(hooks, Mapping):
        return ()
    found: List[str] = []
    for placement in PLACEMENTS:
        groups = hooks.get(placement.event)
        if not isinstance(groups, list):
            continue
        owned = [group for group in groups if placement.owns(group)]
        if len(owned) == 1 and (
            is_legacy_session(owned[0], intent)
            if placement.event == EVENT_SESSION_START
            else owned[0] in _legacy_groups(placement, intent)
        ):
            found.append(placement.key)
    return tuple(found)


def _replace_legacy_groups(
    document: Mapping[str, Any], intent: WiringIntent, events: Tuple[str, ...]
) -> Dict[str, Any]:
    """정확한 구형 그룹의 자리만 새 엔트리로 간다."""
    updated = dict(document)
    hooks = dict(updated[HOOKS_KEY])
    for placement in PLACEMENTS:
        if placement.key in events:
            hooks[placement.event] = [
                placement.group(intent) if placement.owns(group) else group
                for group in hooks[placement.event]
            ]
    updated[HOOKS_KEY] = hooks
    return updated


# ------------------------------------------------------------------ 잔손


def _read_document(path: Path) -> Dict[str, Any]:
    parsed = parse_json_config(path, read_config_text(path))
    if not isinstance(parsed, dict):
        raise ValueError(
            f"the top level of {path} is not an object — found {type(parsed).__name__}"
        )
    return parsed


def _has_inline_hooks(config_path: Path) -> bool:
    if not config_path.exists():
        return False
    parsed = parse_toml_config(config_path, read_config_text(config_path))
    hooks = parsed.get(HOOKS_KEY, {})
    # Codex persists trust/enabled metadata here even for hooks.json hooks.
    # Only the state table is metadata; unknown entries still block writing.
    if not isinstance(hooks, Mapping):
        return True
    return any(key != "state" for key in hooks)


def _with_groups(
    document: Mapping[str, Any],
    pending: Tuple[CodexHookPlacement, ...],
    intent: WiringIntent,
) -> Dict[str, Any]:
    """비어 있던 이벤트에만 우리 그룹을 **덧붙인** 사본 하나.

    최상위의 남의 칸도, 다른 이벤트도, 같은 이벤트의 남의 그룹도 그대로 실려
    나간다.
    """
    updated = dict(document)
    raw_hooks = updated.get(HOOKS_KEY)
    hooks: Dict[str, Any] = dict(raw_hooks) if isinstance(raw_hooks, Mapping) else {}
    for placement in pending:
        raw_groups = hooks.get(placement.event)
        groups: List[Any] = list(raw_groups) if isinstance(raw_groups, list) else []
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
    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{stamp}")
    if backup.exists():
        raise FileExistsError(
            f"the backup slot is already taken — {backup}. An existing copy "
            "is never overwritten."
        )
    backup.write_bytes(path.read_bytes())
    return str(backup)


def _write(path: Path, document: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    replace_bytes(path, encode_in_line_ending(json.dumps(document, ensure_ascii=False, indent=2) + "\n",
                                              line_ending_of_file(path)),
                  durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)
