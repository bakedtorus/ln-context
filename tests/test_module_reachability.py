"""Every module under ``src/`` is reached from an entry point.

A module nothing calls is dead code or code not wired yet, and the two look the same, so neither is kept: the set of
modules no entry point reaches has to be empty. The computation reads the files with ``ast`` and imports nothing.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Dict, Set

SRC = Path(__file__).resolve().parents[1] / "src"

# Every door this package is entered by: the MCP server, the Hermes plugin, the host hooks, the installers, and the
# command line tools the installer delegates to.
ENTRY_POINTS = (
    "lncontextservice.surface.mcp_server",
    "lncontextservice.access.direct_owner_service",
    "lnhermes",
    "lncontextservice.hooks.session_start",
    "lncontextservice.hooks.post_tool_use",
    "lncontextservice.hooks.pre_compact",
    "lncontextservice.hooks.codex_session_start",
    "lncontextservice.surface.cc_precompact_hook",
    "lninstaller.__main__",
    "lncontextservice.installer.__main__",
    "lncontext.archive.cli",
    "lncontext.recovery.cli",
    "lncontextservice.stage_definition_cli",
    "lncontextservice.access.store_label_door",
)


def _module_name(path: Path) -> str:
    """`src/` 기준 상대 경로를 점 표기 모듈 이름으로."""
    parts = list(path.relative_to(SRC).parts)
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    else:
        parts[-1] = parts[-1][: -len(".py")]
    return ".".join(parts)


def _source_modules() -> Dict[str, Path]:
    return {_module_name(p): p for p in sorted(SRC.rglob("*.py"))}


def _dotted_prefixes(name: str) -> Set[str]:
    """`a.b.c` -> {`a`, `a.b`, `a.b.c`} — 패키지 사슬도 함께 잡는다."""
    parts = name.split(".")
    return {".".join(parts[:index]) for index in range(1, len(parts) + 1)}


def _imports_of(module: str, modules: Dict[str, Path]) -> Set[str]:
    """한 모듈이 여는 «`src/` 안의» 모듈들.

    함수 안에 숨은 지연 import 도 센다(`ast.walk` 는 트리 전체를 돈다). `from pkg
    import name` 의 `name` 이 하위 모듈일 수 있으므로 그 조합도 확인한다.
    """
    path = modules[module]
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    found: Set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found |= _dotted_prefixes(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".") if package else []
                climb = node.level - 1
                if climb:
                    base = base[: len(base) - climb]
                prefix = ".".join(base)
                target = f"{prefix}.{node.module}" if node.module else prefix
            else:
                target = node.module or ""
            if not target:
                continue
            found |= _dotted_prefixes(target)
            found |= {f"{target}.{alias.name}" for alias in node.names}

    return found & set(modules)


def _reachable(modules: Dict[str, Path]) -> Set[str]:
    seen: Set[str] = set()
    pending = [entry for entry in ENTRY_POINTS if entry in modules]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(_imports_of(current, modules) - seen)

    # 패키지 `__init__` 은 그 아래 무엇이든 도달하면 함께 도달한 것이다 — 비어
    # 있어도 import 사슬이 그것을 통과한다.
    for name, path in modules.items():
        if path.name == "__init__.py" and any(
            other.startswith(f"{name}.") for other in seen
        ):
            seen.add(name)
    return seen


def test_every_src_module_is_reachable_from_an_entry_point() -> None:
    modules = _source_modules()
    assert [entry for entry in ENTRY_POINTS if entry not in modules] == []
    unreachable = sorted(set(modules) - _reachable(modules))
    assert not unreachable, "no entry point reaches these modules — wire them or remove them: " + ", ".join(unreachable)
