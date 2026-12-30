"""RuntimeHome — 실행 상태의 자리: 잠금 · 인스턴스 파일 · 기동 로그.

프로필 홈 아래가 아니라 이 실행 환경의 로컬 영역(:mod:`~lncontextservice.access.
local_paths`)에 산다. 이유는 잠금이다 — 같은 프로필을 읽는 호스트와 VM 이 같은
자리에서 잠그면 잠금이 VM 경계를 못 넘어 둘 다 «내가 소유자»가 되고, 프로필
아래에서 잠그면 프로필 복제만으로 소유권이 복제된다. 실행 영역은 실행 환경마다
하나이고, 같은 OS 자원을 나누는 여러 클라이언트·venv 는 같은 영역의 같은 binding
잠금을 나누어 서버 하나에 합류한다.

★**잠금 자리는 안정되고, 실행별 파일은 인스턴스 아래다**: ``<영역>/<binding>/`` 의
launch·lifetime 잠금은 실행마다 무작위화하지 않는다(그러면 중복 서버가 선다);
실행별 로그·인스턴스 진단은 ``<영역>/<binding>/instances/<instance_id>/`` 에 둔다.

★**지속 장부는 여기 없다.** 훅 관측·세션 장부는 재시작 뒤에도
필요한 지속 운용 데이터라 프로필 홈(장부 자리)에 남고, 이 영역은 임시 정리 대상이다.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Mapping, Optional

from lnportableio.local_paths import RuntimeArea, runtime_area
from lnportableio.replacing_file import DURABILITY_NONE, MODE_FROM_UMASK, replace_text
from lnportableio.text_file import read_text

class RuntimeIdentityError(ValueError):
    """실행 영역의 이름 파일이 있는데 읽을 수 없거나 꼴이 틀리다."""


INSTANCES_DIRECTORY_NAME = "instances"
# 이 실행 영역이 스스로를 가리키는 이름 하나 — 영역 **안에** 산다.
ENVIRONMENT_FILE_NAME = "environment.json"
ENVIRONMENT_VERSION = 1


class RuntimeHome:
    """이 실행 환경의 실행 영역 한 벌 — 자리와, 그 자리를 로컬로 믿는 근거."""

    def __init__(self, root: Path, assured: bool = True, reason: str = "") -> None:
        self._root = Path(root)
        self._assured = assured
        self._reason = reason

    @classmethod
    def of(cls, area: RuntimeArea) -> "RuntimeHome":
        return cls(area.root, area.assured, area.reason)

    def root(self) -> Path:
        return self._root

    def assured(self) -> bool:
        """이 영역을 이 실행 환경만의 것으로 믿어도 되는가.

        거짓이면 잠금이 VM·컨테이너 경계를 넘어 한 파일일 수 있다 — managed 자동
        기동과 소유 등록은 이 값이 참일 때만 선다; connect 는
        그대로다.
        """
        return self._assured

    def reason(self) -> str:
        return self._reason

    def binding_directory(self, binding_id: str) -> Path:
        """binding 하나의 조정 자리 — 잠금이 여기서 난다."""
        return self._root / binding_id

    def instance_directory(self, binding_id: str, instance_id: str) -> Path:
        """실행 하나의 자리 — 로그·진단이 여기 쌓인다."""
        return self.binding_directory(binding_id) / INSTANCES_DIRECTORY_NAME / instance_id

    # ------------------------------------------------------------ 정체성

    def environment_path(self) -> Path:
        return self._root / ENVIRONMENT_FILE_NAME

    def identity(self) -> Optional[str]:
        """이 실행 영역의 이름 — 없으면 ``None``(아직 아무것도 등록하지 않았다).

        ★**경로 문자열은 정체성이 아니다**: 서로 다른 OS 의 로컬
        ``/run/user/1000`` 은 같은 문자열이고, 등록부가 공유 홈에 있으면 그 문자열
        비교만으로 남의 등록이 내 것이 된다. 이름은 실행 영역 **안의** 파일에
        살아서, 그 영역이 실제로 이 환경의 것일 때만 읽힌다.
        """
        path = self.environment_path()
        try:
            payload = json.loads(read_text(path))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as unreadable:
            raise RuntimeIdentityError(
                f"{path} could not be read as JSON — {unreadable}"
            ) from unreadable
        if not isinstance(payload, Mapping) or payload.get("version") != ENVIRONMENT_VERSION:
            raise RuntimeIdentityError(
                f"{path} is not a version {ENVIRONMENT_VERSION} environment file"
            )
        name = payload.get("environment_id")
        if not isinstance(name, str) or not name.strip():
            raise RuntimeIdentityError(f"{path} carries no environment_id")
        return name

    def assign_identity(self) -> str:
        """이름을 얻는다 — 있으면 그것, 없으면 새로 하나 지어 원자적으로 적는다."""
        existing = self.identity()
        if existing is not None:
            return existing
        name = uuid.uuid4().hex
        path = self.environment_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        replace_text(path, json.dumps({"version": ENVIRONMENT_VERSION, "environment_id": name}) + "\n", durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)
        return name


def runtime_home_from_environment(environ: Mapping[str, str]) -> RuntimeHome:
    """실행 영역 — 명시 변수가 있으면 그 경로, 없으면 플랫폼 관례. *environ* 은 경계가 준다."""
    return RuntimeHome.of(runtime_area(environ))


__all__ = [
    "ENVIRONMENT_FILE_NAME",
    "ENVIRONMENT_VERSION",
    "INSTANCES_DIRECTORY_NAME",
    "RuntimeHome",
    "RuntimeIdentityError",
    "runtime_home_from_environment",
]
