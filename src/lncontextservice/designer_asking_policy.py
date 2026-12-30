"""설계자가 사람에게 올리는 법의 정책 — 코드 기본 → 전역 → 지역 세 층에서 키마다 읽는다.

칸은 둘이다. ``ask_when`` 은 언제 올리나(``together_at_end`` 모아서 끝에, ``each_as_met`` 만나면 멈춘다)이고,
``approval_when`` 은 무엇을 인가로 보나(``explicit_only`` 사람이 고른 것만, ``unless_denied`` 부정이 없으면 통과)다.
올린 것을 바로 기록하는 일은 칸이 아니다 — 언제나 한다.

★**사람의 자리다**: 지역 층은 저장소 옆 ``designer_asking_policy.json``, 전역 층은 프로필 홈의 같은 이름 파일이고 MCP 문으로는
바꿀 수 없다. 파일이 없으면 그 층이 비고, 있는데 꼴이나 값이 틀리면 기본값으로 접지 않고 층과 경로를 말하며 멈춘다.

모듈 경계: 설정 장치(:mod:`lnsettings` — 구역 선언과 쓸 때마다 묻는 리더)만 부르는 잎이다. 저장소 자리와 전역 파일 자리를 명시 인자로
받고 환경도 홈도 읽지 않는다. 프로필 홈을 쓰지 않는 자리(Hermes)는 전역 자리를 넘기지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional, Tuple

from lnsettings.layered_policy import LAYER_CODE
from lnsettings.settings_area import FileLayer, SettingsArea, check_by_value_object
from lnsettings.settings_reader import shared_reader

if TYPE_CHECKING:
    from lncontextservice.access.profile_home import ProfileHome

# 지역(저장소 옆)·전역(프로필 홈) 두 층이 같은 이름의 파일을 쓴다.
POLICY_FILE_NAME = "designer_asking_policy.json"
# 이 정책의 설정 구역 이름.
POLICY_AREA_NAME = "designer_asking_policy"
ASK_TOGETHER_AT_END = "together_at_end"
ASK_EACH_AS_MET = "each_as_met"
ASK_TOKENS: Tuple[str, ...] = (ASK_TOGETHER_AT_END, ASK_EACH_AS_MET)
APPROVAL_EXPLICIT_ONLY = "explicit_only"
APPROVAL_UNLESS_DENIED = "unless_denied"
APPROVAL_TOKENS: Tuple[str, ...] = (APPROVAL_EXPLICIT_ONLY, APPROVAL_UNLESS_DENIED)
# 정책 값의 키 — 층 파일이 받는 키의 전부다.
POLICY_KEYS: Tuple[str, ...] = ("ask_when", "approval_when")


def _code_sources() -> Mapping[str, str]:
    return {key: LAYER_CODE for key in POLICY_KEYS}


@dataclass(frozen=True)
class DesignerAskingPolicy:
    ask_when: str = ASK_TOGETHER_AT_END
    approval_when: str = APPROVAL_EXPLICIT_ONLY
    # 키마다 그 값을 정한 층(``code``·``global``·``local``) — 비교·해시에 들지 않는다.
    sources: Mapping[str, str] = field(default_factory=_code_sources, compare=False, repr=False)

    def __post_init__(self) -> None:
        for key, value, known in (
            ("ask_when", self.ask_when, ASK_TOKENS), ("approval_when", self.approval_when, APPROVAL_TOKENS),
        ):
            if not isinstance(value, str) or value not in known:
                raise ValueError(f"{key} must be one of {list(known)}, got {value!r}")

    @classmethod
    def beside(cls, database: Optional[str], global_policy: Optional[Path] = None) -> "DesignerAskingPolicy":
        """저장소 *database* 옆 지역 층과 *global_policy* 전역 층으로 읽은 정책 — 부를 때마다 읽는다.

        *database* 가 파일이 아니면(없거나 ``:`` 로 시작) 지역 층이 없고, *global_policy* 가 ``None`` 이면 전역 층이 없다.
        틀린 파일과 틀린 값은 :class:`~lnsettings.layered_policy.LayeredPolicyError` 다.
        """
        in_file = bool(database) and not str(database).startswith(":")
        local = Path(str(database)).resolve().parent / POLICY_FILE_NAME if in_file else None
        defaults: Dict[str, Any] = {one.name: one.default for one in fields(cls) if one.name in POLICY_KEYS}
        area = SettingsArea(
            POLICY_AREA_NAME, defaults, check_by_value_object(lambda values: cls(**values)),
            None if global_policy is None else FileLayer(global_policy), None if local is None else FileLayer(local),
        )
        merged = shared_reader(area).values()
        return cls(**merged.values, sources=dict(merged.sources))


def global_policy_path(home: "ProfileHome") -> Path:
    """프로필 홈 *home* 의 전역 파일 자리 — 있든 없든 그 경로."""
    return home.root() / POLICY_FILE_NAME


__all__ = [
    "APPROVAL_EXPLICIT_ONLY",
    "APPROVAL_TOKENS",
    "APPROVAL_UNLESS_DENIED",
    "ASK_EACH_AS_MET",
    "ASK_TOGETHER_AT_END",
    "ASK_TOKENS",
    "DesignerAskingPolicy",
    "POLICY_FILE_NAME",
    "POLICY_KEYS",
    "global_policy_path",
]
