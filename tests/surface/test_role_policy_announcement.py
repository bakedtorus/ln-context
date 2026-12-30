"""declare_roles 가 안내하는 역할 정책 — 설명의 문단과 결과의 칸.

과녁:

1) 안내 값 넷(warn·refuse·unknown·unreadable)마다 설명에 그 값의 문단 하나만 선다.
2) 안내 값과 지금 값이 같으면 ``role_policy_changed`` 고지가 없다(결과의 ``role_policy`` 는 늘 선다).
3) warn 으로 안내한 뒤 refuse 로 바뀐 변경의 거절은 두 값을 싣는다.
4) refuse 로 안내한 뒤 warn 으로 바뀐 변경은 통과하고 고지가 두 값을 싣는다.
그 곁: 안내 값이 unknown·unreadable 이면 견주지 않는다 · 깨진 파일은 카탈로그 기동을 막지 않는다.

견주는 값은 그 서버가 ``tools/list`` 로 실제 내보낸 설명의 값이다 — 그래서 3)·4)는
목록을 받은 뒤에 부른다. 그 끝나는 조건 여섯 가운데 넷이 이 파일 끝에 선다(목록 전 호출 ·
표시된 목록 · 저장소를 만난 뒤 재목록 전후; 목록 뒤 바뀐 정책은 3)·4)가 잠근다). Hermes 의 것은
``tests/lnhermes/test_session_doors.py`` 다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from surface_stage import SurfaceStage

from lncontext.interface_text import (
    NOTICE_ROLE_POLICY_CHANGED,
    REASON_ROLE_CHANGE_NEEDS_CLEAR,
    REFUSAL_NOT_RECOVERABLE,
    ROLE_POLICY_ANNOUNCED_TOKENS,
    text,
)
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer.project_wiring import install_project
from lncontextservice.surface.mcp_server import (
    DESCRIPTIONS_NOT_SHOWN_META_KEY,
    McpServer,
    build_server,
)
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, discover_store
from lncontextservice.surface.store_opening import PendingStore
from lncontextservice.surface.tool_catalog import default_catalog
from surface_stage import stage_settings

TOOL = "declare_roles"


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


@pytest.fixture()
def stage(project: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(project / ".ln_context" / "store.sqlite3"), declared_roles=())
    try:
        yield built
    finally:
        built.close()


def _policy(project: Path, content: str) -> None:
    (project / ".ln_context" / "role_policy.json").write_text(content, encoding="utf-8")


def _paragraph(value: str) -> str:
    return text(f"tool.declare_roles.role_change.{value}")


def _description_of(specs: Any) -> str:
    return next(spec.description for spec in specs if spec.name == TOOL)


def _listed_description(server: McpServer) -> str:
    answered = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert answered is not None
    return next(one["description"] for one in answered["result"]["tools"] if one["name"] == TOOL)


def _call(server: McpServer, tags: List[str]) -> Dict[str, Any]:
    answered = server.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": TOOL, "arguments": {"role_names": tags}},
    })
    assert answered is not None
    return json.loads(answered["result"]["content"][0]["text"])


def _without_lists(answer: Dict[str, Any]) -> Dict[str, Any]:
    return {
        key: value for key, value in answer["result"].items()
        if key not in ("stage_guides", "designer_asking_policy") and not key.endswith("_stage_names")
    }


def _kinds(answer: Dict[str, Any]) -> List[str]:
    return [one["kind_tag"] for one in answer.get("notices", ())]


def _only_paragraph(description: str, value: str) -> None:
    assert _paragraph(value) in description
    for other in ROLE_POLICY_ANNOUNCED_TOKENS:
        if other != value:
            assert _paragraph(other) not in description, other


# ------------------------------------------------------------ 1) 문단 넷


def test_each_announced_value_fills_only_its_own_paragraph(
    project: Path, stage: SurfaceStage, caplog: pytest.LogCaptureFixture,
) -> None:
    _only_paragraph(_listed_description(build_server(stage.assembly)), "warn")
    _policy(project, json.dumps({"boundary": "refuse"}))
    _only_paragraph(_listed_description(build_server(stage.assembly)), "refuse")
    _only_paragraph(_description_of(default_catalog()), "unknown")
    _policy(project, "{broken")
    with caplog.at_level(logging.ERROR, logger="lncontextservice.surface.role_gate"):
        # 깨진 파일은 기동을 막지 않는다 — 설명은 서고 unreadable 을 말하며 error 로그가 남는다.
        server = build_server(stage.assembly)
    _only_paragraph(_listed_description(server), "unreadable")
    assert any("could not be read" in record.getMessage() for record in caplog.records)
    # 그 문의 호출은 지금처럼 사고(internal_fault)다.
    called = _call(server, ["designer"])
    assert called["ok"] is False and "fault" in called, called


def test_the_paragraphs_cover_both_policy_file_values() -> None:
    from lncontext.body.role_boundary import BOUNDARY_TOKENS

    assert set(BOUNDARY_TOKENS) <= set(ROLE_POLICY_ANNOUNCED_TOKENS)
    for value in ROLE_POLICY_ANNOUNCED_TOKENS:
        assert _paragraph(value)


# ------------------------------------------------------------ 2) 같은 값


def test_the_same_policy_carries_role_policy_and_no_change_notice(
    project: Path, stage: SurfaceStage,
) -> None:
    server = build_server(stage.assembly)
    first = _call(server, ["designer"])
    assert first["result"]["role_policy"] == "warn"
    changed = _call(server, ["implementer"])
    assert changed["result"]["role_policy"] == "warn"
    assert changed["result"]["changed_flag"] is True and not _kinds(changed)
    assert NOTICE_ROLE_POLICY_CHANGED not in _kinds(changed)

    _policy(project, json.dumps({"boundary": "refuse"}))
    refusing = build_server(stage.assembly)
    same = _call(refusing, ["implementer"])
    assert same["result"]["role_policy"] == "refuse"
    assert NOTICE_ROLE_POLICY_CHANGED not in _kinds(same)
    refused = _call(refusing, ["reviewer"])
    fault = refused["rejection"]["faults"][0]
    assert fault["reason_tag"] == REASON_ROLE_CHANGE_NEEDS_CLEAR
    assert "announced_role_policy" not in fault and "role_policy" not in fault


# ------------------------------------------------------------ 3) warn → refuse


def test_a_refusal_after_warn_was_announced_carries_both_values(
    project: Path, stage: SurfaceStage,
) -> None:
    server = build_server(stage.assembly)
    _only_paragraph(_listed_description(server), "warn")
    assert _call(server, ["designer"])["result"]["changed_flag"] is True
    _policy(project, json.dumps({"boundary": "refuse"}))
    refused = _call(server, ["implementer"])
    assert refused["ok"] is False
    fault = dict(refused["rejection"]["faults"][0])
    fault.pop("manual_text")
    assert fault == {
        "code": REFUSAL_NOT_RECOVERABLE,
        "reason_tag": REASON_ROLE_CHANGE_NEEDS_CLEAR,
        "remedy_command": "/clear",
        "previous_role_names": ["designer"],
        "announced_role_policy": "warn",
        "role_policy": "refuse",
    }


# ------------------------------------------------------------ 4) refuse → warn


def test_a_pass_after_refuse_was_announced_carries_the_change_notice(
    project: Path, stage: SurfaceStage,
) -> None:
    _policy(project, json.dumps({"boundary": "refuse"}))
    server = build_server(stage.assembly)
    _only_paragraph(_listed_description(server), "refuse")
    assert _call(server, ["designer"])["result"]["changed_flag"] is True
    _policy(project, json.dumps({"boundary": "warn"}))
    passed = _call(server, ["implementer"])
    assert _without_lists(passed) == {
        "role_names": ["implementer"], "changed_flag": True, "role_policy": "warn",
    }
    notice = next(one for one in passed["notices"] if one["kind_tag"] == NOTICE_ROLE_POLICY_CHANGED)
    assert notice["announced_role_policy"] == "refuse"
    assert notice["role_policy"] == "warn"


# ------------------------------------------------------------ 곁: 견주지 않는 안내 값


def test_unreadable_announcement_is_not_compared_once_the_file_is_repaired(
    project: Path, stage: SurfaceStage,
) -> None:
    _policy(project, "{broken")
    server = build_server(stage.assembly)
    _policy(project, json.dumps({"boundary": "warn"}))
    answer = _call(server, ["designer"])
    assert answer["result"]["role_policy"] == "warn"
    assert NOTICE_ROLE_POLICY_CHANGED not in _kinds(answer)


# ------------------------------------------------------------ 전달된 설명만 견준다


def _refusal_values(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    fault = dict(answer["rejection"]["faults"][0])
    fault.pop("manual_text")
    return fault


_PLAIN_REFUSAL = {
    "code": REFUSAL_NOT_RECOVERABLE,
    "reason_tag": REASON_ROLE_CHANGE_NEEDS_CLEAR,
    "remedy_command": "/clear",
    # 이 세션에 적힌 역할 — 견줄 안내 값과는 따로 늘 실린다.
    "previous_role_names": ["designer"],
}


def test_a_call_before_the_list_was_answered_is_not_compared(
    project: Path, stage: SurfaceStage,
) -> None:
    """목록을 낸 적 없는 문 한 벌 — 설명이 전달되지 않았으니 견줄 안내 값이 없다."""
    refused_server = build_server(stage.assembly)
    first = _call(refused_server, ["designer"])
    assert _without_lists(first) == {
        "role_names": ["designer"], "changed_flag": True, "role_policy": "warn",
    }
    _policy(project, json.dumps({"boundary": "refuse"}))
    assert _refusal_values(_call(refused_server, ["implementer"])) == _PLAIN_REFUSAL

    # refuse 로 지은 문 한 벌이 warn 으로 바뀐 뒤 통과할 때도 바뀜 고지가 없다.
    passing_server = build_server(stage.assembly)
    _policy(project, json.dumps({"boundary": "warn"}))
    passed = _call(passing_server, ["implementer"])
    assert passed["result"]["role_policy"] == "warn"
    assert NOTICE_ROLE_POLICY_CHANGED not in _kinds(passed)


def test_a_list_request_marked_as_not_shown_is_not_compared(
    project: Path, stage: SurfaceStage,
) -> None:
    """설명을 모델에게 보이지 않는 호출자의 목록 요청 — 같은 목록을 답하되 견주지 않는다."""
    server = build_server(stage.assembly)

    def listed(meta: Dict[str, Any]) -> List[str]:
        answered = server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta},
        })
        assert answered is not None
        return [one["name"] for one in answered["result"]["tools"]]

    marked = listed({DESCRIPTIONS_NOT_SHOWN_META_KEY: True})
    assert TOOL in marked
    assert _call(server, ["designer"])["result"]["changed_flag"] is True
    _policy(project, json.dumps({"boundary": "refuse"}))
    assert _refusal_values(_call(server, ["implementer"])) == _PLAIN_REFUSAL

    # JSON true 만 표시다 — 다른 값의 요청은 설명을 전달한 목록이다.
    assert listed({DESCRIPTIONS_NOT_SHOWN_META_KEY: "yes"}) == marked
    assert _refusal_values(_call(server, ["reviewer"])) == {
        **_PLAIN_REFUSAL, "announced_role_policy": "warn", "role_policy": "refuse",
    }


def test_a_store_met_during_a_call_is_compared_only_after_the_list_is_asked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """저장소 없이 뜬 서버 — 저장소를 만나 문 한 벌이 갈리면 host 가 목록을 다시 받을 때까지 견주지 않는다."""
    root = tmp_path / "absent"
    root.mkdir()
    monkeypatch.chdir(root)
    pending = PendingStore(
        stage_settings(), lambda: "http://127.0.0.1:1", discover_store(root).statement()
    )
    server = McpServer(default_catalog(), pending=pending)
    try:
        _only_paragraph(_listed_description(server), "unknown")
        install_project(root, InstallerLocations.from_runtime(), make_store=True)
        met = _call(server, ["designer"])
        assert met["result"]["role_policy"] == "warn", met
        (root / STORE_DIRECTORY_NAME / "role_policy.json").write_text(
            json.dumps({"boundary": "refuse"}), encoding="utf-8",
        )
        # host 가 본 설명은 아직 unknown 이다 — 새 문 한 벌의 목록을 받지 않았다.
        assert _refusal_values(_call(server, ["implementer"])) == _PLAIN_REFUSAL
        # 목록을 다시 받으면 그 설명(저장소를 만난 때의 warn)이 전달된 것이다.
        _only_paragraph(_listed_description(server), "warn")
        assert _refusal_values(_call(server, ["reviewer"])) == {
            **_PLAIN_REFUSAL, "announced_role_policy": "warn", "role_policy": "refuse",
        }
    finally:
        pending.stop()
