"""별칭은 표시에만 산다. 구획·범위·경로·미확정 결과를 원문으로 복원하고 예산을 검증한다."""

import re
import json

import pytest

from lncontextservice.hooks import session_supply_notice
from lncontextservice.hooks.observed_path import (
    OP_READ, OP_READ_CANDIDATE, OP_WRITE, ObservedPath, grouped_by_operation,
)
from lncontextservice.hooks.session_supply_notice import SessionSupplyNotice
from lncontextservice.hooks.supply_material import (
    SECTION_CURRENT, SECTION_LEGACY, SECTION_OTHER, STATUS_OK, RecentSection,
    ScopedObservations, SupplyMaterial,
)
from lncontextservice.hooks.supply_request import SupplyScope
from lncontext.interface_text import text

ROOT = "/Users/example/workspace/project-with-a-long-name/"
MINE = SupplyScope("local", "claude", "11111111-2222-3333-4444-000000000000")
THEIRS = SupplyScope("local", "codex", "11111111-2222-3333-4444-000000000001")


def _rows(scope: SupplyScope | None, ops: list[str], offset: int) -> tuple[ObservedPath, ...]:
    fields = {} if scope is None else {
        "session_id": scope.session_id, "host": scope.host, "source_namespace": scope.source_namespace,
    }
    return tuple(
        ObservedPath(
            ROOT + f"src/file{offset + i}.py", op, float(offset + i),
            outcome="failure" if op == OP_READ_CANDIDATE else "", **fields,
        )
        for i, op in enumerate(ops)
    )


def material() -> SupplyMaterial:
    """세 구획 — 이 세션·다른 세션·legacy(범위 없는 v2 줄)와 밖의 경로 하나."""
    mine = _rows(MINE, [OP_READ, OP_WRITE, OP_READ_CANDIDATE] * 3, 0)
    theirs = _rows(THEIRS, [OP_READ, OP_WRITE, OP_READ_CANDIDATE] * 3, 100)
    legacy = tuple(
        ObservedPath(ROOT + f"src/old{i}.py", OP_READ, 200.0 + i, session_id="v2-session")
        for i in range(3)
    ) + (ObservedPath("/private/tmp/outside.py", OP_READ, 300.0, session_id="v2-session"),)
    return SupplyMaterial(
        sections=(
            RecentSection(SECTION_CURRENT, STATUS_OK, (ScopedObservations(MINE, MINE.text(), mine),)),
            RecentSection(SECTION_OTHER, STATUS_OK, (ScopedObservations(THEIRS, THEIRS.text(), theirs),)),
            RecentSection(SECTION_LEGACY, STATUS_OK, (ScopedObservations(None, "v2-session", legacy),)),
        ),
        applied_scope=MINE,
    )


def decode(block: str) -> list[tuple[str, str, str, str, str]]:
    """문면 → (구획, 범위 라벨, 행위, 원문 경로, 결과) — 접두사 별칭을 되돌린다."""
    prefix = ""
    decoded = []
    section = scope = operation = ""
    for line in block.splitlines():
        stripped = line.strip()
        if stripped.startswith("Path @/ = "):
            prefix = stripped.split(" = ", 1)[1]
        elif line.startswith("  this session ("):
            section, scope = "current", line[len("  this session ("):-2]
        elif line.startswith("  other sessions"):
            section = "other"
        elif line.startswith("  predecessor sessions"):
            section = "predecessor"
        elif line.startswith("  legacy observations"):
            section = "legacy"
        elif stripped.startswith("session ") and stripped.endswith(":"):
            scope = stripped[len("session "):-1]
        elif stripped.startswith("- "):
            body = stripped[2:]
            outcome = ""
            if " (command outcome: " in body:
                body, outcome = body.rsplit(" (command outcome: ", 1)
                assert outcome.endswith("; reading unconfirmed)")
                outcome = outcome.split(";", 1)[0]
            if body.startswith("@/"):
                assert prefix
                body = prefix + body[2:]
            decoded.append((section, scope, operation, body, outcome))
        elif stripped.endswith(":") and not stripped.startswith("Omitted"):
            operation = stripped[:-1]
    return decoded


def _expected(built: SupplyMaterial) -> list[tuple[str, str, str, str, str]]:
    rows = []
    for section in built.sections:
        for group in section.groups:
            label = group.scope.text() if section.kind == SECTION_CURRENT else (
                f"{group.scope.session_key().text()} (source {group.scope.source_namespace})"
                if group.scope is not None else f"{group.session_label} (unverified)"
            )
            for op, observed in grouped_by_operation(group.observed):
                for one in observed:
                    rows.append((section.kind, label, op, one.path, one.outcome))
    return rows


def test_aliases_roundtrip_every_observation_and_leave_source_unchanged() -> None:
    built = material()
    before = tuple(one.as_dict() for one in built.recent)
    block = SessionSupplyNotice(built)._recent_block()

    assert decode(block) == _expected(built)
    assert tuple(one.as_dict() for one in built.recent) == before
    assert "Path @/ = " in block
    assert "/private/tmp/outside.py" in block
    # 이 세션이 먼저, 다른 세션이 그 다음, legacy 가 마지막이다.
    assert block.index("this session") < block.index("other sessions") < block.index("legacy")


def test_narrow_budgets_never_hide_omissions(monkeypatch) -> None:
    built = material()
    total = len(built.recent)
    for budget in range(100, 4100, 41):
        monkeypatch.setattr(session_supply_notice, "RECENT_ACCESS_MAX_CHARS", budget)
        block = SessionSupplyNotice(built)._recent_block()
        decoded = decode(block)
        assert len(block) <= budget
        missing = re.search(r"Omitted (\d+) access observations", block)
        assert len(decoded) + (int(missing[1]) if missing else 0) == total
        # 예산이 줄면 다른 세션·legacy 가 먼저 빠진다 — 이 세션의 줄이 먼저 실린다.
        kinds = [row[0] for row in decoded]
        assert kinds == sorted(kinds, key=("current", "other", "legacy").index)


def test_single_short_values_keep_literal_output() -> None:
    notice = SessionSupplyNotice(SupplyMaterial.with_recent(recent=(ObservedPath("/a.py", OP_READ, 1.0),)))
    assert notice._recent_block() == "  this session (unscoped):\n    read:\n      - /a.py"


def test_prefix_matching_keeps_neighbour_directory_and_dot_segments_literal() -> None:
    built = material()
    extra = (
        ObservedPath(ROOT[:-1] + "-other/x.py", OP_READ, 1.0),
        ObservedPath(ROOT + "src/../a.py", OP_READ, 2.0),
    )
    current = built.sections[0]
    widened = SupplyMaterial(
        sections=(
            RecentSection(SECTION_CURRENT, STATUS_OK, (
                ScopedObservations(MINE, MINE.text(), current.groups[0].observed + extra),
            )),
        ) + built.sections[1:],
        applied_scope=MINE,
    )
    block = SessionSupplyNotice(widened)._recent_block()
    assert {row[3] for row in decode(block)} == {one.path for one in widened.recent}


@pytest.mark.parametrize("host", ["codex", "cc"])
@pytest.mark.parametrize("source", ["startup", "clear", "compact", "resume"])
def test_compressed_material_reaches_both_host_envelopes(
    tmp_path, capsys, host: str, source: str,
) -> None:
    from hook_stage import HookStage
    from write_stage import CONCEPT, STRUCTURE
    from lncontextservice.hooks import codex_session_start, session_start
    from lncontextservice.hooks.hook_site import HookSite
    from lncontextservice.surface.session_state import SessionKey

    namespace = "codex" if host == "codex" else "claude"
    scope = SupplyScope("local", namespace, MINE.session_id)
    stage = HookStage(tmp_path / "project")
    try:
        parent = stage.plant("shared ancestor context " * 4, CONCEPT)
        for index in range(8):
            stage.plant(f"leaf {index}", STRUCTURE, parent)
        site = HookSite.beneath(str(stage.root), SessionKey(namespace, scope.session_id))
        assert site is not None
        for one in _rows(scope, [OP_READ, OP_WRITE, OP_READ_CANDIDATE] * 3, 0):
            site.observed_paths().append(one)
        for one in _rows(THEIRS, [OP_WRITE], 50):
            site.observed_paths().append(one)
        module = codex_session_start if host == "codex" else session_start
        assert module.run_hook(
            module.HOOK_NAME, module.handle,
            stage.payload(hook_event_name="SessionStart", source=source, session_id=scope.session_id),
            namespace=namespace,
        ) == 0
        output = capsys.readouterr().out
        if source == "resume":
            assert output == ""
            return
        if host == "codex":
            envelope = json.loads(output)["hookSpecificOutput"]
            assert envelope["hookEventName"] == "SessionStart"
            output = envelope["additionalContext"]
        # 기점 없는 지도는 최근 쓰기의 경로다 — 공유 조상은 한 번만 실린다.
        # startup 공급의 밀린 일 절은 그 concept을 따로 싣는다 — 지도만 센다.
        header = text("hook.supply.waiting_work_header")
        mapped = output
        if header in output:
            before, after = output.split(header, 1)
            mapped = before + after.split("\n\n", 1)[1]
        assert mapped.count("shared ancestor context") == 4
        assert f"this session ({scope.text()}):" in output
        assert "other sessions of this store" in output
        assert f"session {THEIRS.session_key().text()} (source local):" in output
        assert "Path @/ = " in output
        assert "command outcome: failure; reading unconfirmed" in output
        assert all(f"leaf {index}" in output for index in range(8))
    finally:
        stage.close()
