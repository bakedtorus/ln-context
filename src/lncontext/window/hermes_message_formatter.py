"""HermesMessageFormatter — hermes 스키마를 읽는 구현체 하나.

:class:`~lncontext.window.message_formatter.MessageFormatter` 포트의 첫 구현체다.
**자족한다**: 표준 라이브러리(``hashlib``·``json``) 말고는 아무것도 안 물어서,
호스트 스키마 지식이 패키지 안쪽으로 새어 들어오는 길이 없다.

★**다른 형식은 이 로직을 나눠 쓰지 않고 자기 구현체를 세운다.** 「거의 같으니
상속해서 두 칸만 고치자」는 순간 두 호스트의 스키마가 한 파일에서 얽혀, 한쪽을
고칠 때마다 다른 쪽을 깨뜨렸는지 아무도 모르게 된다.

아는 어휘 셋:

- **도구 이름** — 파일 도구(``read_file``·``write_file``·``patch``). 나머지는
  전부 ``general``(호스트 todo 도구도 그렇다 — 추적 단위가 항목이 된 뒤로
  «리스트가 끝났나»는 유지 가치의 눈금이 아니다).
- **경로 칸** — 도구마다 경로가 실린 칸 이름이 다르다(``patch`` 는 둘).
- **지연 도구 껍질** — 호스트는 지연 등록된 도구를 바깥 이름 ``tool_call`` 로
  부르고, 실제 이름과 인자를 그 호출의 인자 안에 싣는다
  (``{"name": …, "arguments": {…}}``). 이름 하나에 부류·경로·번호 수확이 전부
  달려 있어 껍질을 여기서 안 벗기면 그 호스트의 창에서 항목 좌표
  압축이 통째로 무동작한다. **벗기는 자리는 여기 한 겹뿐**이다 — 소비처는
  포매터가 주는 이름을 믿는 것이 설계다.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional, Set, Tuple

from lncontext.window.message_formatter import MessageFormatter, Msg

FILE_TOOLS: Set[str] = {"read_file", "write_file", "patch"}
MD_EXTENSIONS: Set[str] = {".md", ".mdx"}

# 도구 이름 → 경로가 실린 칸들. 여러 칸인 것은 도구가 실제로 둘을 받기 때문이다.
PATH_KEYS: Dict[str, Tuple[str, ...]] = {
    "read_file": ("path",),
    "write_file": ("path",),
    "patch": ("path", "old_path"),
}

# 합성 비계에 호스트가 실제로 찍는 표식 둘. 「_synthetic」 같은 이름은 호스트가
# 안 쓰므로 넣지 않는다 — 안 도는 분기는 검증도 안 된다.
SYNTHETIC_MARKS: Tuple[str, ...] = (
    "_empty_recovery_synthetic",
    "_thinking_prefill",
)

# 지연 도구 껍질의 바깥 이름. 이 이름으로 온 호출은 실제 이름과 인자를 자기
# 인자 안에 싣는다.
DEFERRED_WRAPPER = "tool_call"


class HermesMessageFormatter(MessageFormatter):
    """hermes 메시지 dict를 도메인 성질로 읽는다."""

    # ------------------------------------------------------------ 역할·내용

    def role(self, msg: Msg) -> str:
        return str(msg.get("role") or "")

    def content_text(self, msg: Msg) -> str:
        content = msg.get("content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(self._part_texts(content))
        return str(content)

    def _part_texts(self, content: List[Any]) -> List[str]:
        parts: List[str] = []
        for item in content:
            text = self._item_text(item)
            if text is not None:
                parts.append(text)
        return parts

    @staticmethod
    def _item_text(item: Any) -> Optional[str]:
        if isinstance(item, str):
            return item
        if isinstance(item, dict):
            text = item.get("text")
            if isinstance(text, str):
                return text
        return None

    def has_reasoning(self, msg: Msg) -> bool:
        return bool(msg.get("reasoning") or msg.get("reasoning_content"))

    def has_tool_calls(self, msg: Msg) -> bool:
        tool_calls = msg.get("tool_calls")
        return isinstance(tool_calls, list) and bool(tool_calls)

    def is_synthetic(self, msg: Msg) -> bool:
        return any(bool(msg.get(mark)) for mark in SYNTHETIC_MARKS)

    def is_empty_assistant(self, msg: Msg) -> bool:
        """내용 없는 assistant인가 — **툴콜을 나르면 아니다**.

        ★**호출이 곧 내용이다.** 도구를 부르는 assistant는 산문이 비는 것이
        보통이라(모델이 말 없이 도구만 부른다), content만 보면 그 메시지가
        «빈 비계»로 잡힌다. 그것을 :class:`~lncontext.window.filter_low_value.
        LowValueFilter` 가 홀로 걷어내면 뒤따르던 ``tool`` 결과들이 **주인 없는
        고아**로 남는다 — 툴 그룹 원자성(호출+결과 = 한 splice) 위반이고, 고아
        청소(:meth:`~lncontext.window.filter_tool_prune.ToolPruneFilter.
        _prune_orphans`)는 예산 문 뒤에 있어 예산이 닫히면 그 잔해가 창에
        그대로 남는다. v0.2에서 계승된 잠복 결함이라 0.3에서 판정을 좁혔다.
        """
        if self.role(msg) != "assistant":
            return False
        if self.has_tool_calls(msg):
            return False
        content = self.content_text(msg)
        return not content or content == "(empty)"

    # ------------------------------------------------------------ 구조 사실

    def tool_kinds(self, msg: Msg) -> List[str]:
        return [self._kind_of(name) for name in self.tool_names(msg)]

    @staticmethod
    def _kind_of(name: str) -> str:
        # 계약: 이 문자열들은 compression_tier의 ``KIND_*`` 와 **같아야** 한다.
        # import가 아니라 리터럴인 이유는 이 구현체를 잎으로 두기 위해서다
        # (시험이 그 어긋남을 지킨다).
        if name in FILE_TOOLS:
            return "file"
        return "general"

    def all_paths_are_docs(self, msg: Msg) -> bool:
        paths = [path for path, _ in self.file_operations(msg)]
        return bool(paths) and all(self._is_md(path) for path in paths)

    @staticmethod
    def _is_md(path: str) -> bool:
        if not path:
            return False
        dot = path.rfind(".")
        extension = path[dot:].lower() if dot >= 0 else ""
        return extension in MD_EXTENSIONS

    # ------------------------------------------------------------ 도구·경로

    def tool_names(self, msg: Msg) -> List[str]:
        tool_calls = msg.get("tool_calls")
        if not isinstance(tool_calls, list):
            return []
        names: List[str] = []
        for call in tool_calls:
            name = self._call_name(call)
            if name:
                names.append(name)
        return names

    @classmethod
    def _call_name(cls, call: Any) -> str:
        if not isinstance(call, dict):
            return ""
        function = call.get("function", {})
        if isinstance(function, dict):
            return cls._unwrapped(function)[0]
        if isinstance(function, str):
            return function
        return ""

    def call_arguments(self, msg: Msg) -> List[Tuple[str, Dict[str, Any]]]:
        """``(도구이름, 인자 dict)`` — hermes 는 인자를 JSON 문자열로 싣는다."""
        tool_calls = msg.get("tool_calls")
        if not isinstance(tool_calls, list):
            return []
        found: List[Tuple[str, Dict[str, Any]]] = []
        for call in tool_calls:
            if not isinstance(call, dict):
                continue
            function = call.get("function", {})
            if not isinstance(function, dict):
                continue
            name, arguments = self._unwrapped(function)
            if not name:
                continue
            found.append((name, arguments))
        return found

    @classmethod
    def _unwrapped(cls, function: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """``function`` 칸 → 실제 ``(이름, 인자)``. 지연 껍질이면 안쪽 것이다.

        ★**안쪽 이름이 없거나 문자열이 아니면 껍질 이름 그대로 답한다** — 지어낸
        이름은 부류·경로 판정을 조용히 거짓으로 만든다. 안쪽 ``arguments`` 는
        dict가 보통이지만 JSON 문자열로 오는 길도 :meth:`_parsed_arguments` 가
        같이 편다.
        """
        name = str(function.get("name", "") or "")
        arguments = cls._parsed_arguments(function.get("arguments", {}))
        if name != DEFERRED_WRAPPER:
            return name, arguments
        inner_name = arguments.get("name")
        if not isinstance(inner_name, str) or not inner_name:
            return name, arguments
        return inner_name, cls._parsed_arguments(arguments.get("arguments", {}))

    def file_operations(self, msg: Msg) -> List[Tuple[str, str]]:
        return [
            (path, name)
            for name, arguments in self.call_arguments(msg)
            for path in self._paths_of(name, arguments)
        ]

    def file_paths(self, msg: Msg) -> List[str]:
        return [path for path, _ in self.file_operations(msg)]

    @staticmethod
    def _parsed_arguments(arguments: Any) -> Dict[str, Any]:
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except (json.JSONDecodeError, ValueError, TypeError):
                return {}
        return arguments if isinstance(arguments, dict) else {}

    def _paths_of(
        self, tool_name: str, arguments: Dict[str, Any]
    ) -> List[str]:
        if tool_name not in PATH_KEYS:
            return []
        paths: List[str] = []
        for key in PATH_KEYS[tool_name]:
            paths.extend(self._path_values(arguments.get(key)))
        return paths

    @staticmethod
    def _path_values(value: Any) -> List[str]:
        if isinstance(value, str) and value:
            return [value]
        if isinstance(value, list):
            return [item for item in value if isinstance(item, str) and item]
        return []

    def extract_tool_result(self, msg: Msg) -> Optional[Tuple[str, str]]:
        if self.role(msg) != "tool":
            return None
        call_id = msg.get("tool_call_id") or ""
        if not call_id:
            return None
        content = msg.get("content", "")
        if not isinstance(content, str):
            content = str(content)
        return (str(call_id), content)

    # ---------------------------------------------------------------- 동일성

    def content_key(self, msg: Msg) -> str:
        role = self.role(msg)
        content = self.content_text(msg)
        return hashlib.sha256(
            f"{role}\x00{content}".encode("utf-8")
        ).hexdigest()[:16]

    # -------------------------------------------------------- 형식보존 쓰기

    def without_tool_calls(self, msg: Msg) -> Msg:
        stripped = dict(msg)
        stripped.pop("tool_calls", None)
        return stripped

    def without_reasoning(self, msg: Msg) -> Msg:
        stripped = dict(msg)
        stripped.pop("reasoning", None)
        stripped.pop("reasoning_content", None)
        return stripped

    def with_content(self, msg: Msg, content: str) -> Msg:
        replaced = dict(msg)
        replaced["content"] = content
        return replaced
