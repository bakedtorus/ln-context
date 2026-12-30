"""상기 정책 — 코드 기본 → 전역 → 지역 세 층에서 키마다 읽는다.

지역 층은 저장소 옆 ``reminder_policy.json`` 이고, 전역 층은 프로필 홈의 같은 이름 파일
이다. 전역 층의 자리는 부르는 쪽이 이미 고른 프로필 홈에서 넘긴다 — 이 모듈은 환경도
홈도 읽지 않는다. 프로필 홈을 쓰지 않는 자리(Hermes)는 전역 자리를 넘기지 않는다.
층 읽기 자체는 :mod:`lnsettings` 의 일이고(구역 선언과 쓸 때마다 묻는 리더) 여기의
:meth:`ReminderPolicy.beside` 가 그것을 부르는 seam 하나다.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional

from lnsettings.layered_policy import LAYER_CODE
from lnsettings.settings_area import FileLayer, SettingsArea, check_by_value_object
from lnsettings.settings_reader import shared_reader

if TYPE_CHECKING:
    from lncontextservice.access.profile_home import ProfileHome

# 지역(저장소 옆)·전역(프로필 홈) 두 층이 같은 이름의 파일을 쓴다.
POLICY_FILE_NAME = "reminder_policy.json"
# 정책 값의 키 — 층 파일이 받는 키의 전부다.
POLICY_KEYS = ("conversation_turns", "preparation", "tool_calls_min")
# 이 정책의 설정 구역 이름.
POLICY_AREA_NAME = "reminder_policy"
# 정책이 이름할 수 있는 가장 큰 수(tool_calls_min, conversation_turns) — 상기 칸의 계수도 여기까지 자란다.
POLICY_COUNT_MAX = 1000


def _code_sources() -> Mapping[str, str]:
    return {key: LAYER_CODE for key in POLICY_KEYS}


@dataclass(frozen=True)
class ReminderPolicy:
    conversation_turns: int = 5
    preparation: str = "off"
    tool_calls_min: int = 5
    # 키마다 그 값을 정한 층(``code``·``global``·``local``) — 비교·해시에 들지 않는다.
    sources: Mapping[str, str] = field(
        default_factory=_code_sources, compare=False, repr=False
    )

    def __post_init__(self) -> None:
        if type(self.tool_calls_min) is not int or not 1 <= self.tool_calls_min <= POLICY_COUNT_MAX:
            raise ValueError(f"tool_calls_min must be an integer from 1 to {POLICY_COUNT_MAX}")
        if (
            type(self.conversation_turns) is not int
            or not 0 <= self.conversation_turns <= POLICY_COUNT_MAX
        ):
            raise ValueError(f"conversation_turns must be an integer from 0 to {POLICY_COUNT_MAX}")
        if not isinstance(self.preparation, str) or self.preparation not in {
            "off",
            "lookup",
            "record",
        }:
            raise ValueError("preparation must be off, lookup, or record")

    @classmethod
    def beside(
        cls, database: str, global_policy: Optional[Path] = None
    ) -> ReminderPolicy:
        """저장소 *database* 옆 지역 층과 *global_policy* 전역 층으로 읽은 정책.

        *global_policy* 가 ``None`` 이면 전역 층이 없다(코드 기본 + 지역). 층 파일이
        틀리면 :class:`~lnsettings.layered_policy.LayeredPolicyError` 로, 값이
        틀리면 그 값을 정한 층과 경로를 단 같은 오류로 멈춘다 — 기본값으로 물러서지
        않는다.
        """
        local = Path(database).resolve().parent / POLICY_FILE_NAME
        defaults: Dict[str, Any] = {
            one.name: one.default for one in fields(cls) if one.name in POLICY_KEYS
        }
        area = SettingsArea(
            POLICY_AREA_NAME, defaults, check_by_value_object(lambda values: cls(**values)),
            None if global_policy is None else FileLayer(global_policy), FileLayer(local),
        )
        merged = shared_reader(area).values()
        return cls(**merged.values, sources=dict(merged.sources))

    def effective(self) -> Dict[str, Dict[str, Any]]:
        """키마다 실효 값과 그 층 — 세션 시작 일지 한 줄의 몸."""
        return {
            key: {"value": getattr(self, key), "source": self.sources.get(key, LAYER_CODE)}
            for key in POLICY_KEYS
        }


def global_policy_path(home: "ProfileHome") -> Path:
    """프로필 홈 *home* 의 전역 정책 파일 자리 — 있든 없든 그 경로."""
    return home.root() / POLICY_FILE_NAME


__all__ = [
    "POLICY_COUNT_MAX",
    "POLICY_FILE_NAME",
    "POLICY_KEYS",
    "ReminderPolicy",
    "global_policy_path",
]
