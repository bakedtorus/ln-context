"""설정 값의 층 읽기 — 코드 기본 → 전역 → 지역, 뒤의 층이 키마다 앞을 덮는다.

여러 정책 파일이 함께 쓰고, 모든 모듈의 설정 구역이 이 규칙으로 읽힌다(구역 선언은
:mod:`lnsettings.settings_area`, 쓸 때마다 묻는 읽기는 :mod:`lnsettings.settings_reader`). 순수 모듈이다: 환경도 홈도 읽지 않는다. 부르는 쪽이 층의 이름과 파일 자리를 순서대로
넘기고(자리가 없으면 ``None`` — 그 층이 없다), 이 모듈은 파일 하나마다 같은 규칙으로
읽어 키마다 값과 그 값을 정한 층을 돌려준다. 어느 층이 어디에 사는지(프로필 홈·저장소
옆)는 이 모듈의 일이 아니다 — 정책마다의 값객체가 seam 하나로 부른다
(:class:`~lncontextservice.hooks.reminder_policy.ReminderPolicy`,
:class:`~lncontextservice.designer_asking_policy.DesignerAskingPolicy`) 또는 구역 선언이 정한다.

파일 하나의 규칙: 크기 상한 이하, JSON 객체, 아는 키만. 파일이 없으면 빈 층이다. 못
읽거나 꼴이 틀리면 그 층의 이름과 경로를 단 :class:`LayeredPolicyError` 로 크게 멈춘다 —
기본값으로 조용히 물러서지 않는다. 값의 검증(형·범위)은 값을 쓰는 쪽이 함수로 주고, 그 실패에 층과 경로를 다는 일은
:func:`merge_validated` 가 진다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

from lnportableio.text_file import read_text

# 층 이름 — 코드 기본은 늘 맨 앞의 암묵 층이다.
LAYER_CODE = "code"
LAYER_GLOBAL = "global"
LAYER_LOCAL = "local"

# 설정 파일 하나의 크기 상한(바이트).
MAX_POLICY_BYTES = 4096


class LayeredPolicyError(ValueError):
    """층 하나의 파일을 받을 수 없다 — 어느 층·어느 자리인지 함께 싣는다.

    *label* 은 그 층의 이름글이다. 없으면 파일 이름에서 짓는다(``reminder_policy.json`` → «reminder policy»). 호스트가
    건네는 값의 층(파일 하나의 한 항목)은 그 항목을 이름하는 글을 준다.
    """

    def __init__(self, layer: str, path: Path, reason: str, label: Optional[str] = None) -> None:
        named = path.stem.replace('_', ' ') if label is None else label
        super().__init__(f"{layer} {named} {path}: {reason}")
        self.layer = layer
        self.path = path
        self.reason = reason


@dataclass(frozen=True)
class LayeredValues:
    """층을 합친 값 — 키마다 값과 그 값을 정한 층의 이름."""

    values: Mapping[str, Any]
    sources: Mapping[str, str]


def read_layer(
    layer: str, path: Path, known: frozenset[str], max_bytes: int = MAX_POLICY_BYTES,
) -> Dict[str, Any]:
    """층 파일 하나 — 없으면 빈 층, 틀리면 :class:`LayeredPolicyError`. 크기 상한은 *max_bytes* 바이트다."""
    try:
        if not path.exists():
            return {}
        size = path.stat().st_size
        if size > max_bytes:
            raise LayeredPolicyError(
                layer, path, f"{size} bytes over the {max_bytes} byte limit"
            )
        values = json.loads(read_text(path))
    except LayeredPolicyError:
        raise
    except (OSError, UnicodeDecodeError, ValueError) as unreadable:
        raise LayeredPolicyError(
            layer, path, f"unreadable ({type(unreadable).__name__}: {unreadable})"
        ) from unreadable
    if not isinstance(values, dict):
        raise LayeredPolicyError(layer, path, "not a JSON object")
    unknown = sorted(set(values) - known)
    if unknown:
        raise LayeredPolicyError(layer, path, f"unknown fields {unknown}")
    return values


def merge_layers(
    defaults: Mapping[str, Any],
    layers: Sequence[Tuple[str, Optional[Path]]],
) -> LayeredValues:
    """*defaults*(코드 층) 위에 *layers* 를 순서대로 덮는다 — 아는 키는 *defaults* 의 키다.

    *layers* 의 한 칸은 (층 이름, 파일 자리 또는 ``None``)이다. ``None`` 은 그 층이 이
    자리에 없다는 뜻이고 파일을 찾지 않는다.
    """
    known = frozenset(defaults)
    values: Dict[str, Any] = dict(defaults)
    sources: Dict[str, str] = {key: LAYER_CODE for key in defaults}
    for layer, path in layers:
        if path is None:
            continue
        for key, value in read_layer(layer, path, known).items():
            values[key] = value
            sources[key] = layer
    return LayeredValues(values, sources)


def merge_validated(
    defaults: Mapping[str, Any],
    layers: Sequence[Tuple[str, Optional[Path]]],
    check: Callable[[Mapping[str, Any]], object],
) -> LayeredValues:
    """:func:`merge_layers` 의 답을 키마다 *check* 에 지난 것 — 틀린 값은 그 값을 정한 층과 경로를 단 오류다.

    *check* 는 값 하나짜리 사상을 받아 틀리면 :class:`ValueError` 를 낸다. 코드 기본값이 틀렸으면 그 오류 그대로다.
    """
    merged = merge_layers(defaults, layers)
    paths = dict(layers)
    for key, value in merged.values.items():
        layer = merged.sources[key]
        try:
            check({key: value})
        except ValueError as invalid:
            path = paths.get(layer)
            if path is None:
                raise
            raise LayeredPolicyError(layer, path, str(invalid)) from invalid
    return merged


__all__ = [
    "LAYER_CODE",
    "LAYER_GLOBAL",
    "LAYER_LOCAL",
    "LayeredPolicyError",
    "LayeredValues",
    "MAX_POLICY_BYTES",
    "merge_layers",
    "merge_validated",
    "read_layer",
]
