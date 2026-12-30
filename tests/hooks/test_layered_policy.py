"""상기 정책의 세 층 — 코드 기본 → 전역(프로필 홈) → 지역(저장소 옆).

과녁: 1) 키마다 뒤의 층이 앞을 덮고 각 값의 층이 함께 온다(넷 다 없음·전역만·지역만·
둘 다) 2) 틀린 파일·모르는 키·틀린 값은 그 층과 경로를 단 오류로 멈춘다 — 기본값으로
물러서지 않는다 3) 직접 훅은 경계가 고른 프로필 홈의 전역 층을 읽고, Hermes 자리는 읽지
않는다 4) 세션 시작의 일지 한 줄이 실효 값과 층을 싣는다.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Iterator

import pytest
from hook_stage import HookStage

from lncontextservice.access.profile_home import ProfileHome
from lncontextservice.hooks import session_start
from lncontextservice.hooks.hook_site import HookSite, site_from_payload_cwd
from lnsettings.layered_policy import (
    LAYER_CODE,
    LAYER_GLOBAL,
    LAYER_LOCAL,
    LayeredPolicyError,
    merge_layers,
)
from lncontextservice.hooks.reminder_policy import ReminderPolicy, global_policy_path
from lncontextservice.surface.server_environment import ENV_PROFILE_HOME

DEFAULTS = {"conversation_turns": 5, "preparation": "off", "tool_calls_min": 5}


def _write(path: Path, values: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(values if isinstance(values, str) else json.dumps(values), encoding="utf-8")
    return path


# ------------------------------------------------------------------ 순수 층 읽기


@pytest.mark.parametrize(
    ("global_values", "local_values", "expected", "sources"),
    [
        (None, None, DEFAULTS, {key: LAYER_CODE for key in DEFAULTS}),
        (
            {"tool_calls_min": 10}, None,
            {**DEFAULTS, "tool_calls_min": 10},
            {"conversation_turns": LAYER_CODE, "preparation": LAYER_CODE,
             "tool_calls_min": LAYER_GLOBAL},
        ),
        (
            None, {"preparation": "lookup"},
            {**DEFAULTS, "preparation": "lookup"},
            {"conversation_turns": LAYER_CODE, "preparation": LAYER_LOCAL,
             "tool_calls_min": LAYER_CODE},
        ),
        (
            {"tool_calls_min": 10, "conversation_turns": 0},
            {"tool_calls_min": 3, "preparation": "record"},
            {"conversation_turns": 0, "preparation": "record", "tool_calls_min": 3},
            {"conversation_turns": LAYER_GLOBAL, "preparation": LAYER_LOCAL,
             "tool_calls_min": LAYER_LOCAL},
        ),
    ],
)
def test_each_key_is_overridden_by_the_later_layer(
    tmp_path: Path, global_values, local_values, expected, sources
) -> None:
    global_path = tmp_path / "profile" / "reminder_policy.json"
    local_path = tmp_path / "store" / "reminder_policy.json"
    if global_values is not None:
        _write(global_path, global_values)
    if local_values is not None:
        _write(local_path, local_values)
    merged = merge_layers(DEFAULTS, ((LAYER_GLOBAL, global_path), (LAYER_LOCAL, local_path)))
    assert dict(merged.values) == expected and dict(merged.sources) == sources
    # 같은 물음을 정책 seam 으로 — 저장소 옆이 지역 층이다.
    policy = ReminderPolicy.beside(str(tmp_path / "store" / "store.sqlite3"), global_path)
    assert {key: getattr(policy, key) for key in DEFAULTS} == expected
    assert dict(policy.sources) == sources
    assert policy.effective()["tool_calls_min"] == {
        "value": expected["tool_calls_min"], "source": sources["tool_calls_min"],
    }


def test_a_missing_layer_path_reads_no_file(tmp_path: Path) -> None:
    merged = merge_layers(DEFAULTS, ((LAYER_GLOBAL, None),))
    assert dict(merged.sources) == {key: LAYER_CODE for key in DEFAULTS}


@pytest.mark.parametrize(
    "raw",
    ['{"tool_calls_min": 10', '[1, 2]', '{"typo": 4}', "x" * 5000],
)
def test_a_broken_global_file_is_refused_naming_the_layer(tmp_path: Path, raw: str) -> None:
    global_path = _write(tmp_path / "profile" / "reminder_policy.json", raw)
    with pytest.raises(LayeredPolicyError) as refused:
        ReminderPolicy.beside(str(tmp_path / "store" / "store.sqlite3"), global_path)
    assert refused.value.layer == LAYER_GLOBAL and refused.value.path == global_path
    assert "global" in str(refused.value) and str(global_path) in str(refused.value)


def test_an_unknown_key_is_refused_by_name(tmp_path: Path) -> None:
    global_path = _write(tmp_path / "profile" / "reminder_policy.json", {"tool_call_min": 10})
    with pytest.raises(LayeredPolicyError, match="tool_call_min"):
        ReminderPolicy.beside(str(tmp_path / "store.sqlite3"), global_path)


@pytest.mark.parametrize(
    ("layer", "values"),
    [(LAYER_GLOBAL, {"tool_calls_min": 0}), (LAYER_LOCAL, {"preparation": "required"})],
)
def test_an_invalid_value_names_the_layer_that_set_it(
    tmp_path: Path, layer: str, values: dict[str, Any]
) -> None:
    global_path = tmp_path / "profile" / "reminder_policy.json"
    local_path = tmp_path / "reminder_policy.json"
    _write(global_path if layer == LAYER_GLOBAL else local_path, values)
    with pytest.raises(LayeredPolicyError) as refused:
        ReminderPolicy.beside(str(tmp_path / "store.sqlite3"), global_path)
    assert refused.value.layer == layer


def test_a_broken_global_file_does_not_hide_behind_a_valid_local_one(tmp_path: Path) -> None:
    """지역 층이 같은 키를 덮어도 전역 파일의 결함은 크게 멈춘다 — 조용한 폴백 없음."""
    global_path = _write(tmp_path / "profile" / "reminder_policy.json", "{broken")
    _write(tmp_path / "reminder_policy.json", {"tool_calls_min": 3})
    with pytest.raises(LayeredPolicyError):
        ReminderPolicy.beside(str(tmp_path / "store.sqlite3"), global_path)


# ------------------------------------------------------------------ 자리별 배선


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


@pytest.fixture()
def profile_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ProfileHome:
    """경계가 고르는 프로필 홈 — 명시 변수로 임시 자리를 가리킨다."""
    home = ProfileHome(tmp_path / "profile-home")
    home.root().mkdir()
    monkeypatch.setenv(ENV_PROFILE_HOME, str(home.root()))
    return home


def test_the_direct_hook_site_reads_the_selected_profile_home(
    stage: HookStage, profile_home: ProfileHome
) -> None:
    _write(global_policy_path(profile_home), {"tool_calls_min": 10})
    _write(stage.store_dir / "reminder_policy.json", {"preparation": "lookup"})
    site = site_from_payload_cwd(str(stage.root), "s", namespace="claude")
    assert isinstance(site, HookSite)
    policy = site.reminder_policy()
    assert (policy.tool_calls_min, policy.preparation) == (10, "lookup")
    assert policy.sources["tool_calls_min"] == LAYER_GLOBAL
    assert policy.sources["preparation"] == LAYER_LOCAL


def test_an_injected_home_wins_over_the_boundary(
    stage: HookStage, profile_home: ProfileHome, tmp_path: Path
) -> None:
    injected = ProfileHome(tmp_path / "injected")
    _write(global_policy_path(injected), {"tool_calls_min": 7})
    _write(global_policy_path(profile_home), {"tool_calls_min": 10})
    site = site_from_payload_cwd(str(stage.root), "s", home=injected, namespace="claude")
    assert site is not None and site.reminder_policy().tool_calls_min == 7


def test_the_hermes_site_never_reads_the_global_file(
    stage: HookStage, profile_home: ProfileHome
) -> None:
    # 깨진 전역 파일 — 읽으면 멈춘다. Hermes 자리는 그 파일을 열지 않아야 한다.
    _write(global_policy_path(profile_home), "{broken")
    site = site_from_payload_cwd(
        str(stage.root), "s", namespace="hermes", global_reminder_policy=False,
    )
    assert site is not None and site.reminder_policy().sources["tool_calls_min"] == LAYER_CODE
    hermes_site = HookSite(str(stage.store_dir / "store.sqlite3"))
    assert hermes_site.reminder_policy().tool_calls_min == 5
    claude_site = site_from_payload_cwd(str(stage.root), "s", namespace="claude")
    assert claude_site is not None
    with pytest.raises(LayeredPolicyError):
        claude_site.reminder_policy()


def test_the_hermes_reminder_ignores_the_global_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile_home: ProfileHome
) -> None:
    from types import SimpleNamespace

    from lnhermes.documentation_reminder import HermesReminder
    from lnhermes.session_registry import SessionRegistry
    from lnhermes.session_store import SessionStore
    from lnhermes.window_context_engine import WindowContextEngine

    _write(global_policy_path(profile_home), {"tool_calls_min": 1})
    store = SessionStore(
        database_path=str(tmp_path / "store.sqlite3"),
        cache_path=str(tmp_path / "cache.sqlite3"), absence="",
    )
    registry: SessionRegistry[Any] = SessionRegistry()
    registry.remember("s", SimpleNamespace(store_for_call=lambda: store))
    monkeypatch.setattr(WindowContextEngine, "registry", lambda: registry)
    reminder = HermesReminder()
    reminder.start(session_id="s")
    facts = dict(session_id="s", task_id="t", turn_id="u", tool_call_id="c",
                 tool_name="read_file")
    reminder.pre(**facts)
    reminder.post(**facts, result={"content": "x"}, status="ok")
    # 전역의 문턱 1 을 읽었다면 이 Stop 이 재촉한다 — 코드 기본 5 라 조용하다.
    stop = reminder.stop(session_id="s", task_id="t", turn_id="u",
                         contract_version="hermes.turn_stop.v1", actor_kind="main",
                         can_continue=True, plugin_stop_active=False)
    assert stop is None


def _session_start(stage: HookStage) -> None:
    with redirect_stdout(io.StringIO()):
        session_start.run_hook(
            session_start.HOOK_NAME, session_start.handle,
            stage.payload(hook_event_name="SessionStart", source="startup", session_id="s"),
            namespace="claude",
        )


def _start_notes(stage: HookStage) -> list[dict[str, Any]]:
    found = []
    for line in stage.journal_text().splitlines():
        try:
            note = json.loads(json.loads(line).get("note", ""))
        except ValueError:
            continue
        if isinstance(note, dict) and note.get("event") == "SessionStart":
            found.append(note)
    return found


def test_the_session_start_line_carries_values_and_layers(
    stage: HookStage, profile_home: ProfileHome
) -> None:
    _write(global_policy_path(profile_home), {"tool_calls_min": 10, "conversation_turns": 2})
    _write(stage.store_dir / "reminder_policy.json", {"conversation_turns": 3})
    _session_start(stage)
    (note,) = _start_notes(stage)
    assert note["decision"] == "reset"
    assert note["policy"] == {
        "tool_calls_min": {"value": 10, "source": "global"},
        "conversation_turns": {"value": 3, "source": "local"},
        "preparation": {"value": "off", "source": "code"},
    }


def test_a_broken_global_file_is_named_at_session_start(
    stage: HookStage, profile_home: ProfileHome
) -> None:
    _write(global_policy_path(profile_home), {"typo": 1})
    _session_start(stage)
    (note,) = _start_notes(stage)
    assert note["decision"] == "reset"  # 시작은 막지 않는다
    assert "global" in note["policy_error"] and "typo" in note["policy_error"]
