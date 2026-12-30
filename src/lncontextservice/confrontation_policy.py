"""초안 대면의 유사도 칸 정책 — 코드 기본 → 전역 → 지역 세 층에서 키마다 읽는다.

칸은 둘이다. ``similarity_floor`` 는 유사도 칸에 오를 코사인의 문턱(기본 0.7, −1~1의 수)이고, ``similarity_cap`` 은
유사도 검색 하나가 싣는 상한(기본 10, 1~50의 정수)이다. 위 칸과 옆 칸은 tree에서 읽으므로 이
정책 밖이다. 문턱 아래를 채우는 최소는 없다 — 문턱 위가 상한보다 적으면 있는 만큼만 싣는다.

★**사람의 자리다**: 지역 층은 저장소 옆 ``confrontation_policy.json``, 전역 층은 프로필 홈의 같은 이름 파일이고 MCP 문으로는
바꿀 수 없다. 대면을 부를 때마다 읽으므로 재기동 없이 바뀐 값이 다음 대면에 나간다. 파일이 없으면 그 층이 비고, 있는데
꼴이나 값이 틀리면 기본값으로 접지 않고 층과 경로를 말하며 멈춘다
(:class:`~lnsettings.layered_policy.LayeredPolicyError`).

모듈 경계: 설정 장치(:mod:`lnsettings` — 구역 선언과 쓸 때마다 묻는 리더)와 폭 값객체만 부르는 잎이다. 저장소 자리와 전역 파일 자리를
명시 인자로 받고 환경도 홈도 읽지 않는다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional, Tuple

from lnsettings.layered_policy import LAYER_CODE
from lnsettings.settings_area import FileLayer, SettingsArea, check_by_value_object
from lnsettings.settings_reader import shared_reader
from lnsealedrecord.result_breadth import ResultBreadth

if TYPE_CHECKING:
    from lncontextservice.access.profile_home import ProfileHome

POLICY_FILE_NAME = "confrontation_policy.json"
# 이 정책의 설정 구역 이름.
POLICY_AREA_NAME = "confrontation_policy"
POLICY_KEYS: Tuple[str, ...] = ("similarity_floor", "similarity_cap")
SIMILARITY_FLOOR_DEFAULT = 0.7
SIMILARITY_CAP_DEFAULT = 10
SIMILARITY_CAP_MAX = 50
# 깨진 정책 파일의 거절 경우와 사유 — 카탈로그의 경우 표에 같은 이름이 선다.
POLICY_UNREADABLE = "policy_unreadable"


def _code_sources() -> Mapping[str, str]:
    return {key: LAYER_CODE for key in POLICY_KEYS}


@dataclass(frozen=True)
class ConfrontationPolicy:
    similarity_floor: float = SIMILARITY_FLOOR_DEFAULT
    similarity_cap: int = SIMILARITY_CAP_DEFAULT
    # 키마다 그 값을 정한 층(``code``·``global``·``local``) — 비교·해시에 들지 않는다.
    sources: Mapping[str, str] = field(default_factory=_code_sources, compare=False, repr=False)

    def __post_init__(self) -> None:
        floor = self.similarity_floor
        if isinstance(floor, bool) or not isinstance(floor, (int, float)) or not math.isfinite(floor) \
                or not -1.0 <= floor <= 1.0:
            raise ValueError(f"similarity_floor must be a number from -1 to 1, got {floor!r}")
        cap = self.similarity_cap
        if isinstance(cap, bool) or not isinstance(cap, int) or not 1 <= cap <= SIMILARITY_CAP_MAX:
            raise ValueError(f"similarity_cap must be an integer from 1 to {SIMILARITY_CAP_MAX}, got {cap!r}")

    @classmethod
    def beside(cls, database: Optional[str], global_policy: Optional[Path] = None) -> "ConfrontationPolicy":
        """저장소 *database* 옆 지역 층과 *global_policy* 전역 층으로 읽은 정책 — 부를 때마다 읽는다.

        *database* 가 파일이 아니면(없거나 ``:`` 로 시작) 지역 층이 없고, *global_policy* 가 ``None`` 이면 전역 층이 없다.
        """
        in_file = bool(database) and not str(database).startswith(":")
        local = Path(str(database)).resolve().parent / POLICY_FILE_NAME if in_file else None
        defaults: Dict[str, Any] = {one.name: one.default for one in fields(cls) if one.name in POLICY_KEYS}
        area = SettingsArea(
            POLICY_AREA_NAME, defaults, check_by_value_object(lambda values: cls(**{**defaults, **values})),
            None if global_policy is None else FileLayer(global_policy), None if local is None else FileLayer(local),
        )
        merged = shared_reader(area).values()
        return cls(**merged.values, sources=dict(merged.sources))

    def breadth(self) -> ResultBreadth:
        """대면의 폭 — 문턱 ∧ 상한, 최소 없음."""
        return ResultBreadth(floor=float(self.similarity_floor), least=0, cap=self.similarity_cap)


def global_policy_path(home: "ProfileHome") -> Path:
    """프로필 홈 *home* 의 전역 파일 자리 — 있든 없든 그 경로."""
    return home.root() / POLICY_FILE_NAME


__all__ = [
    "ConfrontationPolicy",
    "POLICY_FILE_NAME",
    "POLICY_KEYS",
    "POLICY_UNREADABLE",
    "SIMILARITY_CAP_DEFAULT",
    "SIMILARITY_CAP_MAX",
    "SIMILARITY_FLOOR_DEFAULT",
    "global_policy_path",
]
