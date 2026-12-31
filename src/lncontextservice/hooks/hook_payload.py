"""HookPayload — 호스트가 stdin으로 넘기는 훅 JSON 한 벌.

Claude Code는 훅마다 최상위 객체 하나를 stdin에 흘린다. 칸의 이름은 **호스트의
스키마**이고 우리 것이 아니므로, 그 이름을 아는 자리를 여기 하나로 모은다 —
훅 셋이 각자 ``payload.get("tool_input")`` 를 치면 호스트가 칸 이름을 바꿀 때
고칠 자리가 셋이 되고, 그중 하나가 낡아도 아무도 안 죽는다(조용한 실패).

관측된 칸(무대별로 오는 것만 온다):

| 칸 | 어느 훅 | 무엇 |
|---|---|---|
| ``hook_event_name`` | 전부 | ``PostToolUse``·``SessionStart``·``PreCompact`` |
| ``cwd`` | 전부 | 훅이 선 자리 — 저장소 발견의 기점 |
| ``session_id`` | 전부 | 호스트 세션 식별자(지금은 일지에만 싣는다) |
| ``tool_name``·``tool_input`` | PostToolUse | 무슨 도구가 무엇을 받았나 |
| ``tool_response`` | PostToolUse | 그 도구가 무엇을 돌려줬나 |
| ``source`` | SessionStart | ``startup``·``resume``·``clear``·(``compact``) |
| ``trigger`` | PreCompact | ``manual``·``auto`` |
| ``agent_id`` | 하위 에이전트 안의 도구·Stop·SubagentStart·SubagentStop | 하위 에이전트 식별(``session_id`` 는 부모의 것) |
| ``agent_type`` | SubagentStart·SubagentStop 등 | 하위 에이전트 종류 — 관측만(내부 에이전트면 빈 문자열) |
| ``workspace_paths`` | Antigravity 전부 | 대화가 연 폴더들 — ``cwd`` 가 비었을 때 저장소를 찾는 자리 |
| ``root_session_id`` | Antigravity 전부 | 이 대화를 시작한 맨 위 대화의 식별자 |

★**타입을 믿지 않는다**: 이 JSON은 우리가 만든 것이 아니라 남이 준 것이라, 칸이
없거나 다른 타입으로 올 수 있다. 조회는 전부 «없으면 빈 것»으로 답하고 **예외를
안 낸다** — 훅의 규율은 항상 exit 0이고, 여기서 타입 하나로 죽으면 그 규율이 이
층에서부터 깨진다. 못 읽은 사실 자체는 :meth:`parse` 가 올리는 예외로 서고,
그것을 일지에 싣는 것은 :func:`~lncontextservice.hooks.hook_entry.run_hook` 의 몫이다.

★**``tool_response`` 는 타입이 아예 안 정해져 있다**: 호스트 스키마가 그 칸을
«무엇이든»으로 열어 두었다(Codex의 PostToolUse 스키마에서 그 칸만 ``true``). 그래서
:meth:`tool_response` 가 하는 일은 «텍스트를 꺼낼 수 있으면 꺼내고, 아니면 없는 것»
이다 — 모르는 그릇의 속을 뒤지지 않는다. 그 빈 답이 무엇을 뜻하는지는 읽는 쪽이
정하고, 지금 읽는 쪽의 규율은 «모르면 성공이 아니다»이다(:mod:`~lncontextservice.hooks.
patch_apply_outcome`).
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Mapping

from lncontextservice.hooks.tool_compat import canonical_tool_name

# 호스트 스키마의 칸 이름 — 이 문자열들의 SSOT가 여기다.
FIELD_EVENT = "hook_event_name"
FIELD_CWD = "cwd"
FIELD_SESSION = "session_id"
FIELD_TOOL_NAME = "tool_name"
FIELD_TOOL_INPUT = "tool_input"
FIELD_TOOL_RESPONSE = "tool_response"
FIELD_SOURCE = "source"
FIELD_TRIGGER = "trigger"
FIELD_TURN = "turn_id"
FIELD_TOOL_USE = "tool_use_id"
# 하위 에이전트 안에서 발화한 훅과 그 에이전트의 SubagentStart·SubagentStop 만 싣는다 —
# ``agent_type`` 만 있고 이것이 없으면 ``--agent`` 로 띄운 주 스레드다.
FIELD_AGENT = "agent_id"
# 하위 에이전트의 종류 — 관측만 한다. Claude Code 데스크톱·/compact 는 시작
# 없이 오는 내부 에이전트의 SubagentStop 에 빈 문자열로 싣는다.
FIELD_AGENT_TYPE = "agent_type"
# Antigravity 의 다중 폴더 대화 — 호스트의 ``workspacePaths``·``rootConversationId`` 를 엔트리가 이 이름으로 옮긴다.
FIELD_WORKSPACE_PATHS = "workspace_paths"
FIELD_ROOT_SESSION = "root_session_id"


class HookPayload:
    """훅 payload 하나 — 호스트 스키마를 아는 유일한 자리."""

    def __init__(self, fields: Mapping[str, Any]) -> None:
        self._fields: Dict[str, Any] = dict(fields)

    # ------------------------------------------------------------------ 생성

    @classmethod
    def parse(cls, raw: str) -> "HookPayload":
        """stdin 원문 → payload. **깨졌으면 올린다**(부르는 쪽이 일지에 싣는다).

        빈 입력은 깨진 것이 아니라 «payload 없이 불렸다»이므로 빈 payload다 —
        훅을 손으로 불러 보는 자리(스모크)가 그 꼴이고, 그 자리를 예외로 막으면
        실 배선을 확인할 길이 없어진다.
        """
        if not raw.strip():
            return cls({})
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError(
                f"the hook payload is not an object — {type(parsed).__name__}"
            )
        return cls(parsed)

    def with_default_shell(self, default: str) -> "HookPayload":
        """Codex default for a missing Bash/exec_command shell; preserve raw names."""
        inputs = self.tool_input()
        if (not default or canonical_tool_name(self.tool_name()) not in {"Bash", "exec_command"}
                or "shell" in inputs):
            return self
        return HookPayload({**self._fields, FIELD_TOOL_INPUT: {**inputs, "shell": default}})

    def with_source(self, source: str) -> "HookPayload":
        """같은 payload 에 ``source`` 칸만 바꿔 새 인스턴스를 돌려준다."""
        return HookPayload({**self._fields, FIELD_SOURCE: source})

    # ------------------------------------------------------------------ 조회

    def text(self, name: str) -> str:
        """문자열 칸 — 없거나 다른 타입이면 빈 문자열."""
        value = self._fields.get(name)
        return value.strip() if isinstance(value, str) else ""

    def mapping(self, name: str) -> Mapping[str, Any]:
        """객체 칸 — 없거나 다른 타입이면 빈 매핑."""
        value = self._fields.get(name)
        return value if isinstance(value, Mapping) else {}

    def boolean(self, name: str) -> bool | None:
        value = self._fields.get(name)
        return value if type(value) is bool else None

    def integer(self, name: str) -> int | None:
        value = self._fields.get(name)
        return value if type(value) is int else None

    def reminder_request(self, host: str) -> str:
        return self.text("prompt_id") if host == "claude" else self.turn()

    def event(self) -> str:
        return self.text(FIELD_EVENT)

    def cwd(self) -> str:
        return self.text(FIELD_CWD)

    def session(self) -> str:
        return self.text(FIELD_SESSION)

    def workspace_paths(self) -> tuple[str, ...]:
        """대화가 연 폴더들 — 목록이 아니면 비고, 문자열이 아니거나 빈 원소는 거른다."""
        value = self._fields.get(FIELD_WORKSPACE_PATHS)
        if not isinstance(value, (list, tuple)):
            return ()
        return tuple(path.strip() for path in value if isinstance(path, str) and path.strip())

    def root_session(self) -> str:
        return self.text(FIELD_ROOT_SESSION)

    def turn(self) -> str:
        return self.text(FIELD_TURN)

    def tool_use(self) -> str:
        return self.text(FIELD_TOOL_USE)

    def agent(self) -> str | None:
        """하위 에이전트 식별 — 비지 않은 문자열이면 그 값, 아니면 ``None``(주 스레드)."""
        return self.text(FIELD_AGENT) or None

    def agent_type(self) -> str | None:
        """하위 에이전트 종류 칸 그대로 — 문자열이면 빈 것도 그 값, 아니면 ``None``."""
        value = self._fields.get(FIELD_AGENT_TYPE)
        return value if isinstance(value, str) else None

    def execution_cwd(self) -> str:
        """명시 위치가 없으면 저장소 발견의 출발 cwd로 파일 후보를 해석한다."""
        return self._execution_directory()[0]

    def _execution_directory(self) -> tuple[str, str]:
        """경로와 출처를 함께 고른다. 잘못된 override는 기본 위치로 덮지 않는다."""
        for field in ("workdir", "cwd"):
            if field in self.tool_input():
                value = self.tool_input()[field]
                path = value if isinstance(value, str) and os.path.isabs(value) else ""
                return path, f"tool_input.{field}"
        return self.cwd(), "payload.cwd"

    def shell_outcome(self) -> str:
        """명령 결과이지 파일 접근 결과가 아니다. 출력 본문의 가짜 종료 문구는 안 읽는다."""
        value = self._fields.get(FIELD_TOOL_RESPONSE)
        if isinstance(value, Mapping):
            code = value.get("exit_code")
            if isinstance(code, int) and not isinstance(code, bool):
                return "success" if code == 0 else "failure"
            if value.get("session_id") is not None:
                return "running"
            return "unknown"
        parts = re.split(
            r"(?m)^(?:Final output|Output):", self.tool_response(), maxsplit=1
        )
        header = parts[0]
        code_match = re.search(
            r"(?m)^(?:Process exited with code |Exit code: )(-?[0-9]+)\s*$",
            header,
        )
        if code_match and len(parts) == 2:
            return "success" if int(code_match[1]) == 0 else "failure"
        if re.search(r"(?m)^Process running with session ID ", header):
            return "running"
        return "unknown"

    def shell_metadata_diagnostic(self) -> str:
        """값·원문 없이 호스트가 보존한 칸의 형태만 진단한다."""
        fields = self.tool_input()
        positions = []
        for field in ("workdir", "cwd"):
            if field not in fields:
                state = "missing"
            else:
                value = fields[field]
                state = (
                    "absolute"
                    if isinstance(value, str) and os.path.isabs(value)
                    else "invalid"
                )
            positions.append(f"input_{field}={state}")
        if FIELD_TOOL_RESPONSE not in self._fields:
            shape = "missing"
        else:
            value = self._fields[FIELD_TOOL_RESPONSE]
            if isinstance(value, Mapping):
                code = value.get("exit_code")
                shape = (
                    "object_with_exit_code"
                    if isinstance(code, int) and not isinstance(code, bool)
                    else "object_without_valid_exit_code"
                )
            elif isinstance(value, str):
                shape = "text"
            elif isinstance(value, list):
                shape = "list"
            elif value is None:
                shape = "null"
            else:
                shape = "other"
        cwd, source = self._execution_directory()
        basis = source if os.path.isabs(cwd) else "unavailable"
        return ", ".join((*positions, f"response_shape={shape}", f"path_base={basis}"))

    def tool_name(self) -> str:
        return self.text(FIELD_TOOL_NAME)

    def tool_input(self) -> Mapping[str, Any]:
        return self.mapping(FIELD_TOOL_INPUT)

    def tool_response(self) -> str:
        """도구 응답의 텍스트 — **꺼낼 수 있으면, 아니면 빈 문자열**.

        규칙은 둘뿐이다: 문자열이면 **그대로**(다듬지 않는다 — 읽는 쪽이 안을
        찾지 겉을 맞추지 않는다), 열이면 문자열 조각만 줄로 이어 붙인다
        (:func:`~lncontextservice.hooks.file_tool_table._patch_text` 와 같은 규칙 · 같은
        이유). 그 밖(객체·숫자·널·칸 없음)은 **빈 문자열**이다 — 모르는 그릇에서
        텍스트를 짐작해 꺼내면 그 짐작이 곧 형식 파서로 자란다.
        """
        value = self._fields.get(FIELD_TOOL_RESPONSE)
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            parts: List[str] = [part for part in value if isinstance(part, str)]
            return "\n".join(parts)
        return ""

    def tool_response_value(self) -> Any:
        """도구 응답 칸의 값 그대로 — 그릇의 꼴을 아는 읽는 쪽에만 넘긴다.

        :meth:`tool_response` 는 텍스트만 꺼내므로 Claude Code 의 MCP 응답(내용 블록
        열)을 빈 문자열로 만든다. ln-context 응답을 읽는 두 쪽 — 기록 판정과 문맥
        결속 — 은 그 꼴들을 :func:`~lncontextservice.surface.response_envelope.
        surface_object_of` 로 벗기므로 값 자체를 받는다. 칸이
        없으면 ``None``.
        """
        return self._fields.get(FIELD_TOOL_RESPONSE)

    def source(self) -> str:
        return self.text(FIELD_SOURCE)

    def trigger(self) -> str:
        return self.text(FIELD_TRIGGER)
