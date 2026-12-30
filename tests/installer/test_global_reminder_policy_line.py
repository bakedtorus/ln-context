"""전역 설치기의 프로필 홈 절이 전역 상기 정책의 자리와 값을 말한다.

과녁: 1) 파일이 없으면 자리와 «none» 2) 있으면 자리와 값 3) 틀렸으면 WARNING 줄로 사유
4) 설치기는 그 파일을 만들지 않는다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lncontextservice.installer.global_steps import _profile_layer
from lncontextservice.surface.server_environment import ENV_PROFILE_HOME


@pytest.fixture()
def profile_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "profile-home"
    root.mkdir()
    monkeypatch.setenv(ENV_PROFILE_HOME, str(root))
    return root


def _section(tmp_path: Path) -> str:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    lines, problems = _profile_layer(home)
    assert not any(problem.fails_the_run for problem in problems)
    return "\n".join([*lines, *(line for problem in problems for line in problem.lines())])


def test_an_absent_global_policy_is_named_with_none(tmp_path: Path, profile_root: Path) -> None:
    text = _section(tmp_path)
    path = profile_root / "reminder_policy.json"
    assert f"global reminder policy — {path}: none" in text
    assert not path.exists()  # 설치기는 만들지 않는다


def test_a_present_global_policy_shows_its_values(tmp_path: Path, profile_root: Path) -> None:
    path = profile_root / "reminder_policy.json"
    path.write_text(json.dumps({"tool_calls_min": 10}), encoding="utf-8")
    text = _section(tmp_path)
    assert f'global reminder policy — {path}: {{"tool_calls_min": 10}}' in text


@pytest.mark.parametrize("raw", ['{"typo": 1}', '{"tool_calls_min": 0}', "{broken"])
def test_a_broken_global_policy_is_a_warning(
    tmp_path: Path, profile_root: Path, raw: str
) -> None:
    (profile_root / "reminder_policy.json").write_text(raw, encoding="utf-8")
    text = _section(tmp_path)
    assert "WARNING: global reminder policy" in text and "is not usable" in text


# ------------------------------------------------------------ 설계자가 사람에게 올리는 법


def test_the_designer_asking_policy_has_a_line_of_its_own_after_it(tmp_path: Path, profile_root: Path) -> None:
    path = profile_root / "designer_asking_policy.json"
    text = _section(tmp_path)
    assert f"global designer asking policy — {path}: none" in text
    assert not path.exists()  # 설치기는 만들지 않는다
    assert text.index("global reminder policy") < text.index("global designer asking policy")

    path.write_text(json.dumps({"ask_when": "each_as_met"}), encoding="utf-8")
    assert f'global designer asking policy — {path}: {{"ask_when": "each_as_met"}}' in _section(tmp_path)


@pytest.mark.parametrize("raw", ['{"typo": 1}', '{"ask_when": "never"}', "{broken"])
def test_a_broken_designer_asking_policy_is_a_warning_and_leaves_the_other_line(
    tmp_path: Path, profile_root: Path, raw: str,
) -> None:
    path = profile_root / "designer_asking_policy.json"
    path.write_text(raw, encoding="utf-8")
    text = _section(tmp_path)
    assert f"WARNING: global designer asking policy — {path} is not usable" in text
    assert "the declaration of a designer's role fails with the same reason until then" in text
    assert f"global reminder policy — {profile_root / 'reminder_policy.json'}: none" in text
