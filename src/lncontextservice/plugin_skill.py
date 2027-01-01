"""공통 사용법에 해당 호스트의 호출 안내만 더해 공급한다.

전달 경계 변경은 fresh·resume·compact를 각각 검증한다. Hermes에서는
인사에 좌표를 싣지 않으며, 모든 호스트에서 무관한 발화는 기록 조회를 유발하지
않아야 한다. 공급과 노출 장부 초기화의 구현은 각 호스트 어댑터가 소유한다.
"""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from lnportableio.text_file import decode_text

SKILL_RESOURCE = "skills/software-design/ln-context-plugin/SKILL.md"
HERMES_RESOURCE = "skills/software-design/ln-context-plugin/references/hermes.md"
# 역할 지침 — 세션 매뉴얼에 싣지 않고, 역할을 선언할 때 그 역할의 항목만 나간다.
ROLES_RESOURCE = "skills/software-design/ln-context-plugin/references/roles.md"
REFERENCES_RESOURCE = "skills/software-design/ln-context-plugin/references"
MCP_GUIDANCE_RESOURCE = "skills/software-design/ln-context-plugin/references/mcp-guide.md"
RUNTIME_START = "<!-- ln-context-runtime-contract:start -->"
RUNTIME_END = "<!-- ln-context-runtime-contract:end -->"
RUNTIME_MAX_CHARS = 2_000
MANUAL_MAX_CHARS = 12_000
MANUAL_TRANSPORT_ENV = "LN_CONTEXT_MANUAL_TRANSPORT"
SESSION_START_TRANSPORT = "session-start"


class PluginSkillError(RuntimeError):
    """플러그인 스킬의 실행 계약을 안전하게 읽을 수 없다."""


def skill_text() -> str:
    """배포물에 함께 실린 플러그인 스킬 전문."""
    return _resource_text(SKILL_RESOURCE)


def _resource_text(resource: str) -> str:
    try:
        return decode_text(files("lncontext").joinpath(resource).read_bytes())
    except Exception as unreadable:  # noqa: BLE001 — fail-closed 경계다.
        raise PluginSkillError(
            f"the plugin skill could not be read: {resource} — {unreadable}"
        ) from unreadable


def extract_runtime_contract(text: str) -> str:
    """SKILL.md 전문 → 표식 사이의 실행 계약 하나."""
    starts = text.count(RUNTIME_START)
    ends = text.count(RUNTIME_END)
    if starts != 1 or ends != 1:
        raise PluginSkillError(
            "the plugin skill runtime-contract markers have to appear exactly "
            f"once each: start={starts} end={ends}"
        )
    before, rest = text.split(RUNTIME_START, 1)
    if RUNTIME_END not in rest:
        raise PluginSkillError("the plugin skill runtime-contract markers are reversed")
    contract, after = rest.split(RUNTIME_END, 1)
    del before, after
    contract = contract.strip()
    if not contract:
        raise PluginSkillError("the plugin skill runtime contract is empty")
    if len(contract) > RUNTIME_MAX_CHARS:
        raise PluginSkillError(
            "the plugin skill runtime contract is over the warm-up budget: "
            f"{len(contract)}>{RUNTIME_MAX_CHARS}"
        )
    return contract


def warm_up_manual(host: str = "common") -> str:
    """메타데이터와 검증 표식을 제외한 사용법. 타 호스트의 안내는 읽지 않는다."""
    if host not in ("common", "hermes"):
        raise PluginSkillError(f"unknown manual host: {host!r}")
    manual = skill_text().strip()
    extract_runtime_contract(manual)
    if manual.startswith("---\n"):
        _, separator, manual = manual[4:].partition("\n---\n")
        if not separator:
            raise PluginSkillError("the plugin skill frontmatter is not closed")
    manual = manual.replace(RUNTIME_START, "").replace(RUNTIME_END, "").strip()
    if host == "hermes":
        supplement = _resource_text(HERMES_RESOURCE).strip()
        if not supplement:
            raise PluginSkillError("the Hermes tool-access guide is empty")
        manual += "\n\n" + supplement
    if not manual:
        raise PluginSkillError("the plugin skill text is empty")
    if len(manual) > MANUAL_MAX_CHARS:
        raise PluginSkillError(
            "the plugin skill text is over the warm-up budget: "
            f"{len(manual)}>{MANUAL_MAX_CHARS}"
        )
    return manual


def role_guidance() -> str:
    """역할 지침 전문 — ``declare_roles`` 의 응답이 이 글에서 선언한 역할의 항목을 자른다.

    세션 매뉴얼(:func:`warm_up_manual`)에는 들지 않으므로 그 예산을 쓰지 않는다. 읽지 못하거나 비었으면 크게 끝난다.
    """
    text = _resource_text(ROLES_RESOURCE).strip()
    if not text:
        raise PluginSkillError("the role guidance is empty")
    return text


def references_directory() -> str:
    """배포된 플러그인 스킬의 ``references/`` 디렉터리의 절대 경로.

    온보딩 블록을 읽지 않는 호스트의 훅이 :func:`warm_up_manual` 뒤에 붙인다. 디렉터리가 없거나 목록을 읽지 못하면
    크게 끝난다.
    """
    directory = Path(str(files("lncontext").joinpath(REFERENCES_RESOURCE))).absolute()
    try:
        next(directory.iterdir(), None)
    except OSError as unreadable:
        raise PluginSkillError(
            f"the plugin skill references directory could not be read: {directory} — {unreadable}"
        ) from unreadable
    return str(directory)


def mcp_instructions(transport: str = "instructions") -> str:
    """훅 전달을 명시한 연결만 짧은 안내를 쓴다. 기본은 전문 공급이다."""
    manual = warm_up_manual()
    if transport == "instructions":
        return manual
    if transport != SESSION_START_TRANSPORT:
        raise PluginSkillError(f"unknown manual transport: {transport!r}")
    guidance = _resource_text(MCP_GUIDANCE_RESOURCE).strip()
    if not guidance or len(guidance) > 512:
        raise PluginSkillError("the plugin skill MCP guidance must contain 1..512 characters")
    path = files("lncontext").joinpath(SKILL_RESOURCE)
    return f"{guidance}\nManual file: {path}"
